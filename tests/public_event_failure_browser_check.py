"""Export a synthetic poster and verify failure, delay and reconnection UX."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from threading import Thread

from flask import Flask,abort,send_from_directory
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from public_empty_browser_check import Quiet,ROOT


def main():
    evidence=Path(mkdtemp(prefix='trunks-event-image-'))
    print(f'Event image evidence: {evidence}',flush=True)
    state=evidence/'private-state';state.mkdir(mode=0o700)
    output=(evidence/'snapshot').resolve()
    env={key:value for key,value in os.environ.items() if not key.startswith(('TRUNKS_','SUPABASE_','PG'))}
    env.update(TRUNKS_STATE=str(state),TRUNKS_PUBLIC_URL='https://synthetic.example.invalid')
    seed="""
from server import app,write,rows
from io import BytesIO
from PIL import Image
image=BytesIO();Image.new('RGB',(640,480),'purple').save(image,format='JPEG')
with app.app_context():
    write('DELETE FROM events',())
    write('INSERT INTO events(title,start,end,description,image,visible) VALUES (?,?,?,?,?,1)',
        ('Synthetic community event','2027-06-01T18:00','2027-06-01T22:00','Synthetic public event details.',image.getvalue()))
    print(rows('SELECT id FROM events')[0]['id'])
"""
    event_id=subprocess.run([sys.executable,'-c',seed],cwd=ROOT,env=env,capture_output=True,text=True,check=True).stdout.strip()
    subprocess.run([sys.executable,str(ROOT/'scripts/export_public.py'),'--state',str(state),'--output',str(output)],
        cwd=ROOT,env=env,capture_output=True,check=True)
    app=Flask(__name__,static_folder=None)
    @app.get('/assets/<path:name>')
    def asset(name):return send_from_directory(ROOT/'assets',name)
    @app.get('/<path:name>')
    def public(name):
        target=(output/name).resolve()
        if not target.is_relative_to(output):abort(404)
        if target.is_dir():target=target/'index.html'
        return send_from_directory(output,str(target.relative_to(output)))
    server=make_server('127.0.0.1',0,app,threaded=True,request_handler=Quiet)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    checks=[];errors=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            for width in (390,1180):
                context=browser.new_context(viewport={'width':width,'height':850},reduced_motion='reduce')
                page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('console',lambda entry:errors.append(entry.text) if entry.type=='error' and '/poster.jpg' not in entry.location.get('url','') else None)
                page.route('**/poster.jpg*',lambda route:route.abort())
                assert page.goto(origin+f'/events/{event_id}/').status==200
                page.wait_for_function("document.querySelector('.event-poster').complete")
                assert page.locator('.event-poster').is_hidden(),'Broken event artwork still displays a broken image icon'
                page.get_by_text('Event artwork is unavailable. The event details below are still available.',exact=True).wait_for()
                retry=page.get_by_role('button',name='Try artwork again',exact=True)
                assert retry.is_visible()
                assert page.get_by_role('link',name='Apple / Outlook ↓',exact=True).is_visible()
                assert page.get_by_text('Synthetic public event details.',exact=True).is_visible()
                page.screenshot(path=str(evidence/f'failed-artwork-{width}.png'))
                page.unroute('**/poster.jpg*');retry.click()
                page.wait_for_function("document.querySelector('.event-poster').naturalWidth>0 && !document.querySelector('.event-poster').hidden")
                assert retry.is_hidden()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                checks.append({'width':width,'failed_artwork_and_deliberate_retry':'passed'})
                context.close()
            context=browser.new_context(viewport={'width':390,'height':850})
            page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
            pending=[]
            def stalled(route):
                if 'artwork_retry=' in route.request.url:route.continue_()
                else:pending.append(route)
            page.route('**/poster.jpg*',stalled)
            page.goto(origin+f'/events/{event_id}/',wait_until='domcontentloaded')
            page.get_by_role('button',name='Try artwork again',exact=True).wait_for(state='visible',timeout=15000)
            page.get_by_role('button',name='Try artwork again',exact=True).click()
            page.wait_for_function("document.querySelector('.event-poster').naturalWidth>0")
            page.unroute('**/poster.jpg*')
            checks.append({'stalled_artwork_timeout_and_retry':'passed'})
            assert not errors,errors
            context.close();browser.close()
        (evidence/'result.json').write_text(json.dumps({'result':'passed','checks':checks,'unexpected_errors':errors},indent=2))
        print('Event artwork failure and delayed-image recovery passed.',flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','checks':checks,'error':str(error),'unexpected_errors':errors},indent=2))
        raise
    finally:
        server.shutdown();thread.join(timeout=5)

if __name__=='__main__':main()

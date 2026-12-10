"""Render an exported, empty customer snapshot without touching saved content."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from threading import Thread

from flask import Flask,abort,send_from_directory
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server,WSGIRequestHandler
from accessibility_support import audit_page

ROOT=Path(__file__).resolve().parents[1]

class Quiet(WSGIRequestHandler):
    def log_request(self,*args,**kwargs):
        pass

def main():
    evidence=Path(mkdtemp(prefix='trunks-public-empty-'))
    print(f'Empty customer snapshot evidence: {evidence}',flush=True)
    state=evidence/'private-state'; state.mkdir(mode=0o700)
    output=(evidence/'snapshot').resolve()
    env={key:value for key,value in os.environ.items() if not key.startswith(('TRUNKS_','SUPABASE_','PG'))}
    env.update(TRUNKS_STATE=str(state),TRUNKS_PUBLIC_URL='https://synthetic.example.invalid')
    code="""
from server import app,write
with app.app_context():
    write('DELETE FROM events',())
    write('UPDATE drinks SET visible=0',())
"""
    subprocess.run([sys.executable,'-c',code],cwd=ROOT,env=env,capture_output=True,check=True)
    # Patch only this isolated exporter process. The approved saved photographs
    # and normal public snapshot remain unchanged by an empty-gallery rehearsal.
    export_code="""
import runpy,sys
from unittest.mock import patch
script=sys.argv[1]
sys.argv=[script,*sys.argv[2:]]
with patch('photography.PHOTOS', []):
    runpy.run_path(script,run_name='__main__')
"""
    subprocess.run([sys.executable,'-c',export_code,str(ROOT/'scripts/export_public.py'),
        '--state',str(state),'--output',str(output)],cwd=ROOT,env=env,capture_output=True,check=True)
    assert not list((output/'events').glob('[0-9]*'))
    app=Flask(__name__,static_folder=None)
    @app.get('/assets/<path:name>')
    def asset(name):
        return send_from_directory(ROOT/'assets',name)
    @app.get('/<path:name>')
    @app.get('/',defaults={'name':'index.html'})
    def public(name):
        target=(output/name).resolve()
        if not target.is_relative_to(output):
            abort(404)
        if target.is_dir():
            target=target/'index.html'
        return send_from_directory(output,str(target.relative_to(output)))
    server=make_server('127.0.0.1',0,app,threaded=True,request_handler=Quiet)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    results=[]
    audits=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            for width in (320,390,768,1180):
                page=browser.new_page(viewport={'width':width,'height':860},reduced_motion='reduce')
                errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('console',lambda entry:errors.append(entry.text) if entry.type=='error' else None)
                assert page.goto(origin+'/events/').status==200
                assert 'Trunks' in page.title()
                assert page.get_by_text('Check back for upcoming events.',exact=True).is_visible()
                assert page.locator('.lineup a').count()==0
                assert page.get_by_role('link',name='Drink menu',exact=True).is_visible()
                page.screenshot(path=str(evidence/f'empty-events-{width}.png'))
                page.goto(origin+'/menu/')
                page.get_by_role('searchbox',name='Search drinks').wait_for()
                page.wait_for_function("!document.querySelector('[aria-label=\"Search drinks\"]').disabled")
                assert page.locator('.item').count()==0
                assert page.get_by_text('No drinks are listed right now.',exact=True).is_visible()
                page.goto(origin+'/happy-hour/')
                assert page.get_by_text('Check back for happy-hour specials.',exact=True).is_visible()
                assert page.get_by_role('link',name='See all drinks',exact=True).is_visible()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                assert not errors,errors
                page.goto(origin+'/gallery/')
                assert page.locator('[data-night-photo]').count()==0
                page.screenshot(path=str(evidence/f'gallery-before-check-{width}.png'))
                assert page.get_by_text('No photos are available right now.',exact=True).is_visible()
                menu=page.get_by_role('link',name='Explore the drink menu',exact=True)
                assert menu.is_visible() and menu.get_attribute('href')=='/menu'
                assert page.get_by_role('link',name='See upcoming events',exact=True).get_attribute('href')=='/events'
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                page.screenshot(path=str(evidence/f'empty-gallery-{width}.png'))
                audit=audit_page(page,f'empty-gallery-{width}',evidence)
                if audit is not None:
                    audits.append(audit)
                    assert not audit['violations'],audit
                menu.click()
                assert page.url.rstrip('/').endswith('/menu')
                assert page.get_by_role('heading',name='Drink Menu.').is_visible()
                assert not errors,errors
                results.append({'width':width,'empty_events_menu_happy_hour_gallery':'passed','errors':errors})
                page.close()
            browser.close()
        (evidence/'result.json').write_text(json.dumps({'result':'passed','checks':results,'accessibility':audits,
            'scope':'Browser plugin not available; Chrome/Playwright fallback on a newly exported synthetic SQLite snapshot'},indent=2))
        print('Empty events, drink menu, happy-hour and gallery states passed on phone and desktop.',flush=True)
    except Exception as error:
        try:
            page.screenshot(path=str(evidence/'failed-browser.png'))
        except Exception:
            pass
        (evidence/'result.json').write_text(json.dumps({'result':'failed','checks':results,'error':str(error)},indent=2))
        raise
    finally:
        server.shutdown();thread.join(timeout=5)

if __name__=='__main__':
    main()

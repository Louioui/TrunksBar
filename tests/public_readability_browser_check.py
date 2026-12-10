"""Rendered public large-text, reduced-motion and keyboard/AX smoke checks.

Browser plugin not available; installed Playwright/Chrome fallback. This is a
bounded accessibility smoke profile, not a complete WCAG conformance audit.
"""
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import json
import sys
from pathlib import Path
from tempfile import mkdtemp
from threading import Thread

from playwright.sync_api import sync_playwright
from accessibility_support import audit_page

ROOT=Path(__file__).resolve().parents[1]
EVIDENCE=Path(mkdtemp(prefix='trunks-public-readability-'))

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args):
        pass

class LocalServer(ThreadingHTTPServer):
    request_queue_size=128

def main():
    server=LocalServer(('127.0.0.1',0),partial(Quiet,directory=str(ROOT/'public-dist')))
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    cases=[]
    accessibility=[]
    print(f'Public readability evidence: {EVIDENCE}',flush=True)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            for width in (320,390,768,1180):
                context=browser.new_context(viewport={'width':width,'height':900},reduced_motion='reduce')
                page=context.new_page()
                errors=[]
                failed_images=[False]
                page.on('pageerror',lambda error:errors.append(str(error)))
                def console(message):
                    if message.type!='error':return
                    if failed_images[0] and '/assets/photography/' in message.location.get('url',''):return
                    errors.append(message.text)
                page.on('console',console)
                cdp=context.new_cdp_session(page)
                for size in (() if '--failed-only' in sys.argv else (100,200)):
                    for path in ('/','/menu/','/events/','/gallery/','/groups/'):
                        response=page.goto(origin+path,wait_until='networkidle')
                        assert response.status==200 and 'Trunks' in page.title()
                        page.evaluate('(size)=>document.documentElement.style.fontSize=size+"%"',size)
                        page.evaluate('document.fonts.ready')
                        assert page.locator('main').inner_text().strip()
                        label=f'{width}-{size}-{path.strip("/") or "home"}'
                        scan=audit_page(page,label,EVIDENCE)
                        if scan:accessibility.append(scan)
                        page.screenshot(path=str(EVIDENCE/(label+'.png')))
                        geometry=page.evaluate('''() => ({width:innerWidth,scroll:document.documentElement.scrollWidth,
                            oversized:[...document.querySelectorAll('body *')].filter(el=>{
                                const r=el.getBoundingClientRect(),s=getComputedStyle(el);
                                return r.width && s.position!=='fixed' && r.right>innerWidth+1;
                            }).slice(0,8).map(el=>({tag:el.tagName,class:el.className}))})''')
                        assert geometry['scroll']<=geometry['width']+1,(label,geometry)
                        tree=cdp.send('Accessibility.getFullAXTree')['nodes']
                        unnamed=[node.get('role',{}).get('value') for node in tree
                            if not node.get('ignored') and node.get('role',{}).get('value') in ('link','button','textbox','searchbox','combobox')
                            and not node.get('name',{}).get('value','').strip()]
                        assert not unnamed,(label,'Unnamed accessible controls',unnamed)
                        assert page.evaluate('matchMedia("(prefers-reduced-motion: reduce)").matches')
                        animated=page.evaluate('''() => [...document.getAnimations()].filter(a=>a.playState==='running' &&
                            a.effect.getTiming().iterations===Infinity).length''')
                        assert animated==0,(label,'Infinite animation under reduced motion',animated)
                        page.keyboard.press('Tab')
                        assert page.evaluate('document.activeElement!==document.body'),(label,'Keyboard focus unavailable')
                        assert not errors,(label,errors)
                        cases.append({'width':width,'text_percent':size,'path':path,'result':'passed'})
                page.goto(origin+'/menu/')
                search=page.get_by_role('searchbox',name='Search drinks')
                search.focus()
                page.keyboard.type('Trunks Bull')
                assert page.locator('.item').count()==1
                page.keyboard.press('ControlOrMeta+A')
                page.keyboard.press('Backspace')
                assert page.locator('.item').count()>1
                page.goto(origin+'/gallery/')
                page.locator('[data-night-photo]').first.focus()
                page.keyboard.press('Enter')
                assert page.locator('.night-viewer[open]').count()==1
                page.keyboard.press('Escape')
                assert page.locator('.night-viewer[open]').count()==0
                assert page.locator('[data-night-photo]').first.evaluate('el=>el===document.activeElement')
                cases.append({'width':width,'keyboard_menu_and_gallery':'passed'})
                failed_images[0]=True
                page.route('**/assets/photography/**',lambda route:route.abort())
                page.goto(origin+'/gallery/')
                page.wait_for_function("document.querySelector('.night-photo-unavailable:not([hidden])')")
                scan=audit_page(page,f'{width}-failed-thumbnails',EVIDENCE)
                if scan:accessibility.append(scan)
                assert not errors,(width,errors)
                cases.append({'width':width,'failed_thumbnail_accessible_names':'passed'})
                context.close()
            browser.close()
        (EVIDENCE/'accessibility-summary.json').write_text(json.dumps(accessibility,indent=2))
        assert not [scan for scan in accessibility if scan['violations']], 'Automated accessibility violations; inspect accessibility-summary.json'
        (EVIDENCE/'result.json').write_text(json.dumps({'result':'passed','cases':cases,
            'scope':'Chrome public snapshot; root text size 100/200%; control accessible names, keyboard interactions and reduced-motion infinite animation smoke checks'},indent=2))
        print(f'Passed {len(cases)} readability/keyboard groups.',flush=True)
    except Exception as error:
        (EVIDENCE/'result.json').write_text(json.dumps({'result':'failed','completed':cases,'error':str(error)},indent=2))
        raise
    finally:
        server.shutdown()
        thread.join(timeout=5)

if __name__=='__main__':
    main()

"""Public HTML fallback; Browser plugin not available, owned headless Playwright."""
from pathlib import Path
from tempfile import mkdtemp
from functools import partial
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from threading import Thread
import json
import sys
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
OUT=Path(mkdtemp(prefix='trunks-public-nojs-'))
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args): pass
class LocalServer(ThreadingHTTPServer):
    request_queue_size=128
    def handle_error(self,request,client_address):
        if not isinstance(sys.exc_info()[1],(BrokenPipeError,ConnectionResetError)):
            super().handle_error(request,client_address)
server=LocalServer(('127.0.0.1',0),partial(Quiet,directory=str(ROOT/'public-dist')))
thread=Thread(target=server.serve_forever,daemon=True);thread.start()
origin=f'http://127.0.0.1:{server.server_port}'
checks=[]
expected_favicon=[]
print(f'JavaScript-disabled evidence: {OUT}',flush=True)
try:
    with sync_playwright() as p:
        for engine in ('chromium','webkit'):
            browser=getattr(p,engine).launch(**({'channel':'chrome','headless':True} if engine=='chromium' else {'headless':True}))
            try:
                for width in (320,390,768,1180):
                    context=browser.new_context(viewport={'width':width,'height':860},java_script_enabled=False,reduced_motion='reduce')
                    page=context.new_page();errors=[]
                    page.on('pageerror',lambda error:errors.append(str(error)))
                    def console(entry):
                        if entry.type!='error': return
                        item={'text':entry.text,'location':entry.location}
                        if entry.location.get('url')==origin+'/favicon.ico' and '404' in entry.text:
                            expected_favicon.append(item)
                        else: errors.append(item)
                    def response_check(response):
                        if response.status<400: return
                        item={'http_status':response.status,'url':response.url}
                        if response.url==origin+'/favicon.ico' and response.status==404:
                            expected_favicon.append(item)
                        else: errors.append(item)
                    page.on('console',console)
                    page.on('response',response_check)
                    for route in ('/','/menu/','/events/','/gallery/','/happy-hour/','/groups/'):
                        response=page.goto(origin+route,wait_until='load')
                        assert response.status==200,(engine,width,route,response.status)
                        assert 'Trunks' in page.title()
                        assert page.locator('main').inner_text().strip()
                        assert page.locator('h1').is_visible()
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(engine,width,route,'overflow')
                        if route=='/menu/':
                            assert page.locator('.item').count()>0
                            search=page.locator('input[aria-label="Search drinks"]')
                            assert search.is_disabled() and not search.is_visible()
                            assert '$' not in page.locator('#menu').inner_text()
                            if width in (390,1180): page.screenshot(path=str(OUT/f'{engine}-menu-{width}.png'))
                        if route=='/groups/':
                            assert page.locator('a[href="tel:+13106521015"]').is_visible()
                            assert page.locator('form').count()==0
                        if route=='/events/':
                            link=page.locator('.lineup a').first
                            title=link.locator('h3').inner_text();href=link.get_attribute('href')
                            link.click();assert title.casefold() in page.locator('main').inner_text().casefold()
                            page.reload();assert title.casefold() in page.locator('main').inner_text().casefold()
                            page.go_back();assert page.url.rstrip('/').endswith('/events')
                            page.go_forward();assert title.casefold() in page.locator('main').inner_text().casefold()
                            fresh=context.new_page();assert fresh.goto(origin+href).status==200
                            assert title.casefold() in fresh.locator('main').inner_text().casefold();fresh.close()
                        if route=='/gallery/':
                            image=page.locator('[data-night-photo]').first
                            image.locator('img').scroll_into_view_if_needed()
                            page.wait_for_function('document.querySelector("[data-night-photo] img").naturalWidth>0')
                            href=image.get_attribute('href')
                            if width in (390,1180): page.screenshot(path=str(OUT/f'{engine}-gallery-{width}.png'))
                            with page.expect_navigation() as navigation: image.click()
                            assert page.url==origin+href
                            assert navigation.value.headers['content-type'].startswith('image/')
                            page.go_back();assert page.locator('h1').is_visible()
                        assert not errors,errors
                        checks.append({'engine':engine,'width':width,'route':route,'javascript_enabled':False,'result':'passed'})
                    context.close()
            finally: browser.close()
    result={'result':'passed','checks':checks,'expected_direct_image_favicon_events':expected_favicon,'scope':'48 actual local public-page/engine/width groups with JavaScript disabled; two browser engines, four widths, six routes. Existing static content, menu readable with enhancement controls disabled, event detail/reload/back/forward/new-page deep link, direct gallery image navigation, call-link target. No live content, private data, OS network settings or desktop UI changed. Headless WebKit is not native mobile Safari.'}
except Exception as error:
    try: page.screenshot(path=str(OUT/'failed.png'))
    except Exception: pass
    result={'result':'failed','checks':checks,'error_type':type(error).__name__,'error':str(error)}
    raise
finally:
    (OUT/'result.json').write_text(json.dumps(result,indent=2))
    server.shutdown();thread.join(timeout=5)
print(f'Passed {len(checks)} JavaScript-disabled groups.',flush=True)

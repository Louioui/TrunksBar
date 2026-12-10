"""Pixel-based heading legibility check in Chrome and emulated-mobile WebKit.

Browser plugin not available; uses owned Playwright browser processes. This
checks visible inter-letter background gaps, not a CSS implementation string.
"""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from tempfile import mkdtemp
from threading import Thread

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(mkdtemp(prefix='trunks-display-font-'))


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(ROOT/'public-dist')))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
cases = []
try:
    with sync_playwright() as p:
        for engine in ('chromium', 'webkit'):
            browser = p.chromium.launch(channel='chrome') if engine == 'chromium' else p.webkit.launch()
            for width in (320, 390, 768, 1180):
                options = {'viewport': {'width': width, 'height': 844}, 'reduced_motion': 'reduce'}
                if engine == 'webkit':
                    options.update(is_mobile=width<=768, has_touch=width<=768)
                context = browser.new_context(**options)
                page = context.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.on('console', lambda entry: errors.append(entry.text) if entry.type == 'error' else None)
                response = page.goto(f'http://127.0.0.1:{server.server_port}/menu/')
                assert response.status == 200 and 'Trunks' in page.title()
                page.evaluate('document.fonts.ready')
                heading = page.locator('.menu-heading')
                assert heading.inner_text().upper() == 'DRINK MENU.'
                bounds = heading.evaluate('''e => {
                    const word = document.createRange();
                    word.setStart(e.firstChild, 0); word.setEnd(e.firstChild, 5);
                    const box = word.getBoundingClientRect(), parent = e.getBoundingClientRect();
                    return {left: box.left-parent.left, right: box.right-parent.left};
                }''')
                data = heading.screenshot()
                (OUTPUT/f'{engine}-{width}.png').write_bytes(data)
                image = Image.open(BytesIO(data)).convert('RGB')
                # Inspect only inside "DRINK", excluding external whitespace.
                # The heavy static display font still needs visible separation:
                # the WebKit faux-bold defect fills every interior column.
                left, right = int(bounds['left'])+4, int(bounds['right'])-4
                gaps = [x for x in range(left, right)
                        if not any(min(image.getpixel((x, y))) > 140 for y in range(image.height))]
                case = {'engine': engine, 'version': browser.version, 'width': width,
                        'word_interior_columns': right-left, 'clear_interior_columns': len(gaps),
                        'clear_columns': gaps, 'browser_errors': errors}
                cases.append(case)
                assert len(gaps) >= 2, ('Heading letters visually merge', case)
                assert not errors, errors
                context.close()
            browser.close()
    (OUTPUT/'result.json').write_text(json.dumps({'result':'passed','cases':cases,
        'scope':'Pixel-based visible heading gaps; WebKit mobile/touch emulation is not native iOS Safari'}, indent=2))
    print(json.dumps({'result':'passed','evidence':str(OUTPUT),'cases':cases}, indent=2))
except BaseException as error:
    (OUTPUT/'result.json').write_text(json.dumps({'result':'failed','error':str(error),'cases':cases}, indent=2))
    print(f'Failed evidence: {OUTPUT}', flush=True)
    raise
finally:
    server.shutdown()
    thread.join(timeout=5)

"""Public snapshot browser checks. Browser plugin not available; Playwright fallback."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import json
import re
import sys
import base64
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import urlsplit
from pathlib import Path
from tempfile import mkdtemp
from threading import Thread
from time import sleep
from urllib.error import HTTPError
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(mkdtemp(prefix='trunks-public-quality-'))
ENGINE = 'webkit' if '--webkit' in sys.argv else 'chromium'

class Quiet(SimpleHTTPRequestHandler):
    def do_GET(self):
        # WebKit has no Chromium CDP network emulation. This localhost-only
        # fixture adds a real per-request delay without claiming throughput or
        # radio emulation. Other engines retain the existing CDP profile.
        if self.headers.get('X-Trunks-Test-Latency') == '150':
            sleep(.15)
        super().do_GET()

    def log_message(self, *args):
        pass

class LocalServer(ThreadingHTTPServer):
    request_queue_size = 128

    def handle_error(self, request, client_address):
        # Navigating away from a deliberately throttled response cancels its
        # socket. Preserve unexpected server exceptions instead of hiding them.
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)

server = LocalServer(('127.0.0.1', 0), partial(Quiet, directory=str(ROOT / 'public-dist')))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
origin = f'http://127.0.0.1:{server.server_port}'
results = []
try:
    def status(path):
        try:
            with urlopen(origin + path, timeout=10) as response:
                return response.status
        except HTTPError as error:
            with error:
                return error.code
    private = ['/owner/team', '/team-clock', '/staff', '/api/staff/owner/console',
               '/api/staff/owner/timecards', '/api/staff/team/status', '/staff_repository.py',
               '/.env', '/bar.sqlite', '/staff.dump', '/backup.sql', '/staff.csv', '/ledger.pdf',
               '/supabase/staff-foundation.sql', '/supabase-owner.js', '/supabase-clock.js']
    assert all(status(path) == 404 for path in private)
    results.append({'private_routes_denied': len(private)})
    for path in (ROOT / 'public-dist').rglob('*'):
        if not path.is_file():
            continue
        assert path.suffix not in {'.py', '.sqlite', '.dump', '.sql', '.csv', '.pdf'}, path
        assert not path.name.startswith('.env'), path
        if path.suffix in {'.html', '.js', '.json', '.map'}:
            content = path.read_text()
            assert not re.search(r'(?:postgres(?:ql)?://|sb_secret_|-----BEGIN .*PRIVATE KEY|SUPABASE_SERVICE_ROLE_KEY)', content), path
            for jwt in re.findall(r'eyJ[A-Za-z0-9_-]+\.(eyJ[A-Za-z0-9_-]+)\.[A-Za-z0-9_-]+', content):
                try:
                    claims = json.loads(base64.urlsafe_b64decode(jwt + '=' * (-len(jwt) % 4)))
                except (ValueError, UnicodeDecodeError):
                    continue
                assert claims.get('role') != 'service_role', path
    hashes = {}
    local_targets = set()
    class Links(HTMLParser):
        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            raw = values.get('href') if tag == 'a' else values.get('src') if tag == 'img' else None
            if raw and raw.startswith('/') and not raw.startswith('//'):
                local_targets.add(urlsplit(raw).path)
    for source in (ROOT / 'public-site').rglob('*'):
        if source.is_file():
            relative = source.relative_to(ROOT / 'public-site')
            actual = ROOT / 'public-dist' / relative
            assert actual.read_bytes() == source.read_bytes(), relative
            hashes[str(relative)] = sha256(actual.read_bytes()).hexdigest()
            if source.suffix == '.html':
                Links().feed(source.read_text())
    (OUTPUT / 'content-hashes.json').write_text(json.dumps(hashes, indent=2))
    results.append({'snapshot_files_matched': len(hashes), 'secret_pattern_scan': 'passed'})
    with ThreadPoolExecutor(max_workers=16) as workers:
        targets = sorted(local_targets)
        responses = list(workers.map(status, targets))
        assert all(code == 200 for code in responses), [(path, code) for path, code in zip(targets, responses) if code != 200]
    results.append({'internal_link_and_image_targets': len(targets), 'result': 'passed'})
    with ThreadPoolExecutor(max_workers=50) as workers:
        assert list(workers.map(status, ['/'] * 200)) == [200] * 200
    results.append({'public_requests': 200, 'concurrency': 50})
    with sync_playwright() as p:
        browser = p.webkit.launch(headless=True) if ENGINE == 'webkit' else p.chromium.launch(channel='chrome', headless=True)
        results.append({'engine': ENGINE, 'version': browser.version,
            'mobile_scope': 'WebKit mobile/touch emulation, not native iOS Safari' if ENGINE == 'webkit' else 'Chromium viewport checks',
            'browser_path': 'Browser plugin not available; Playwright fallback'})

        def make_context(width, mode='normal'):
            options = {'viewport': {'width': width, 'height': 844}, 'reduced_motion': 'reduce'}
            if ENGINE == 'webkit':
                options.update(is_mobile=width<=768, has_touch=width<=768)
                if width<=390:
                    options['user_agent']=p.devices['iPhone 13']['user_agent']
                if mode == 'slow':
                    options['extra_http_headers']={'X-Trunks-Test-Latency':'150'}
            return browser.new_context(**options)

        for width in (() if '--recovery-only' in sys.argv else (320, 390, 768, 1180)):
            for mode in ('normal', 'slow', 'failed-images'):
                context = make_context(width,mode)
                page = context.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                def console_error(message):
                    if message.type != 'error':
                        return
                    if mode == 'failed-images' and '/assets/photography/' in message.location.get('url', ''):
                        return
                    errors.append(message.text)
                page.on('console', console_error)
                if mode == 'slow' and ENGINE != 'webkit':
                    cdp = context.new_cdp_session(page)
                    cdp.send('Network.enable')
                    cdp.send('Network.emulateNetworkConditions', {'offline': False, 'latency': 300,
                        'downloadThroughput': 180000, 'uploadThroughput': 90000})
                if mode == 'failed-images':
                    page.route('**/assets/photography/**', lambda route: route.abort())
                response = page.goto(origin + '/gallery/', wait_until='domcontentloaded')
                assert response.status == 200
                assert 'Trunks' in page.title()
                page.wait_for_selector('[data-night-photo]')
                if ENGINE == 'webkit' and width<=768:
                    page.locator('[data-night-photo]').first.tap()
                else:
                    page.locator('[data-night-photo]').first.click()
                assert page.locator('.night-viewer[open]').count() == 1
                if mode == 'failed-images':
                    page.wait_for_function("document.querySelector('[data-photo-full]').complete")
                    page.screenshot(path=str(OUTPUT / f'failed-{width}.png'))
                    assert page.locator('[data-photo-status]').count() == 1, 'Failed image has no recovery explanation'
                    assert page.locator('[data-photo-status]').inner_text() == 'Photo unavailable. Try again or view another photo.'
                    assert page.locator('[data-photo-retry]').is_visible()
                    page.unroute('**/assets/photography/**')
                    page.locator('[data-photo-retry]').click()
                page.wait_for_function("document.querySelector('[data-photo-full]').naturalWidth > 0")
                page.locator('[data-photo-next]').click()
                assert page.locator('[data-photo-count]').inner_text().startswith('2 /')
                page.keyboard.press('Escape')
                assert page.locator('.night-viewer[open]').count() == 0
                assert page.locator('[data-night-photo]').first.evaluate('(e)=>e===document.activeElement')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, mode, 'overflow')
                assert not errors, errors
                results.append({'width': width, 'mode': mode, 'gallery': 'passed'})
                page.goto(origin + '/menu/', wait_until='domcontentloaded')
                search = page.get_by_role('searchbox', name='Search drinks')
                search.fill('Trunks Bull')
                assert page.locator('.item').count() == 1
                assert 'Trunks Bull' in page.locator('.item').inner_text()
                search.fill('unmatched-synthetic-drink')
                assert page.locator('#results').get_by_text('No matching drinks. Try another name or category.').is_visible()
                search.fill('')
                page.get_by_role('button', name='Cocktails', exact=True).click()
                assert page.get_by_role('button', name='Cocktails', exact=True).get_attribute('aria-pressed') == 'true'
                assert '$' not in page.locator('#menu').inner_text()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, mode, 'menu overflow')
                page.goto(origin + '/events/', wait_until='domcontentloaded')
                event = page.locator('.lineup a').first
                href = event.get_attribute('href')
                title = event.locator('h3').inner_text()
                event.click()
                page.wait_for_url('**' + href + '/**', wait_until='domcontentloaded')
                assert title.casefold() in page.locator('main').inner_text().casefold(), (page.url, title)
                page.reload(wait_until='domcontentloaded')
                assert title.casefold() in page.locator('main').inner_text().casefold()
                page.go_back(wait_until='domcontentloaded')
                assert '/events/' in page.url
                page.goto(origin + '/groups/', wait_until='domcontentloaded')
                assert page.locator('a[href="tel:+13106521015"]').is_visible()
                assert page.locator('form').count() == 0
                page.goto(origin + '/', wait_until='domcontentloaded')
                page.locator('header nav a[href="#menu"]').click()
                assert page.url.endswith('#menu')
                assert page.locator('a.directions').first.get_attribute('href').startswith('https://www.google.com/maps/')
                assert page.locator('a[href="tel:+13106521015"]').count() > 0
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, mode, 'home overflow')
                if mode == 'normal':
                    page.screenshot(path=str(OUTPUT / f'home-{width}.png'))
                assert not errors, errors
                results.append({'width': width, 'mode': mode, 'menu_events_contact_home': 'passed'})
                context.close()
        context = make_context(390)
        page = context.new_page()
        pending_images = []
        def stalled_photo(route):
            if 'photo_retry=' in route.request.url:
                route.continue_()
            else:
                pending_images.append(route)
        page.route('**/assets/photography/*-large.webp', stalled_photo)
        page.goto(origin + '/gallery/', wait_until='domcontentloaded')
        page.locator('[data-night-photo]').first.click()
        assert page.locator('[data-photo-status]').inner_text() == 'Loading photo…'
        page.locator('[data-photo-retry]').wait_for(state='visible', timeout=15000)
        assert page.locator('[data-photo-status]').inner_text() == 'Photo unavailable. Try again or view another photo.'
        # Allow only a deliberate new request through. Unrouting first could
        # release the original request and hide the retry before the click.
        page.locator('[data-photo-retry]').click()
        page.wait_for_function("document.querySelector('[data-photo-full]').naturalWidth > 0")
        page.unroute('**/assets/photography/*-large.webp')
        context.set_offline(True)
        page.locator('[data-photo-next]').click()
        page.locator('[data-photo-retry]').wait_for(state='visible')
        context.set_offline(False)
        page.locator('[data-photo-retry]').click()
        page.wait_for_function("document.querySelector('[data-photo-full]').naturalWidth > 0")
        results.append({'stalled_image_timeout_and_retry': 'passed', 'offline_reconnect_retry': 'passed'})
        context.close()
        browser.close()
    (OUTPUT / 'results.json').write_text(json.dumps(results, indent=2))
    print(json.dumps({'result': 'passed', 'evidence': str(OUTPUT), 'checks': results}, indent=2))
except BaseException as error:
    (OUTPUT / 'failure.json').write_text(json.dumps({'error': str(error), 'completed': results}, indent=2))
    print(f'FAILED. Evidence: {OUTPUT}', flush=True)
    raise
finally:
    server.shutdown()
    thread.join()

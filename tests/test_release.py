"""Verify deployment settings and the server-rendered menu fallback."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]

CHECK_RELEASE = r"""
import json
import os
import re
import time
from pathlib import Path
from xml.etree import ElementTree
from flask import request
from server import app
from staff_api import staff_api
from unittest.mock import Mock

# Inspect the address the app actually sees without opening any network ports.
app.add_url_rule('/test-peer', view_func=lambda: request.remote_addr)
app.register_blueprint(staff_api(Mock(), Mock()))

@app.get('/test-failure')
def failure():
    raise RuntimeError('private test failure')

guest = app.test_client()
site = 'https://trunks.example.test'
pilot_clock = guest.get('/api/staff/team/clock', base_url=site)
assert pilot_clock.status_code == 200
assert "connect-src 'self' http://127.0.0.1:8765/scan;" in pilot_clock.headers['Content-Security-Policy']
header = {'X-Forwarded-For': '192.0.2.24'}
opted_in = os.environ['TRUNKS_TRUST_LOOPBACK_PROXY'] == '1'

# Exercise the deployed paths with secure cookies and a fresh state directory.
team = app.test_client()
clock = team.get('/team-clock?kiosk=1', base_url=site)
assert clock.status_code == 200 and 'Personal PIN' in clock.text
assert 'Set your personal PIN' in team.get('/team-setup', base_url=site).text
for asset, marker in (('/team-clock.js', 'no split preview'), ('/team-clock.css', '.team-page')):
    reply = team.get(asset, base_url=site)
    assert reply.status_code == 200 and marker in reply.text
assert team.get('/owner/team?format=csv', base_url=site).status_code == 302
assert team.get('/owner/team/card/1.png', base_url=site).status_code == 403

def team_post(path, **data):
    with team.session_transaction(base_url=site) as state:
        data['csrf'] = state['csrf']
    return team.post(path, data=data, base_url=site)

assert team_post('/staff', action='login', password='85407213').status_code == 303
assert team_post('/owner/team', action='add', name='Release Test Employee', role='Barback', pin='654321').status_code == 303
for path, marker in (
    ('/owner/team', 'Employees'),
    ('/owner/team/audit', 'Audit history'),
    ('/owner/team/emergency-sheet', 'Emergency time sheet'),
):
    reply = team.get(path, base_url=site)
    assert reply.status_code == 200 and marker in reply.text
for peer in ('127.0.0.1', '::1', '192.0.2.9'):
    response = guest.get('/test-peer', base_url=site, headers=header,
                         environ_overrides={'REMOTE_ADDR': peer})
    expected = '192.0.2.24' if opted_in and peer in ('127.0.0.1', '::1') else peer
    assert response.text == expected

local_origin = 'http://127.0.0.1:4180'
guest = app.test_client()
for path in ('/', '/events'):
    page = app.test_client().get(path, base_url=local_origin)
    assert f'property="og:image" content="{site}/assets/bar.jpg"' in page.text
    flags = page.headers.get('Set-Cookie')
    assert all(flag in flags for flag in ('Secure', 'HttpOnly', 'SameSite=Strict'))
menu = guest.get('/menu', base_url=local_origin)
assert menu.text.count('class="item"') == 42
assert '<title>Drink Menu | Trunks Bar West Hollywood</title>' in menu.text
assert '<h1 class="menu-heading">Drink Menu' in menu.text and 'class="hero"' not in menu.text
assert '<h2 class="category-title">Happy Hour' in menu.text
assert '<p id="menu-results-status" class="visually-hidden" role="status" aria-atomic="true">' in menu.text
assert '<div id="results">' in menu.text
assert '<span>Imported Beer</span><b class="price">$6</b>' not in menu.text
assert '$6' not in menu.text
assert '<input type="search" disabled' in menu.text
assert len(re.findall(r'<button type="button" aria-pressed="(?:true|false)" disabled>', menu.text)) == 7
assert 'as="image"' not in menu.text
before = int(time.time() * 1000)
home = guest.get('/', base_url=local_origin)
event = guest.get('/events/1', base_url=local_origin)
state = guest.get('/menu-data', base_url=local_origin)
clock = guest.get('/venue-time', base_url=local_origin)
after = int(time.time() * 1000)
def structured_data(response):
    return json.loads(re.search(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', response.text)[1])

venue = structured_data(home)
assert venue['@type'] == 'BarOrPub' and venue['@id'] == site + '/#trunks-bar'
assert venue['url'] == site + '/' and venue['hasMenu'] == site + '/menu'
assert venue['image'] == site + '/assets/bar.jpg'
assert [item['opens'] for item in venue['openingHoursSpecification']] == ['13:00', '12:00']
assert {item['closes'] for item in venue['openingHoursSpecification']} == {'02:00'}
assert structured_data(menu) == venue
assert f'<link rel="canonical" href="{site}/menu">' in menu.text
listing = structured_data(event)
assert listing['@type'] == 'Event' and listing['url'] == site + '/events/1'
assert listing['location']['address'] == venue['address']
assert listing['organizer']['url'] == venue['url']
assert listing['startDate'].endswith('-08:00') and listing['endDate'].endswith('-08:00')
assert 'property="og:image:alt"' in event.text
robots = guest.get('/robots.txt', base_url=local_origin)
assert f'Sitemap: {site}/sitemap.xml' in robots.text
assert 'Disallow: /staff' not in robots.text
staff_page = guest.get('/staff', base_url=local_origin)
assert 'noindex' in staff_page.headers['X-Robots-Tag']
sitemap = guest.get('/sitemap.xml', base_url=local_origin)
urls = {node.text for node in ElementTree.fromstring(sitemap.data).findall('.//{*}loc')}
assert {site + '/', site + '/menu', site + '/events/1'} <= urls
assert all(url.startswith(site + '/') and not url.endswith('/staff') for url in urls)
for filename in ('bar-hero.webp', 'bar-hero-mobile.webp', 'bar-hero-preview.webp'):
    assert f'/assets/{filename}' in home.text
    image = guest.get(f'/assets/{filename}', base_url=local_origin)
    assert image.mimetype == 'image/webp' and image.data[8:12] == b'WEBP'
    image.close()
for filename in ('body.woff2', 'display.woff2'):
    font = guest.get(f'/assets/{filename}', base_url=local_origin)
    assert font.status_code == 200 and font.data.startswith(b'wOF2')
    font.close()
assert '<span class="happy-times">Daily · 1 PM–8 PM</span>' in home.text
assert home.text.count('directions" href="https://www.google.com/maps/search/?api=1&amp;query=') == 2
food_faq = guest.get('/happy-hour', base_url=local_origin)
assert food_faq.status_code == 200
assert 'guests are welcome to bring their own food' in food_faq.text
for guest_page in (home.text, food_faq.text, Path('index.html').read_text(encoding='utf-8')):
    for old_claim in ('out on the patio', 'out zone', 'vending machine', 'danté marshall'):
        assert old_claim not in guest_page.casefold(), f'Retired guest copy surfaced: {old_claim}'
for response in (home, event):
    assert 'private' in response.headers['Cache-Control'] and 'no-cache' in response.headers['Cache-Control']
    timestamp = int(re.search(r'data-venue-now="([0-9]+)"', response.text)[1])
    assert before <= timestamp <= after
for response in (state, clock):
    assert response.headers['Cache-Control'] == 'no-store'
    assert before <= response.json['server_time'] <= after
version = re.search(r'data-version="([^"]+)"', home.text)[1]
unchanged = guest.get('/menu-data', base_url=local_origin, query_string={'events_version': version})
assert 'events' not in unchanged.json
assert guest.get('/venue-clock.js', base_url=local_origin).status_code == 200

html = {'Accept': 'text/html'}
policy = home.headers['Content-Security-Policy']
nonce = re.search(r"'nonce-([A-Za-z0-9_-]+)'", policy)[1]
assert home.text.count(f'nonce="{nonce}"') == 3
assert "'unsafe-inline'" not in policy and "frame-ancestors 'none'" in policy
assert home.headers['X-Frame-Options'] == 'DENY'
assert home.headers['X-Content-Type-Options'] == 'nosniff'
again = guest.get('/', base_url=local_origin, headers=html)
assert f'nonce="{nonce}"' not in again.text
assert "frame-ancestors 'none'" in again.headers['Content-Security-Policy']

missing = guest.get('/events/0', base_url=local_origin, headers=html)
assert missing.status_code == 404
assert 'Page unavailable' in missing.text and 'See current events' in missing.text
assert missing.headers['Cache-Control'] == 'private, no-store'
asset = guest.get('/events/0/poster.jpg', base_url=local_origin, headers=html)
assert asset.status_code == 404 and 'See current events' not in asset.text
assert 'no-store' in asset.headers['Cache-Control']
for method in ('GET', 'HEAD'):
    retired_pack = guest.open('/downloads/trunks-canva-artwork-library.zip', method=method, base_url=local_origin)
    assert retired_pack.status_code == 404 and 'Content-Disposition' not in retired_pack.headers
wrong_method = guest.put('/events', base_url=local_origin, headers=html)
assert wrong_method.status_code == 405 and 'GET' in wrong_method.headers['Allow']
app.logger.disabled = True
failed = guest.get('/test-failure', base_url=local_origin, headers=html)
assert failed.status_code == 500
assert 'Something went wrong' in failed.text and 'private test failure' not in failed.text
"""

CHECK_ARTWORK = r"""
from html.parser import HTMLParser
from pathlib import Path
import re
from server import ARTWORK_LIBRARY, GIF_ARTWORK, POSTER_THEMES, app

class ArtworkSources(HTMLParser):
    choices = {}
    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == 'input' and fields.get('name') == 'art_choice':
            key = fields['value']
            assert key not in self.choices, f'Duplicate artwork option: {key}'
            self.choices[key] = fields.get('data-loop')

root = Path.cwd()
asset_names = {path.relative_to(root).as_posix() for path in (root / 'assets').rglob('*') if path.is_file()}
all_keys = [key for category in ARTWORK_LIBRARY.values() for family in category.values() for key, _, _ in family]
assert len(all_keys) == len(set(all_keys)), 'Duplicate artwork IDs in the catalog'

css = (root / 'style.css').read_text()
asset_urls = set(re.findall(r'''url\(["']?/?(assets/[^"')]+)''', css))
asset_urls.update('assets/' + image for _, image in POSTER_THEMES.values() if image)

client = app.test_client()
csrf = re.search(r'name="csrf" value="([^"]+)"', client.get('/staff').text)[1]
assert client.post('/staff', data=dict(csrf=csrf, action='login', password='74368109')).status_code == 303
picker = ArtworkSources()
picker.feed(client.get('/staff').text)
assert set(picker.choices) == set(all_keys), 'Staff picker and artwork catalog disagree'
assert {key for key, loop in picker.choices.items() if loop} == GIF_ARTWORK, 'Missing animated artwork previews'
asset_urls.update(loop.lstrip('/') for loop in picker.choices.values() if loop)

missing = sorted(asset_urls - asset_names)
assert not missing, f'Missing artwork or filename casing mismatch: {missing}'
for key, (_, image) in POSTER_THEMES.items():
    if image:
        assert re.search(rf'\.{re.escape(key)}-scene\b', css), f'No public artwork scene for {key}'
"""


class ReleaseTest(unittest.TestCase):
    def test_release_artwork_uses_existing_assets_with_exact_filename_casing(self):
        with tempfile.TemporaryDirectory(prefix='trunks-artwork-release-') as state:
            env = {
                **os.environ,
                'TRUNKS_STATE': state,
                'TRUNKS_OWNER_PIN': '74368109',
                'TRUNKS_PUBLIC_URL': '',
                'TRUNKS_SMTP_HOST': '',
            }
            result = subprocess.run([sys.executable, '-c', CHECK_ARTWORK], cwd=ROOT, env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_proxy_is_opt_in_and_uses_canonical_origin(self):
        for trust in ('0', '1'):
            with self.subTest(trust=trust), tempfile.TemporaryDirectory(prefix='trunks-release-') as state:
                env = {
                    **os.environ,
                    'TRUNKS_STATE': state,
                    'TRUNKS_PUBLIC_URL': 'https://trunks.example.test/',
                    'TRUNKS_OWNER_PIN': '85407213',
                    'TRUNKS_TRUST_LOOPBACK_PROXY': trust,
                    'TRUNKS_SMTP_HOST': '',
                }
                result = subprocess.run(
                    [sys.executable, '-c', CHECK_RELEASE],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_public_url_must_be_an_origin(self):
        with tempfile.TemporaryDirectory(prefix='trunks-url-') as root:
            state = Path(root) / 'unused'
            for public_url in ('trunks.example.test', 'https://trunks.example.test/menu',
                               'https://trunks.example.test/?mode=demo'):
                with self.subTest(public_url=public_url):
                    env = {**os.environ, 'TRUNKS_STATE': str(state), 'TRUNKS_PUBLIC_URL': public_url}
                    result = subprocess.run([sys.executable, '-c', 'import server'], cwd=ROOT, env=env,
                                            capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('TRUNKS_PUBLIC_URL must be an HTTP or HTTPS origin', result.stderr)
                    self.assertFalse(state.exists())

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
from xml.etree import ElementTree
from flask import request
from server import app

# Inspect the address the app actually sees without opening any network ports.
app.add_url_rule('/test-peer', view_func=lambda: request.remote_addr)

@app.get('/test-failure')
def failure():
    raise RuntimeError('private test failure')

guest = app.test_client()
site = 'https://trunks.example.test'
header = {'X-Forwarded-For': '192.0.2.24'}
opted_in = os.environ['TRUNKS_TRUST_LOOPBACK_PROXY'] == '1'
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
assert '<span>Imported Beer</span><b class="price">$6</b>' in menu.text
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
wrong_method = guest.put('/events', base_url=local_origin, headers=html)
assert wrong_method.status_code == 405 and 'GET' in wrong_method.headers['Allow']
app.logger.disabled = True
failed = guest.get('/test-failure', base_url=local_origin, headers=html)
assert failed.status_code == 500
assert 'Something went wrong' in failed.text and 'private test failure' not in failed.text
"""


class ReleaseTest(unittest.TestCase):
    def test_proxy_is_opt_in_and_uses_canonical_origin(self):
        for trust in ('0', '1'):
            with self.subTest(trust=trust), tempfile.TemporaryDirectory(prefix='trunks-release-') as state:
                env = {
                    **os.environ,
                    'TRUNKS_STATE': state,
                    'TRUNKS_PUBLIC_URL': 'https://trunks.example.test/',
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

"""Exercise the Mac reader bridge with a fake reader and real loopback HTTP."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from nfc_bridge import create_server


class FakeReader:
    uid = None
    error = None

    def read_uid(self):
        if self.error:
            raise RuntimeError(self.error)
        return self.uid


class BridgeHttpTest(unittest.TestCase):
    def test_local_kiosk_proxies_only_team_clock_calls(self):
        seen = []

        class StaffServer(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(('GET', self.path, self.headers.get('Authorization')))
                payload = (b'<html><link rel="manifest" href="/staff-app/team.webmanifest">'
                           b'<script src="/supabase-clock.js"></script></html>') if self.path.endswith('/clock') else b'{}'
                self.send_response(200)
                self.send_header('Content-Type', 'text/html' if self.path.endswith('/clock') else 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                seen.append(('POST', self.path, self.headers.get('Authorization')))
                self.rfile.read(int(self.headers['Content-Length']))
                payload = b'{"token":"synthetic"}'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_args):
                pass

        upstream = ThreadingHTTPServer(('127.0.0.1', 0), StaffServer)
        upstream_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        upstream_thread.start()
        self.addCleanup(upstream_thread.join, 2)
        self.addCleanup(upstream.server_close)
        self.addCleanup(upstream.shutdown)
        reader = FakeReader()
        reader.uid = '04A1B2C3'
        server = create_server(reader, f'http://127.0.0.1:{upstream.server_port}', 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        local = f'http://127.0.0.1:{server.server_port}'

        with urlopen(local + '/clock') as response:
            self.assertEqual(response.status, 200)
            self.assertIn("connect-src 'self'", response.headers['Content-Security-Policy'])
            page = response.read()
            self.assertIn(b'/supabase-clock.js', page)
            self.assertIn(b'/staff-app/kiosk.webmanifest', page)
            self.assertNotIn(b'/staff-app/team.webmanifest', page)
        with urlopen(Request(local + '/scan', headers={'Sec-Fetch-Site': 'same-origin'})) as response:
            self.assertEqual(json.load(response)['credential'], 'ACR122U-04A1B2C3')
        with urlopen(Request(local + '/api/staff/team/status', headers={
            'Sec-Fetch-Site': 'same-origin', 'Authorization': 'Bearer synthetic',
        })) as response:
            self.assertEqual(response.status, 200)
        with urlopen(Request(local + '/api/staff/team/nfc-sign-in', data=b'{}', headers={
            'Origin': local, 'Sec-Fetch-Site': 'same-origin', 'Content-Type': 'application/json',
        })) as response:
            self.assertEqual(json.load(response), {'token': 'synthetic'})
        self.assertEqual(seen, [
            ('GET', '/api/staff/team/clock', None),
            ('GET', '/api/staff/team/status', 'Bearer synthetic'),
            ('POST', '/api/staff/team/nfc-sign-in', None),
        ])
        for request in (
            Request(local + '/api/staff/owner/overview', data=b'{}', headers={
                'Origin': local, 'Sec-Fetch-Site': 'same-origin', 'Content-Type': 'application/json',
            }),
            Request(local + '/api/staff/team/nfc-sign-in', data=b'{}', headers={
                'Origin': 'https://other.example', 'Sec-Fetch-Site': 'cross-site', 'Content-Type': 'application/json',
            }),
        ):
            with self.assertRaises(HTTPError) as blocked:
                urlopen(request)
            self.addCleanup(blocked.exception.close)
            self.assertIn(blocked.exception.code, (403, 404))
        self.assertEqual(len(seen), 3)
        with urlopen(local + '/staff-app/sw.js') as response:
            self.assertEqual(response.headers['Service-Worker-Allowed'], '/')
        with self.assertRaises(HTTPError) as blocked:
            urlopen(local + '/staff-app/owner.webmanifest')
        self.addCleanup(blocked.exception.close)
        self.assertEqual(blocked.exception.code, 404)

    def test_a_slow_hardware_read_does_not_queue_a_second_read(self):
        entered, release = threading.Event(), threading.Event()

        class SlowReader:
            def read_uid(self):
                entered.set()
                if not release.wait(4):
                    raise RuntimeError('Test reader did not resume')
                return '04A1B2C3'

        origin = 'https://team.example.test'
        server = create_server(SlowReader(), origin, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}/scan'

        def scan():
            with urlopen(Request(url, headers={'Origin': origin}), timeout=2) as response:
                return json.load(response)

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(scan)
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(scan(), {'status': 'busy', 'credential': None})
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=2), {'status': 'card', 'credential': 'ACR122U-04A1B2C3'})
        self.assertEqual(scan(), {'status': 'card', 'credential': 'ACR122U-04A1B2C3'})

    def test_waiting_card_reader_failure_and_origin_rejection(self):
        reader = FakeReader()
        server = create_server(reader, 'https://team.example.test', 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}/scan'

        preflight = Request(url, method='OPTIONS', headers={
            'Origin': 'https://team.example.test',
            'Access-Control-Request-Method': 'GET',
            'Access-Control-Request-Private-Network': 'true',
        })
        with urlopen(preflight) as response:
            self.assertEqual(response.status, 204)
            self.assertEqual(response.headers['Access-Control-Allow-Origin'],
                             'https://team.example.test')
            self.assertEqual(response.headers['Access-Control-Allow-Private-Network'], 'true')
        blocked_preflight = Request(url, method='OPTIONS', headers={
            'Origin': 'https://other.example.test',
            'Access-Control-Request-Method': 'GET',
            'Access-Control-Request-Private-Network': 'true',
        })
        with self.assertRaises(HTTPError) as blocked:
            urlopen(blocked_preflight)
        self.addCleanup(blocked.exception.close)
        self.assertEqual(blocked.exception.code, 403)

        def scan(origin):
            return urlopen(Request(url, headers={'Origin': origin}))

        with scan('https://team.example.test') as response:
            self.assertEqual(json.load(response), {'status': 'waiting', 'credential': None})
        reader.uid = '04A1B2C3'
        with scan('https://team.example.test') as response:
            self.assertEqual(json.load(response)['credential'], 'ACR122U-04A1B2C3')
        with self.assertRaises(HTTPError) as blocked:
            scan('https://other.example.test')
        self.addCleanup(blocked.exception.close)
        self.assertEqual(blocked.exception.code, 403)
        self.assertNotIn(b'ACR122U-', blocked.exception.read())
        reader.error = 'Reader disconnected'
        with self.assertRaises(HTTPError) as failed:
            scan('https://team.example.test')
        self.addCleanup(failed.exception.close)
        self.assertEqual(failed.exception.code, 503)
        reader.error = None
        reader.uid = 'XYZ-not-a-card'
        with self.assertRaises(HTTPError) as malformed:
            scan('https://team.example.test')
        self.addCleanup(malformed.exception.close)
        self.assertEqual(malformed.exception.code, 503)
        self.assertEqual(json.load(malformed.exception), {'error': 'Card UID read failed'})
        reader.uid = '04A1B2C3D4E5F6'
        with scan('https://team.example.test') as recovered:
            self.assertEqual(json.load(recovered)['credential'], 'ACR122U-04A1B2C3D4E5F6')

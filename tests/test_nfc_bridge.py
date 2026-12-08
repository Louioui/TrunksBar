"""Exercise the Mac reader bridge with a fake reader and real loopback HTTP."""
import json
import threading
import unittest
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
        self.assertEqual(blocked.exception.code, 403)
        self.assertNotIn(b'ACR122U-', blocked.exception.read())
        reader.error = 'Reader disconnected'
        with self.assertRaises(HTTPError) as failed:
            scan('https://team.example.test')
        self.assertEqual(failed.exception.code, 503)

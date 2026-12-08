"""Rehearse concurrent Team Clock actions across a real local process restart."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
from http.client import HTTPConnection, RemoteDisconnected
from http.cookies import SimpleCookie
import io
import json
import os
from pathlib import Path
import re
import secrets
from selectors import DefaultSelector, EVENT_READ
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from urllib.parse import urlencode


ROOT = Path(__file__).resolve().parents[1]
LOCAL_SERVER = """
from threading import Event
from werkzeug.serving import make_server
from server import app

def simulate_disconnect(environ, start_response):
    def respond(status, headers, exc_info=None):
        # The view has committed its transaction by the time it starts the response.
        if environ.get('HTTP_X_TEST_HOLD_RESPONSE') == '1' and status.startswith('200 '):
            print('COMMITTED', flush=True)
            Event().wait(15)
        return start_response(status, headers, exc_info)
    return app(environ, respond)

with make_server('127.0.0.1', 0, simulate_disconnect, threaded=True) as server:
    print(server.server_port, flush=True)
    server.serve_forever()
"""


class BrowserSession:
    def __init__(self):
        self.cookies = SimpleCookie()
        self.csrf = ''

    def request(self, port, path, *, fields=None, hold=False):
        headers = {'Cookie': '; '.join(f'{key}={item.coded_value}' for key, item in self.cookies.items())}
        body = None
        if fields is not None:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
            headers['Accept'] = 'application/json'
            body = urlencode({**fields, 'csrf': self.csrf})
        if hold:
            headers['X-Test-Hold-Response'] = '1'
        connection = HTTPConnection('127.0.0.1', port, timeout=10)
        try:
            connection.request('POST' if fields is not None else 'GET', path, body, headers)
            response = connection.getresponse()
            for key, value in response.getheaders():
                if key.lower() == 'set-cookie':
                    self.cookies.load(value)
            text = response.read().decode()
        finally:
            connection.close()
        match = re.search(r'name="csrf" value="([^"]+)"', text)
        if match:
            self.csrf = match[1]
        return response.status, text


class TeamClockRestartTest(unittest.TestCase):
    def start_server(self):
        self.server_log = open(self.state_dir / 'server.log', 'ab')
        self.addCleanup(self.server_log.close)
        env = dict(os.environ, TRUNKS_STATE=str(self.state_dir), TRUNKS_OWNER_PIN='82541637',
                   TRUNKS_PUBLIC_URL='', TRUNKS_PREVIEW_QR_ORIGIN='', TRUNKS_SMTP_HOST='')
        process = subprocess.Popen([sys.executable, '-c', LOCAL_SERVER], cwd=ROOT, env=env,
                                   stdout=subprocess.PIPE, stderr=self.server_log)
        self.addCleanup(self.stop_server, process)
        return process, int(self.read_signal(process))

    def read_signal(self, process):
        with DefaultSelector() as selector:
            selector.register(process.stdout, EVENT_READ)
            if selector.select(8):
                line = process.stdout.readline().decode().strip()
                if line:
                    return line
        self.fail(f'Local test server failed to signal readiness.\n{(self.state_dir / "server.log").read_text()}')

    @staticmethod
    def stop_server(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        process.stdout.close()

    def test_busy_closing_recovers_after_a_committed_punch_loses_its_response(self):
        with TemporaryDirectory(prefix='trunks-clock-restart-') as temporary:
            self.state_dir = Path(temporary)
            process, port = self.start_server()
            try:
                self.run_closing(process, port)
            finally:
                self.stop_server(process)

    def run_closing(self, process, port):
        owner = BrowserSession()
        owner.request(port, '/staff')
        self.assertEqual(owner.request(port, '/staff', fields={'action': 'login', 'password': '82541637'})[0], 303)
        owner.request(port, '/owner/team')
        roster = []
        for member, role in enumerate(('Bartender', 'Barback', 'Security') * 2, 1):
            pin = f'38540{member}'
            station = f'QA Station {member}'
            name = f'QA Shift Worker {member}'
            self.assertEqual(owner.request(port, '/owner/team', fields={
                'action': 'add', 'name': name, 'pin': pin, 'role': role,
            })[0], 303)
            roster.append((BrowserSession(), member, pin, role, station, name))

        def sign_in(client, pin, station):
            client.request(port, '/team-clock?kiosk=1')
            self.assertEqual(client.request(port, '/team-clock', fields={
                'action': 'login', 'kiosk': '1', 'pin': pin, 'station': station,
            })[0], 303)
            return client.request(port, '/team-clock?kiosk=1')[1]

        ready = Barrier(len(roster), timeout=8)

        def start_shift(worker):
            client, _, pin, _, station, name = worker
            self.assertIn(name, sign_in(client, pin, station))
            ready.wait()
            punch = {'action': 'in', 'submission': secrets.token_urlsafe(24)}
            for _ in range(2):
                status, body = client.request(port, '/team-clock', fields=punch)
                self.assertEqual(status, 200)
                self.assertTrue(json.loads(body)['saved'])

        with ThreadPoolExecutor(max_workers=len(roster)) as workers:
            list(workers.map(start_shift, roster))

        closing_ready = Barrier(len(roster), timeout=8)
        pending = []
        for client, member, pin, role, station, name in roster:
            active = sign_in(client, pin, station)
            self.assertIn(name, active)
            shift = re.search(r'name="shift" value="(\d+)"', active)[1]
            fields = {'action': 'out', 'shift': shift, 'submission': secrets.token_urlsafe(24)}
            if role == 'Bartender':
                fields.update(card_tips='35.20', cash_tips='18.65')
            elif role == 'Barback':
                fields['tips'] = '12.50'
            pending.append((client, fields, member == 1))

        def close_shift(details):
            client, fields, hold = details
            closing_ready.wait()
            return client.request(port, '/team-clock', fields=fields, hold=hold)

        with ThreadPoolExecutor(max_workers=len(roster)) as workers:
            requests = [workers.submit(close_shift, details) for details in pending]
            try:
                self.assertEqual(self.read_signal(process), 'COMMITTED')
                for request in requests[1:]:
                    self.assertTrue(json.loads(request.result(timeout=10)[1])['saved'])
                with closing(sqlite3.connect(self.state_dir / 'bar.sqlite')) as conn:
                    before = dict(conn.execute('SELECT member,ended FROM team_shifts'))
                self.assertEqual(len(before), 6)
                self.assertTrue(all(before.values()))
            finally:
                self.stop_server(process)
            with self.assertRaises((RemoteDisconnected, ConnectionResetError)):
                requests[0].result(timeout=5)

        restarted, new_port = self.start_server()
        try:
            for client, fields, _ in pending:
                status, body = client.request(new_port, '/team-clock', fields=fields)
                self.assertEqual(status, 200)
                self.assertTrue(json.loads(body)['saved'])
            receipt = pending[0][0].request(new_port, '/team-clock?kiosk=1')[1]
            self.assertIn('Your bartender tip report was submitted with your clock-out.', receipt)
            status, report = owner.request(new_port, '/owner/team?format=csv')
            self.assertEqual(status, 200)
            by_employee = {row['Employee']: row for row in csv.DictReader(io.StringIO(report))}
            self.assertEqual(len(by_employee), 6)
            for _, _, pin, role, station, name in roster:
                row = by_employee[name]
                self.assertEqual(row['Role'], role)
                self.assertEqual(row['Clock-in station'], station)
                self.assertEqual(row['Shift status'], 'Completed')
                self.assertEqual(row['Reported POS tips'], '$35.20' if role == 'Bartender' else '')
                self.assertEqual(row['Reported cash tips'], '$18.65' if role == 'Bartender' else '')
                self.assertEqual(row['Reported barback earnings'], '$12.50' if role == 'Barback' else '')
                self.assertNotIn(pin, report)
            with closing(sqlite3.connect(self.state_dir / 'bar.sqlite')) as conn:
                self.assertEqual(dict(conn.execute('SELECT member,ended FROM team_shifts')), before)
                counts = dict(conn.execute("SELECT action,COUNT(*) FROM team_audit WHERE action IN ('in','out') GROUP BY action"))
                self.assertEqual(counts, {'in': 6, 'out': 6})
        finally:
            self.stop_server(restarted)

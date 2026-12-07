"""Verify independent web workers can initialize the same fresh state."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
START_WORKER = """
from server import STATE, app

assert app.secret_key
assert app.secret_key == (STATE / 'session-key').read_text().strip()
response = app.test_client().get('/menu-data')
assert response.status_code == 200
assert sum(map(len, response.json['menu'].values())) == 42
"""

NEW_YEAR_STARTUP = """
from datetime import datetime, timezone
from unittest.mock import patch

import flask

class NewYearClock(datetime):
    instant = datetime(2027, 1, 1, 9, 59, 59, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        stamp = cls.instant.astimezone(tz)
        return stamp if tz is not None else stamp.replace(tzinfo=None)

with patch('datetime.datetime', NewYearClock):
    from server import app

guest = app.test_client()
open_event = guest.get('/events/2/calendar.ics')
assert b'DTSTART:20261231T190000Z' in open_event.data
assert b'DTEND:20270101T100000Z' in open_event.data
assert b'UID:event-2-2026-12-31@trunksbar.local' in open_event.data

NewYearClock.instant = datetime(2027, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
next_event = guest.get('/events/2/calendar.ics')
assert b'DTSTART:20271231T190000Z' in next_event.data
assert b'DTEND:20280101T100000Z' in next_event.data
assert b'UID:event-2-2027-12-31@trunksbar.local' in next_event.data
"""


class StartupTest(unittest.TestCase):
    def test_team_clock_trusts_forwarded_https_only_from_loopback_proxy(self):
        check = """
from server import app

client = app.test_client()
origin = 'http://team.example.test'
headers = {'X-Forwarded-For': '192.0.2.42', 'X-Forwarded-Proto': 'https'}
proxied = client.get('/team-clock', base_url=origin, headers=headers,
                     environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
assert proxied.status_code == 200, proxied.status_code
cookie = proxied.headers['Set-Cookie']
assert 'Secure' in cookie and 'HttpOnly' in cookie and 'SameSite=Strict' in cookie, cookie
direct = client.get('/team-clock', base_url=origin, headers=headers,
                    environ_overrides={'REMOTE_ADDR': '192.0.2.43'})
assert direct.status_code == 308 and direct.location == 'https://team.example.test/team-clock'
direct_post = client.post('/team-clock', base_url=origin, headers=headers,
                          environ_overrides={'REMOTE_ADDR': '192.0.2.43'}, data={'action': 'login'})
assert direct_post.status_code == 403
"""
        with tempfile.TemporaryDirectory(prefix='trunks-https-proxy-') as state:
            env = {
                **os.environ, 'TRUNKS_STATE': state, 'TRUNKS_PUBLIC_URL': 'https://team.example.test',
                'TRUNKS_PREVIEW_QR_ORIGIN': '', 'TRUNKS_TRUST_LOOPBACK_PROXY': '1', 'TRUNKS_SMTP_HOST': '',
            }
            result = subprocess.run([sys.executable, '-c', check], cwd=ROOT, env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_fresh_new_year_startup_keeps_the_ongoing_overnight_event(self):
        with tempfile.TemporaryDirectory(prefix='trunks-new-year-') as state:
            env = {**os.environ, 'TRUNKS_STATE': state, 'TRUNKS_PUBLIC_URL': '', 'TRUNKS_SMTP_HOST': ''}
            result = subprocess.run([sys.executable, '-c', NEW_YEAR_STARTUP], cwd=ROOT, env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_workers_share_one_session_key_and_seed_data_once(self):
        with tempfile.TemporaryDirectory(prefix='trunks-startup-') as state:
            env = {
                **os.environ,
                'TRUNKS_STATE': state,
                'TRUNKS_OWNER_PIN': '',
                'TRUNKS_PUBLIC_URL': '',
                'TRUNKS_SMTP_HOST': '',
            }

            with ThreadPoolExecutor(max_workers=8) as pool:
                workers = [
                    pool.submit(
                        subprocess.run,
                        [sys.executable, '-c', START_WORKER],
                        cwd=ROOT,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                    for _ in range(8)
                ]
                for worker in workers:
                    result = worker.result()
                    self.assertEqual(result.returncode, 0, result.stderr)

            db = sqlite3.connect(Path(state) / 'bar.sqlite')
            try:
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                self.assertEqual(db.execute('SELECT count(*) FROM settings').fetchone(), (1,))
                self.assertEqual(db.execute('SELECT count(*) FROM drinks').fetchone(), (42,))
                self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone(), (3,))
            finally:
                db.close()

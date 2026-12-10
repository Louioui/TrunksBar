"""Exercise Team Clock's employee and owner workflows with isolated state."""

import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import io
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
import time
from threading import Barrier, Event
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo


class TeamClockTest(unittest.TestCase):
    def test_clear_recent_updates_keeps_audit_history(self):
        self.add('Bartender')
        with self.server.app.app_context():
            db = self.server.db()
            self.assertGreater(db.execute('SELECT COUNT(*) FROM team_owner_updates').fetchone()[0], 0)
            audit_before = db.execute('SELECT COUNT(*) FROM team_audit').fetchone()[0]
        result = self.post(self.owner, '/owner/team', action='clear-owner-updates')
        self.assertEqual(result.status_code, 303)
        self.assertIn('team-updates', result.headers['Location'])
        page = self.owner.get('/owner/team#team-updates')
        self.assertIn(b'Recent team updates cleared. Audit history is still available.', page.data)
        with self.server.app.app_context():
            db = self.server.db()
            self.assertEqual(db.execute('SELECT COUNT(*) FROM team_owner_updates').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM team_audit').fetchone()[0], audit_before)

    def test_missed_shift_entry_point_is_removed_but_timecard_correction_remains(self):
        self.add('Security')
        page = self.owner.get('/owner/team')
        self.assertNotIn(b'Record a missed shift', page.data)
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missed-shift', member=1,
                                   started='2025-01-01T18:00', ended='2025-01-01T23:00',
                                   reason='Paper record').status_code, 404)
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        correction = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Clock in (Pacific)', correction)
        self.assertIn(b'Save clock correction', correction)

    def seed_timecard(self, member=1, started='2025-01-01T18:00', ended='2025-01-01T23:00', reason=None):
        """Create an imported historical timecard for report/correction tests."""
        pacific = ZoneInfo('America/Los_Angeles')
        start_at = int(datetime.fromisoformat(started).replace(tzinfo=pacific).timestamp())
        end_at = int(datetime.fromisoformat(ended).replace(tzinfo=pacific).timestamp())
        with self.server.app.app_context():
            conn = self.server.db()
            employee = conn.execute('SELECT id,name,role FROM team_members WHERE id=?', (member,)).fetchone()
            with conn:
                shift = conn.execute('INSERT INTO team_shifts(member,role,started,ended,employee_name) '
                                     'VALUES (?,?,?,?,?)',
                                     (member, employee['role'], start_at, end_at, employee['name'])).lastrowid
                scheduled = conn.execute("""SELECT id,starts,ends FROM team_scheduled_shifts
                    WHERE member=? AND role=? AND canceled=0 AND starts<? AND ends>?
                    ORDER BY abs(starts-?),starts,id LIMIT 1""",
                    (member, employee['role'], end_at, start_at, start_at)).fetchone()
                if scheduled:
                    conn.execute('INSERT INTO team_shift_schedule_snapshots VALUES (?,?,?,?)',
                                 (shift, scheduled['id'], scheduled['starts'], scheduled['ends']))
                if reason:
                    conn.execute('INSERT INTO team_manual_shifts VALUES (?,?,?)',
                                 (shift, int(time.time()), reason))
            return shift

    def test_owner_recovers_missed_shift_and_clock_correction_entries(self):
        self.add('Security')
        owner = '/owner/team'
        self.seed_timecard(reason='Transcribed from the paper log')
        shift = owner + '?shift=1'
        with self.server.app.app_context():
            started, ended = self.server.db().execute('SELECT started,ended FROM team_shifts').fetchone()
        correction = dict(action='correct-time', shift=1, version=f'0:{started}:{ended}',
                          started='2025-01-01T18:30', ended='2025-01-01T23:45', reason='First tab confirmed')
        self.assertEqual(self.post(self.owner, shift, **correction).status_code, 303)
        stale = self.post(self.owner, shift, **dict(correction, ended='2025-01-02T00:00', reason='Second tab needs review')).text
        self.assertIn('<summary>Correct clock times', stale)
        self.assertIn('value="Second tab needs review"', stale)
        self.assertIn('value="2025-01-02T00:00"', stale)
        self.assertIn('I reviewed the current times', stale)
        self.assertIn('11:45 PM PST', stale)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_time_history').fetchone()[0], 1)

    def test_owner_profile_returns_only_matching_draft_and_current_conflicting_values(self):
        self.add('Security')
        self.add('Barback')
        path = '/owner/team'
        fields = dict(action='edit-employee', member=1, previous_name='Sample employee', previous_role='Security',
                      profile_version=0, name='Owner saved this name', role='Security', phone='555-0100')
        self.assertEqual(self.post(self.owner, path, **fields).status_code, 303)
        stale = self.post(self.owner, path, **dict(fields, name='My unsaved name', phone='555-9999')).text
        self.assertIn('id="employee-1" open', stale)
        self.assertNotIn('id="employee-2" open', stale)
        self.assertEqual(stale.count('value="My unsaved name"'), 1)
        self.assertIn('Current profile: Owner saved this name', stale)
        self.assertIn('555-0100', stale)
        self.assertIn('I reviewed the current profile and want to apply my entries.', stale)

    def test_owner_timecard_pages_preserve_filtered_totals_and_full_exports(self):
        self.add('Security')
        start = int(time.time()) - 90 * 86400
        with self.server.app.app_context(), self.server.db() as conn:
            conn.executemany('INSERT INTO team_shifts(member,role,started,ended) VALUES (1,?,?,?)',
                             (('Security', start + day * 86400, start + day * 86400 + 8 * 3600) for day in range(52)))
        path = '/owner/team?role=Security'
        first = self.owner.get(path).data
        self.assertIn('Showing 1–50 of 52 timecards'.encode(), first)
        self.assertIn(b'52 shifts', first)
        self.assertIn(b'role=Security&amp;report_page=2#team-reports', first)
        self.assertIn(b'role=Security&amp;print_all=1#team-print', first)
        second = self.owner.get(path + '&report_page=2').data
        self.assertIn('Showing 51–52 of 52 timecards'.encode(), second)
        self.assertIn(b'52 shifts', second)
        self.assertNotIn(b'Next page', second)
        full = self.owner.get(path + '&print_all=1').data
        self.assertIn(b'Print or save PDF', full)
        self.assertIn(b'Back to timecard pages', full)
        self.assertNotIn(b'Timecard pages', full)
        download = self.owner.get(path + '&report_page=2&format=csv')
        self.assertEqual(len(list(csv.DictReader(io.StringIO(download.text)))), 52)

    def test_owner_updates_link_records_and_coalesce_reader_incidents(self):
        self.add('Bartender')
        owner_path = '/owner/team'
        badge = 'ACR122U-04010203'
        for value in (badge, 'ACR122U-04010204'):
            self.assertEqual(self.post(self.owner, owner_path, action='register-nfc', member=1,
                                       credential=value).status_code, 303)
        self.assertEqual(self.post(self.owner, owner_path, action='disable-credential', member=1,
                                   kind='NFC').status_code, 303)
        with patch('time.time', return_value=time.time()):
            for _ in range(2):
                self.assertEqual(self.post(self.worker, '/team-clock/reader-unavailable').status_code, 204)
                self.assertIn(b'Badge disabled', self.login(credential=badge, pin='').data)
                self.assertIn(b'Card not recognized', self.login(credential='ACR122U-04010205', pin='').data)
        self.assertEqual(self.worker.post('/team-clock/reader-unavailable').status_code, 403)
        day = datetime.now(ZoneInfo('America/Los_Angeles')).date() + timedelta(days=2)
        self.assertEqual(self.post(self.owner, owner_path, action='schedule-add', member=1, role='Bartender',
                                   started=f'{day}T17:00', ended=f'{day}T23:00').status_code, 303)
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1,
                                   card_tips='12.50', cash_tips='2.25').status_code, 303)
        self.assertEqual(self.post(self.owner, owner_path, action='reset-pin', member=1).status_code, 200)
        page = self.owner.get(owner_path).data
        for message in (b'Employee added', b'Personal PIN reset', b'NFC badge assigned', b'NFC badge replaced',
                        b'NFC badge disabled', b'Disabled badge scanned', b'Unknown badge scanned',
                        b'NFC reader unavailable', b'Shift assigned', b'Tip report submitted'):
            self.assertEqual(page.count(message), 1, message)
        self.assertIn(b'scheduled_shift=1#schedule-editor', page)
        self.assertIn(b'shift=1#team-reports">Tip report submitted</a>', page)
        self.assertIn(b'employee_profile=1#employee-1">Personal PIN reset</a>', page)
        following_link = self.owner.get(f'{owner_path}?scheduled_shift=1').data
        self.assertIn(b'id="schedule-editor" open', following_link)
        self.assertIn(f'value="{day}T17:00:00"'.encode(), following_link)
        self.assertIn(b'id="employee-1" open', self.owner.get(f'{owner_path}?employee_profile=1').data)
        self.assertNotIn(badge.encode(), page)
        self.assertNotIn(b'Recent team updates', self.worker.get('/team-clock').data)
        denied = self.worker.get(owner_path)
        self.assertEqual(denied.status_code, 302)
        self.assertIn('/staff', denied.headers['Location'])

    def test_sample_nfc_badges_cannot_be_registered_or_used_in_regular_team_clock(self):
        from team_clock import badge_digest

        self.add('Security')
        demo_card = 'DEMO-NFC-CARD'
        page = self.post(self.owner, '/owner/team', action='register-nfc', member=1, credential=demo_card)
        self.assertIn(b'Tap a card on the Mac reader before saving.', page.data)
        with self.server.app.app_context(), self.server.db() as conn:
            self.assertFalse(conn.execute('SELECT 1 FROM team_badges').fetchone())
            conn.execute("""INSERT INTO team_badges(member,kind,digest,issued,status)
                         VALUES (1,'NFC',?,0,'Active')""", (badge_digest(demo_card),))
        self.assertIn(b'Card not recognized', self.login(credential=demo_card, pin='').data)
        self.assertNotIn(b'Tap sample card', self.worker.get('/team-clock').data)

    def test_reader_connection_is_allowed_only_on_clock_and_owner_console(self):
        policy = "connect-src 'self' http://127.0.0.1:8765/scan;"
        for client, path in ((self.worker, '/team-clock?kiosk=1'), (self.owner, '/owner/team')):
            response = client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn(policy, response.headers['Content-Security-Policy'])
        for path in ('/', '/menu', '/staff', '/team-setup'):
            response = self.worker.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('127.0.0.1:8765', response.headers['Content-Security-Policy'])

    def test_owner_can_retry_a_duplicate_pin_without_losing_employee_details(self):
        self.add('Bartender')
        draft = dict(action='add', name='New test employee', role='Barback',
                     email='example@example.test', phone='555-0109', hire_date='2025-02-03',
                     pin='654321')
        rejected = self.post(self.owner, '/owner/team', **draft)
        self.assertEqual(rejected.status_code, 400)
        self.assertIn(b'Choose a different personal PIN and try again.', rejected.data)
        self.assertIn(b'aria-describedby="employee-pin-error"', rejected.data)
        self.assertIn(b'id="employee-1"', rejected.data)
        for field in ('name', 'email', 'phone', 'hire_date'):
            self.assertIn(f'value="{draft[field]}"'.encode(), rejected.data)
        self.assertIn(b'<option selected>Barback</option>', rejected.data)
        self.assertNotIn(draft['pin'].encode(), rejected.data)
        with self.server.app.app_context():
            conn = self.server.db()
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM team_members').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM team_member_profiles').fetchone()[0], 0)
        self.assertEqual(self.post(self.owner, '/owner/team', **dict(draft, pin='654323')).status_code, 303)
        self.assertIn(b'New test employee', self.owner.get('/owner/team').data)

    def test_owner_schedule_rejects_overlapping_assignments_and_edits(self):
        self.add('Security')
        self.add('Security')
        day = datetime.now(ZoneInfo('America/Los_Angeles')).date() + timedelta(days=2)
        first = dict(role='Security', started=f'{day}T17:00', ended=f'{day}T20:00')
        adjacent = dict(first, started=f'{day}T20:00', ended=f'{day}T23:00')
        overlap = dict(first, started=f'{day}T19:00', ended=f'{day}T22:00')
        for member, fields in ((1, first), (1, adjacent), (2, overlap)):
            result = self.post(self.owner, '/owner/team', action='schedule-add', member=member, **fields)
            self.assertEqual(result.status_code, 303)
        rejected_add = self.post(self.owner, '/owner/team', action='schedule-add', member=1, **overlap)
        rejected_edit = self.post(self.owner, '/owner/team', action='schedule-edit',
                                  scheduled_shift=2, version=1, **overlap)
        for rejected in (rejected_add, rejected_edit):
            self.assertIn(b'already has a Security shift', rejected.data)
            self.assertIn(b'Choose non-overlapping times.', rejected.data)
            self.assertIn(f'value="{overlap["started"]}"'.encode(), rejected.data)
        with self.server.app.app_context():
            conn = self.server.db()
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM team_scheduled_shifts').fetchone()[0], 3)
            self.assertEqual(conn.execute('SELECT version FROM team_scheduled_shifts WHERE id=2').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM team_schedule_notices').fetchone()[0], 3)
        self.assertEqual(self.post(self.owner, '/owner/team', action='schedule-cancel',
                                   scheduled_shift=1, version=1).status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='schedule-edit',
                                   scheduled_shift=2, version=1, **overlap).status_code, 303)

    def test_owner_and_employee_csv_keep_clock_times_and_corrections_in_one_snapshot(self):
        self.add('Security')
        self.assertEqual(self.login().status_code, 303)
        self.seed_timecard(reason='Paper timecard')
        other_owner = self.server.app.test_client()
        other_owner.get('/staff')
        self.assertEqual(self.post(other_owner, '/staff', action='login', password='92617304').status_code, 303)
        with self.server.app.app_context():
            conn = self.server.db()
            # Permit the correction to commit while the two report readers are paused.
            self.assertEqual(conn.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            started, ended = conn.execute('SELECT started, ended FROM team_shifts WHERE id=1').fetchone()
        reads_started = Barrier(3, timeout=6)
        correction_committed = Event()

        def download(client, path):
            def trace(frame, event, _):
                # Pause the request after it has read the punches but before it reads the corrections.
                if event == 'call' and frame.f_code.co_name == 'time_changes':
                    reads_started.wait()
                    if not correction_committed.wait(6):
                        raise TimeoutError('Correction did not finish during the export')
                return None

            sys.settrace(trace)
            try:
                return client.get(path)
            finally:
                sys.settrace(None)

        reports = ((other_owner, '/owner/team?shift=1&format=csv'),
                   (self.worker, '/team-clock?record=1&format=csv'))
        reason = 'Confirmed clock-out against paper log'
        with ThreadPoolExecutor(2) as pool:
            downloads = [pool.submit(download, client, path) for client, path in reports]
            try:
                reads_started.wait()
                self.assertEqual(self.post(self.owner, '/owner/team', action='correct-time', shift=1,
                                           version=f'0:{started}:{ended}', started='2025-01-01T18:00',
                                           ended='2025-01-01T22:00', reason=reason).status_code, 303)
            finally:
                correction_committed.set()
            for task in downloads:
                response = task.result(timeout=6)
                self.assertEqual(response.status_code, 200)
                row = next(csv.DictReader(io.StringIO(response.text)))
                self.assertIn('11:00 PM', row['Clock out'])
                self.assertEqual(float(row['Hours']), 5.0)
                self.assertNotIn(reason, row['Correction history'])
        for client, path in reports:
            response = client.get(path)
            self.assertEqual(response.status_code, 200)
            row = next(csv.DictReader(io.StringIO(response.text)))
            self.assertIn('10:00 PM', row['Clock out'])
            self.assertEqual(float(row['Hours']), 4.0)
            self.assertIn(reason, row['Correction history'])

    def test_owner_can_issue_replace_and_disable_sign_in_credentials(self):
        self.add('Bartender')
        issue = self.post(self.owner, '/owner/team', action='issue-qr', member=1)
        self.assertEqual(issue.status_code, 303)
        with self.server.app.app_context():
            old = self.server.db().execute("SELECT qr_token FROM team_badges WHERE member=1 AND kind='QR' AND status='Active'").fetchone()[0]
        qr_download = self.owner.get('/owner/team/qr/1.png')
        self.assertEqual(qr_download.mimetype, 'image/png')
        self.assertIn('no-store', qr_download.headers['Cache-Control'])
        self.assertEqual(self.worker.get('/owner/team/qr/1.png').status_code, 403)
        self.assertEqual(self.login(credential=old, pin='').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='issue-qr', member=1).status_code, 303)
        self.assertIn(b'Your session ended. Sign in again to use Team Clock.', self.worker.get('/team-clock').data)
        retired = self.login(credential=old, pin='')
        self.assertIn(b'Badge disabled.', retired.data)
        self.assertNotIn(old.encode(), retired.data)
        self.assertNotIn(b'Sample employee', retired.data)
        with self.server.app.app_context():
            new_qr = self.server.db().execute("SELECT qr_token FROM team_badges WHERE member=1 AND kind='QR' AND status='Active'").fetchone()[0]
        self.assertNotEqual(new_qr, old)
        self.assertEqual(self.login(credential=new_qr, pin='').status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.post(self.owner, '/owner/team', action='register-nfc', member=1,
                                   credential='ACR122U-04A1B2C3').status_code, 303)
        self.add('Barback')
        duplicate = self.post(self.owner, '/owner/team', action='register-nfc', member=2,
                              credential='ACR122U-04A1B2C3')
        self.assertIn(b'already assigned', duplicate.data)
        self.assertEqual(self.login(credential='ACR122U-04A1B2C3', pin='').status_code, 303)
        self.assertIn(b'TB-0001', self.worker.get('/team-clock').data)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.post(self.owner, '/owner/team', action='disable-credential', member=1, kind='NFC').status_code, 303)
        owner_page = self.owner.get('/owner/team').data
        self.assertNotIn(b'Badge and sign-in access', owner_page)
        self.assertNotIn(b'Assign NFC card', owner_page)
        self.assertNotIn(b'Issue QR badge', owner_page)
        self.assertIn(b'Badge disabled.', self.login(credential='ACR122U-04A1B2C3', pin='').data)
        self.assertEqual(self.login(credential='', pin='654321').status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.post(self.owner, '/owner/team', action='disable', member=1).status_code, 303)
        self.assertIn(b'Badge disabled.', self.login(credential=new_qr, pin='').data)
        self.assertIn(b'Check your PIN', self.login(credential='', pin='654321').data)

    def test_shared_kiosk_shows_schedule_status_after_sign_in(self):
        self.add('Security')
        self.assertEqual(self.login(kiosk='1').status_code, 303)
        self.assertIn(b'No shift scheduled today', self.worker.get('/team-clock?kiosk=1').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='signout').status_code, 303)
        signed_out = self.worker.get('/team-clock?kiosk=1').data
        self.assertIn(b'Signed out', signed_out)
        self.assertNotIn(b'Sample employee', signed_out)
        now = int(time.time())
        with self.server.app.app_context(), self.server.db() as database:
            database.execute('INSERT INTO team_scheduled_shifts(member,role,starts,ends) VALUES (1,?,?,?)',
                             ('Security', now - 900, now + 3600))
        self.assertEqual(self.login(kiosk='1').status_code, 303)
        page = self.worker.get('/team-clock?kiosk=1').data
        self.assertIn(b'Scheduled today: Security', page)
        self.assertIn(b'TB-0001', page)

    def test_badge_token_is_not_echoed_into_login_page_or_url_prefill(self):
        token = 'sensitive-test-badge-token-12345'
        self.assertNotIn(token.encode(), self.worker.get('/team-clock?card=' + token).data)
        failed = self.post(self.worker, '/team-clock', action='login', credential=token, pin='')
        self.assertIn(b'Card not recognized', failed.data)
        self.assertNotIn(token.encode(), failed.data)
        unknown_qr = self.post(self.worker, '/team-clock', action='login', credential=token,
                               credential_kind='QR', pin='')
        self.assertIn(b'QR code not recognized', unknown_qr.data)
        self.assertNotIn(token.encode(), unknown_qr.data)

    def test_badge_enrollment_closes_the_connection_after_success_or_rejection(self):
        import sqlite3
        from nfc_bridge import enroll
        self.add('Security')
        self.add('Security')
        with self.server.app.app_context():
            path = self.server.db().execute('PRAGMA database_list').fetchone()[2]
        for member, rejected in ((1, False), (2, True)):
            connection = sqlite3.connect(path)
            with patch('nfc_bridge.sqlite3.connect', return_value=connection):
                if rejected:
                    with self.assertRaisesRegex(ValueError, 'already assigned'):
                        enroll(path, member, '04A1B2C3')
                else:
                    enroll(path, member, '04A1B2C3')
            with self.assertRaisesRegex(sqlite3.ProgrammingError, 'closed database'):
                connection.execute('SELECT 1')
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute("SELECT member FROM team_badges WHERE status='Active'").fetchone()[0], 1)

    def test_fake_acr122u_and_qr_scans_sign_in_directly_and_replacement_revokes_old_card(self):
        from nfc_bridge import credential, enroll, issue_qr
        self.add('Bartender')
        self.add('Barback')
        class FakeReader:
            uid = '04A1B2C3'
            def read_uid(self):
                return self.uid
        reader = FakeReader()
        with self.server.app.app_context():
            path = self.server.db().execute('PRAGMA database_list').fetchone()[2]
        enroll(path, 1, reader.read_uid())
        self.assertEqual(self.login(credential=credential(reader.read_uid()), pin='').status_code, 303)
        self.assertIn(b'TB-0001', self.worker.get('/team-clock').data)
        self.post(self.worker, '/team-clock', action='signout')
        reader.uid = '04D4E5F6'
        enroll(path, 1, reader.read_uid())
        self.assertIn(b'Badge disabled.', self.login(credential=credential('04A1B2C3'), pin='').data)
        self.assertEqual(self.login(credential=credential(reader.read_uid()), pin='').status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertIn(b'Card not recognized', self.login(credential='TB-0001', pin='').data)
        self.assertEqual(self.login(credential='', pin='654321').status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        qr_path = Path(path).parent / 'badge.png'
        issue_qr(path, 2, qr_path)
        with self.server.app.app_context():
            qr = self.server.db().execute("SELECT qr_token FROM team_badges WHERE member=2 AND kind='QR' AND status='Active'").fetchone()[0]
        self.assertTrue(qr_path.is_file())
        self.assertEqual(self.login(credential=qr, pin='').status_code, 303)
        self.assertIn(b'TB-0002', self.worker.get('/team-clock').data)
        issue_qr(path, 2, qr_path)
        self.assertIn(b'Your session ended. Sign in again to use Team Clock.', self.worker.get('/team-clock').data)
        self.assertIn(b'Badge disabled.', self.login(credential=qr, pin='').data)
        # Keyfobs use the same PC/SC UID path as cards, including longer UIDs.
        keyfob_uid = '04A1B2C3D4E5F6'
        enroll(path, 2, keyfob_uid)
        self.assertEqual(self.login(credential=credential(keyfob_uid), pin='').status_code, 303)
        self.assertIn(b'TB-0002', self.worker.get('/team-clock').data)
        self.post(self.worker, '/team-clock', action='signout')
        with self.server.app.app_context():
            database = self.server.db()
            actions = [row[0] for row in database.execute(
                'SELECT action FROM team_audit WHERE member IN (1,2) ORDER BY rowid')]
            self.assertIn('Owner replaced NFC credential', actions)
            self.assertIn('Owner replaced QR credential', actions)
            self.assertEqual(database.execute("SELECT COUNT(*) FROM team_badges WHERE status='Active' AND member=2 AND kind='QR'").fetchone()[0], 1)

    def setUp(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            'TRUNKS_STATE': state,
            'TRUNKS_OWNER_PIN': '92617304',
            'TRUNKS_PUBLIC_URL': '',
            'TRUNKS_SMTP_HOST': '',
        }))
        spec = spec_from_file_location('_team_clock_test_server', Path(__file__).resolve().parents[1] / 'server.py')
        self.server = module_from_spec(spec)
        spec.loader.exec_module(self.server)
        self.owner = self.server.app.test_client()
        self.worker = self.server.app.test_client()
        self.owner.get('/staff')
        self.worker.get('/team-clock')
        self.assertEqual(self.post(self.owner, '/staff', action='login', password='92617304').status_code, 303)

    def post(self, client, path, *, json=False, **fields):
        with client.session_transaction() as state:
            fields['csrf'] = state['csrf']
        return client.post(path, data=fields, headers={'Accept': 'application/json'} if json else {})

    def add(self, role, pin=None):
        with self.server.app.app_context():
            next_id = self.server.db().execute('SELECT COALESCE(MAX(id),0)+1 FROM team_members').fetchone()[0]
        if pin is None:
            pin = str(654320 + next_id)
        return self.post(self.owner, '/owner/team', action='add', role=role, name='Sample employee', pin=pin)

    def login(self, credential='TB-0001', pin=None, kiosk='0'):
        if pin is None:
            pin = str(654320 + int(credential[3:])) if credential.startswith('TB-') else '654321'
        return self.post(self.worker, '/team-clock', action='login', credential=credential, pin=pin, kiosk=kiosk)

    def test_one_time_setup_and_owner_privacy(self):
        self.assertIn(b'href="/owner/team">Team Clock Owner Console', self.owner.get('/staff').data)
        self.assertIn(b'<title>Website settings', self.owner.get('/staff').data)
        self.assertIn(b'<title>Owner sign-in', self.worker.get('/staff').data)
        self.assertNotIn(b'Team Clock Owner Console', self.worker.get('/staff').data)
        invited = self.add('Barback', pin='')
        code = re.search(rb'<code>([A-Za-z0-9_-]{43})</code>', invited.data)[1].decode()
        self.assertNotIn(code.encode(), self.owner.get('/owner/team').data)
        setup = dict(code=code, pin='654321', confirm='654321')
        self.assertEqual(self.owner.get('/owner/team/card/1').status_code, 404)
        self.assertIn(b'Your PIN is set', self.post(self.worker, '/team-setup', **setup).data)
        self.assertIn(b'already used', self.post(self.worker, '/team-setup', **setup).data)
        self.assertEqual(self.owner.get('/owner/team/card/1').status_code, 404)
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.worker.get('/owner/team/audit').status_code, 403)
        self.assertEqual(self.worker.get('/owner/team?format=csv').status_code, 302)

    def test_expired_invitation_requires_a_new_owner_issued_code(self):
        initial = self.add('Barback', pin='')
        original = re.search(rb'<code>([A-Za-z0-9_-]{43})</code>', initial.data)[1].decode()
        fields = dict(pin='654321', confirm='654321')
        with self.server.app.app_context():
            expiration = self.server.db().execute('SELECT expires FROM team_invitations WHERE member=1').fetchone()[0]
        with patch('team_clock.time') as clock:
            clock.time.return_value = expiration
            result = self.post(self.worker, '/team-setup', code=original, **fields)
        self.assertIn(b'invalid, expired, or already used', result.data)
        self.assertIn(b'Check your', self.login().data)
        reissued = self.post(self.owner, '/owner/team', action='reset-pin', member=1)
        fresh = re.search(rb'<code>([A-Za-z0-9_-]{43})</code>', reissued.data)[1].decode()
        self.assertNotEqual(fresh, original)
        old = self.post(self.worker, '/team-setup', code=original, **fields)
        self.assertIn(b'invalid, expired, or already used', old.data)
        self.assertIn(b'Your PIN is set', self.post(self.worker, '/team-setup', code=fresh, **fields).data)
        self.assertEqual(self.login().status_code, 303)

    @unittest.skip('badge management was removed from the owner workflow')
    def test_pin_reset_does_not_reactivate_a_disabled_qr_badge(self):
        self.add('Security')
        with self.server.app.app_context():
            badge = self.server.db().execute("SELECT id FROM team_badges WHERE kind='QR'").fetchone()[0]
        self.assertEqual(self.post(self.owner, '/owner/team', action='revoke', member=1, badge=badge).status_code, 303)
        reset = self.post(self.owner, '/owner/team', action='reset-pin', member=1)
        code = re.search(rb'<code>([A-Za-z0-9_-]{43})</code>', reset.data)[1].decode()
        self.assertIn(b'Your PIN is set', self.post(
            self.worker, '/team-setup', code=code, pin='246810', confirm='246810').data)
        self.assertEqual(self.owner.get('/owner/team/card/1').status_code, 404)
        self.assertEqual(self.login(pin='246810').status_code, 303)

    def test_pin_only_identifies_the_correct_employee_and_rejects_duplicates(self):
        self.add('Bartender')
        self.add('Security')
        self.assertEqual(self.add('Barback', pin='654322').status_code, 400)
        self.assertEqual(self.login(credential='', pin='654322').status_code, 303)
        self.assertIn(b'TB-0002', self.worker.get('/team-clock').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT member FROM team_shifts').fetchone()[0], 2)
            self.assertEqual(self.server.db().execute('SELECT identification FROM team_sessions').fetchone()[0], 'Personal PIN')

    def test_old_shared_pin_never_selects_a_coworker(self):
        self.add('Security')
        self.add('Barback')
        with self.server.app.app_context():
            conn = self.server.db()
            with conn:
                conn.execute('UPDATE team_members SET pin=(SELECT pin FROM team_members WHERE id=1) WHERE id=2')
                conn.execute('DELETE FROM team_pin_lookup')
        self.assertEqual(self.login().status_code, 303)
        self.assertIn(b'needs to be reset by the owner', self.worker.get('/team-clock').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='change-pin',
                                  current_pin='654321', new_pin='028461', confirm_pin='028461').status_code, 404)
        reset = self.post(self.owner, '/owner/team', action='reset-pin', member=1)
        code = re.search(rb'<code>([A-Za-z0-9_-]{43})</code>', reset.data)[1].decode()
        self.assertIn(b'Your PIN is set', self.post(self.worker, '/team-setup',
                                                   code=code, pin='028461', confirm='028461').data)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.login(credential='TB-0002', pin='654321').status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertIn(b'Check your PIN', self.login(credential='', pin='654321').data)
        self.assertEqual(self.login(credential='', pin='028461').status_code, 303)

    def test_owner_pin_reset_ends_other_sessions(self):
        self.assertEqual(self.add('Security').status_code, 303)
        self.assertEqual(self.login().status_code, 303)
        other = self.server.app.test_client()
        other.get('/team-clock')
        self.assertEqual(self.post(other, '/team-clock', action='login',
                                   credential='TB-0001', pin='654321').status_code, 303)
        reset = self.post(self.owner, '/owner/team', action='reset-pin', member=1)
        code = re.search(rb'<code>([A-Za-z0-9_-]{43})</code>', reset.data)[1].decode()
        self.assertEqual(self.post(other, '/team-clock', action='in').status_code, 403)
        self.assertIn(b'Your PIN is set', self.post(self.worker, '/team-setup',
                                                   code=code, pin='654322', confirm='654322').data)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertIn(b'Check your', self.login().data)
        self.assertEqual(self.login(pin='654322').status_code, 303)

    def test_owner_can_reactivate_employee_without_losing_history(self):
        self.add('Security')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1).status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='disable', member=1).status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='signout').status_code, 303)
        self.assertIn(b'Check your', self.login().data)
        inactive = self.owner.get('/owner/team').data
        self.assertIn(b'Reactivate employee and issue PIN setup code', inactive)
        response = self.post(self.owner, '/owner/team', action='activate', member=1)
        self.assertEqual(response.status_code, 200)
        code = re.search(rb'<code>([A-Za-z0-9_-]{43})</code>', response.data)[1].decode()
        self.assertIn(b'Your PIN is set', self.post(self.worker, '/team-setup',
                                                   code=code, pin='289640', confirm='289640').data)
        self.assertEqual(self.login(pin='289640').status_code, 303)
        self.assertIn(b'My shift records', self.worker.get('/team-clock').data)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_shifts').fetchone()[0], 1)
        self.assertIn(b'reactivated employee', self.owner.get('/owner/team/audit').data)

    def test_employee_contact_is_owner_only_and_updates_are_versioned(self):
        self.assertEqual(self.add('Security').status_code, 303)
        profile = dict(action='edit-employee', member=1, name='Sample employee', role='Security',
                       previous_name='Sample employee', previous_role='Security', profile_version=0,
                       email='sample@example.test', phone='555-0101', hire_date='2025-12-01')
        self.assertEqual(self.post(self.owner, '/owner/team', **profile).status_code, 303)
        self.assertIn(b'sample@example.test', self.owner.get('/owner/team').data)
        self.assertIn(b'profile changed', self.post(self.owner, '/owner/team', **profile).data)
        self.assertEqual(self.login().status_code, 303)
        self.assertNotIn(b'sample@example.test', self.worker.get('/team-clock').data)
        profile.update(profile_version=1, hire_date='2025-02-30')
        self.assertIn(b'Enter a valid email', self.post(self.owner, '/owner/team', **profile).data)

    def test_renamed_employee_keeps_name_on_earlier_timecard(self):
        self.add('Security')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='0').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='edit-employee', member=1,
                                   name='Updated employee', role='Security', previous_name='Sample employee',
                                   previous_role='Security', profile_version=0).status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        export = self.owner.get('/owner/team?format=csv').get_data(as_text=True)
        rows = list(csv.DictReader(io.StringIO(export)))
        self.assertCountEqual([(row['Employee ID'], row['Employee'], row['Shift status']) for row in rows], [
            ('TB-0001', 'Sample employee', 'Completed'),
            ('TB-0001', 'Updated employee', 'Clocked in'),
        ])

    def test_employee_pin_change_is_unavailable(self):
        self.add('Security')
        self.login()
        change = dict(action='change-pin', current_pin='000000', new_pin='654322', confirm_pin='654322')
        self.assertEqual(self.post(self.worker, '/team-clock', **change).status_code, 404)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)

    def test_employee_photo_upload_is_unavailable(self):
        self.add('Security')
        path = '/owner/team/photo/1'
        self.assertEqual(self.owner.get(path).status_code, 404)
        self.assertEqual(self.post(self.owner, path, action='upload').status_code, 404)

    def test_employee_creation_rejects_old_photo_upload(self):
        fields = dict(action='add', role='Security', name='New employee')
        invalid = self.post(self.owner, '/owner/team', **fields, photo=(io.BytesIO(b'invalid'), 'bad.png'))
        self.assertEqual(invalid.status_code, 400)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_members').fetchone()[0], 0)
        created = self.post(self.owner, '/owner/team', **fields)
        self.assertIn(b'one-time setup code', created.data)
        self.assertEqual(self.owner.get('/owner/team/photo/1').status_code, 404)

    def test_successful_kiosk_logins_do_not_consume_failed_pin_budget(self):
        self.add('Security')
        with patch('team_clock.time.time', return_value=time.time()):
            self.assertIn(b'Check your', self.login(pin='000000', kiosk='1').data)
            for _ in range(16):
                self.assertEqual(self.login(kiosk='1').status_code, 303)
                self.assertEqual(self.post(self.worker, '/team-clock', action='signout').status_code, 303)
            for _ in range(14):
                self.assertIn(b'Check your', self.login(pin='000000', kiosk='1').data)
            self.assertEqual(self.login(pin='000000', kiosk='1').status_code, 429)

    def test_kiosk_retry_cannot_record_a_second_action(self):
        self.assertEqual(self.add('Security').status_code, 303)
        self.assertEqual(self.login(kiosk='1').status_code, 303)
        submission = secrets.token_urlsafe(24)
        for _ in range(2):
            result = self.post(self.worker, '/team-clock', json=True, action='in', submission=submission)
            self.assertEqual(result.json, {'saved': True, 'destination': '/team-clock?kiosk=1'})
        self.assertIn(b'USB QR scanner or badge code', self.worker.get('/team-clock?kiosk=1').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1).status_code, 403)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_shifts').fetchone()[0], 1)

    def test_bartender_clock_out_retry_preserves_tip_amount_and_original_punch(self):
        self.add('Bartender')
        self.assertEqual(self.login(kiosk='1').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in',
                                   submission=secrets.token_urlsafe(24)).status_code, 303)
        self.assertEqual(self.login(kiosk='1').status_code, 303)
        submitted = dict(action='out', shift=1, card_tips='100', cash_tips='25.05', submission=secrets.token_urlsafe(24))
        self.assertEqual(self.post(self.worker, '/team-clock', json=True, **submitted).status_code, 200)
        first_receipt = self.worker.get('/team-clock?kiosk=1').data
        self.assertIn(b'data-shared-clock-receipt', first_receipt)
        self.assertIn(b'<strong>Clocked out</strong>', first_receipt)
        self.assertIn('Sample · Bartender'.encode(), first_receipt)
        self.assertIn(b'Your bartender tip report was submitted', first_receipt)
        self.assertNotIn(b'25.05', first_receipt)
        with self.server.app.app_context():
            saved_at = self.server.db().execute('SELECT ended FROM team_shifts').fetchone()[0]
        altered = dict(submitted, cash_tips='25.06')
        self.assertEqual(self.post(self.worker, '/team-clock', json=True, **altered).status_code, 409)
        with patch('team_clock.time') as clock:
            clock.time.return_value = saved_at + 10
            retry = self.post(self.worker, '/team-clock', json=True, **submitted)
        self.assertEqual(retry.json, {'saved': True, 'destination': '/team-clock?kiosk=1'})
        retried = self.worker.get('/team-clock?kiosk=1').data
        pattern = rb'<div class="clock-receipt".*?</div></div>'
        self.assertEqual(re.search(pattern, retried, re.S).group(), re.search(pattern, first_receipt, re.S).group())
        self.assertNotIn(b'data-shared-clock-receipt', self.worker.get('/team-clock?kiosk=1').data)
        with self.server.app.app_context():
            db = self.server.db()
            self.assertEqual([tuple(row) for row in db.execute('SELECT ended,tips,barback FROM team_shifts')],
                             [(saved_at, 12505, None)])
            self.assertEqual(tuple(db.execute('SELECT card,cash FROM team_tip_details').fetchone()), (10000, 2505))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM team_audit WHERE action='out'").fetchone()[0], 1)
        printed = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Cash $25.05', printed)
        self.assertIn(b'POS $100.00', printed)
        exported = next(csv.DictReader(io.StringIO(
            self.owner.get('/owner/team?shift=1&format=csv').get_data(as_text=True))))
        self.assertEqual(exported['Reported POS tips'], '$100.00')
        self.assertEqual(exported['Reported cash tips'], '$25.05')

    def test_failed_tip_write_rolls_back_clock_out_and_allows_one_retry(self):
        self.add('Bartender')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        with self.server.app.app_context(), self.server.db() as conn:
            conn.execute("""CREATE TRIGGER test_fail_tip_insert BEFORE INSERT ON team_tip_details
                BEGIN SELECT RAISE(ABORT, 'Simulated test storage failure'); END""")
        fields = dict(action='out', shift=1, card_tips='50.15', cash_tips='10.30', submission=secrets.token_urlsafe(24))
        with self.assertLogs(self.server.app.logger, level='ERROR'):
            failed = self.post(self.worker, '/team-clock', json=True, **fields)
        self.assertEqual(failed.status_code, 500)
        self.assertNotIn(b'Simulated test storage failure', failed.data)
        with self.server.app.app_context(), self.server.db() as conn:
            self.assertEqual(tuple(conn.execute('SELECT ended,tips FROM team_shifts').fetchone()), (None, None))
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM team_tip_details').fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM team_audit WHERE action='out'").fetchone()[0], 0)
            conn.execute('DROP TRIGGER test_fail_tip_insert')
        for _ in range(2):
            self.assertTrue(self.post(self.worker, '/team-clock', json=True, **fields).json['saved'])
        with self.server.app.app_context():
            conn = self.server.db()
            self.assertEqual(tuple(conn.execute('SELECT card,cash FROM team_tip_details').fetchone()), (5015, 1030))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM team_audit WHERE action='out'").fetchone()[0], 1)

    def test_saving_a_punch_updates_expiration_but_retains_session_creation(self):
        self.add('Security')
        at = int(time.time())
        with patch('team_clock.time') as clock:
            clock.time.return_value = at
            self.assertEqual(self.login().status_code, 303)
            clock.time.return_value = at + 30
            self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        with self.server.app.app_context():
            session_times = self.server.db().execute('SELECT created_at,expires FROM team_sessions').fetchone()
            self.assertEqual(tuple(session_times), (at, at + 210))

    def test_kiosk_records_station_from_authenticated_session(self):
        self.add('Security')
        sign_in = self.post(self.worker, '/team-clock', action='login',
                            credential='TB-0001', pin='654321', kiosk=1, station='Front Bar')
        self.assertIn('station=Front+Bar', sign_in.location)
        result = self.post(self.worker, '/team-clock', json=True, action='in', station='Different',
                           submission=secrets.token_urlsafe(24))
        self.assertIn('station=Front+Bar', result.json['destination'])
        export = self.owner.get('/owner/team?format=csv&shift=1').get_data(as_text=True)
        self.assertEqual(next(csv.DictReader(io.StringIO(export)))['Clock-in station'], 'Front Bar')

    def test_security_breaks_reduce_work_time_and_show_no_tip_inputs(self):
        self.add('Security')
        self.login()
        now = int(time.time())
        punches = [('in', 0), ('break', 30), ('resume', 45), ('out', 60)]
        for action, minute in punches:
            with patch('team_clock.time.time', return_value=now + minute * 60):
                with self.server.app.app_context(), self.server.db() as db:
                    db.execute('UPDATE team_sessions SET expires=?', (now + minute * 60 + 180,))
                if action == 'out':
                    preview = self.worker.get('/team-clock').data
                    self.assertIn(b'0h 45m worked as of', preview)
                    self.assertIn(b'15m breaks', preview)
                self.assertEqual(self.post(self.worker, '/team-clock', action=action,
                                           shift='' if action == 'in' else 1).status_code, 303)
                if action == 'in':
                    clock_screen = self.worker.get('/team-clock').data
                    self.assertIn(b'Clock out', clock_screen)
                    self.assertNotIn(b'Reported tips from POS', clock_screen)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'0h 45m recorded', report)
        pacific = ZoneInfo('America/Los_Angeles')
        created = datetime.fromtimestamp(now, pacific).strftime('%b %d, %Y · %I:%M %p %Z')
        updated = datetime.fromtimestamp(now + 3600, pacific).strftime('%b %d, %Y · %I:%M %p %Z')
        self.assertIn(f'Record created {created} · Last recorded change {updated}'.encode(), report)

    def test_timecard_review_reopens_after_clock_correction(self):
        self.add('Security')
        self.seed_timecard(reason='Paper log')
        review = dict(action='review-timecard', shift=1, version='0:0:0')
        self.assertIn(b'Timecard awaiting review', self.owner.get('/owner/team').data)
        self.assertIn(b'timecard_review=pending#team-reports', self.owner.get('/owner/team').data)

        def reviewed_rows(status):
            response = self.owner.get(f'/owner/team?format=csv&timecard_review={status}')
            return list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))

        self.assertEqual(reviewed_rows('pending')[0]['Timecard review'], 'Awaiting review')
        saved = self.post(self.owner, '/owner/team?timecard_review=pending', **review)
        self.assertEqual(saved.status_code, 303)
        self.assertEqual(saved.location, '/owner/team?timecard_review=pending#team-reports')
        self.assertEqual(reviewed_rows('pending'), [])
        self.assertTrue(reviewed_rows('reviewed')[0]['Timecard reviewed at'])
        self.assertIn(b'Timecard reviewed by owner', self.owner.get('/owner/team?shift=1').data)
        with self.server.app.app_context():
            started, ended = self.server.db().execute('SELECT started,ended FROM team_shifts WHERE id=1').fetchone()
        corrected = self.post(self.owner, '/owner/team?shift=1', action='correct-time', shift=1,
                              version=f'0:{started}:{ended}', started='2025-01-01T18:00',
                              ended='2025-01-02T00:00', reason='Confirmed closing time')
        self.assertEqual(corrected.status_code, 303)
        self.assertEqual(corrected.location, '/owner/team?shift=1#team-reports')
        self.assertIn(b'latest completed timecard', self.post(self.owner, '/owner/team', **review).data)
        self.assertIn(b'Timecard awaiting review', self.owner.get('/owner/team').data)
        self.assertEqual(reviewed_rows('reviewed'), [])
        self.assertEqual(reviewed_rows('pending')[0]['Timecard reviewed at'], '')
        self.assertEqual(self.post(self.owner, '/owner/team', **dict(review, version='1:0:0')).status_code, 303)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_timecard_reviews').fetchone()[0], 2)

    def test_missed_clock_out_is_flagged_until_owner_records_actual_time(self):
        self.add('Security')
        now = int(time.time())
        started = now + 1 - 12 * 3600
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('UPDATE team_shifts SET started=? WHERE id=1', (started,))
        with patch('team_clock.time.time', return_value=now):
            self.assertNotIn(b'Possible missed clock-out', self.owner.get('/owner/team').data)
        with patch('team_clock.time.time', return_value=now + 1):
            self.assertIn(b'Possible missed clock-out', self.owner.get('/owner/team').data)
        with self.server.app.app_context():
            self.assertIsNone(self.server.db().execute('SELECT ended FROM team_shifts WHERE id=1').fetchone()[0])
        pacific = ZoneInfo('America/Los_Angeles')
        corrected_end = datetime.fromtimestamp(started + 8 * 3600, pacific)
        ambiguous = corrected_end.replace(fold=0).utcoffset() != corrected_end.replace(fold=1).utcoffset()
        occurrence = ('second' if corrected_end.fold else 'first') if ambiguous else ''
        with patch('team_clock.time.time', return_value=now + 1):
            correction = self.post(self.owner, '/owner/team', action='correct-time', shift=1,
                                   version=f'0:{started}:',
                                   started=datetime.fromtimestamp(started, pacific).strftime('%Y-%m-%dT%H:%M:%S'),
                                   ended=corrected_end.strftime('%Y-%m-%dT%H:%M:%S'), ended_occurrence=occurrence,
                                   reason='Confirmed against paper log')
            self.assertEqual(correction.status_code, 303)
            self.assertNotIn(b'Possible missed clock-out', self.owner.get('/owner/team').data)
            report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'8h 0m recorded', report)
        self.assertIn(b'Confirmed against paper log', report)

    def test_expired_and_deactivated_employee_sessions_cannot_punch(self):
        self.add('Barback')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='0').status_code, 303)
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('UPDATE team_sessions SET expires=0')
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 403)
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='disable', member=1).status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 403)
        self.assertIn(b'Check your', self.login().data)
        owner_roster = self.owner.get('/owner/team').data
        self.assertIn(b'Account created', owner_roster)
        self.assertIn(b'Account deactivated', owner_roster)
        self.assertIn(b'Barback', self.owner.get('/owner/team?shift=1').data)
        self.assertEqual(self.owner.get('/owner/team/card/1.png').status_code, 404)

    def test_role_change_keeps_open_shift_rules_and_applies_to_next_shift(self):
        self.add('Bartender')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='edit-employee', member=1,
                                   name='Sample employee', role='Security', previous_name='Sample employee',
                                   previous_role='Bartender', profile_version=0).status_code, 303)
        opened = self.worker.get('/team-clock').data
        self.assertIn('Bartender · Clocked in'.encode(), opened)
        self.assertIn(b'Reported tips from POS', opened)
        self.assertEqual(self.post(self.worker, '/team-clock', json=True, action='out', shift=1).status_code, 422)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, card_tips='10', cash_tips='0').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        opened = self.worker.get('/team-clock').data
        self.assertIn('Security · Clocked in'.encode(), opened)
        self.assertNotIn(b'Reported tips from POS', opened)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=2).status_code, 303)
        export = self.owner.get('/owner/team?format=csv').get_data(as_text=True)
        self.assertCountEqual([(row['Role'], row['Reported bartender tips']) for row in csv.DictReader(io.StringIO(export))],
                              [('Bartender', '$10.00'), ('Security', '')])

    def test_bartender_tip_amount_boundaries(self):
        self.add('Bartender')
        self.login()
        for shift, amount, expected in ((1, '0', '$0.00'), (2, '9999999.99', '$9,999,999.99')):
            self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
            self.assertIn(b'Submit bartender tip report and clock out', self.worker.get('/team-clock').data)
            for invalid in ('-0.01', '10000000', '1.001'):
                response = self.post(self.worker, '/team-clock', json=True, action='out', shift=shift, card_tips=invalid, cash_tips='0')
                self.assertEqual(response.status_code, 422)
            self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=shift, card_tips=amount, cash_tips='0').status_code, 303)
            export = self.owner.get(f'/owner/team?format=csv&shift={shift}').get_data(as_text=True)
            self.assertEqual(next(csv.DictReader(io.StringIO(export)))['Reported bartender tips'], expected)

    def test_bartender_exception_requires_owner_approval_and_leaves_tip_followup(self):
        self.add('Bartender')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        punch = dict(action='out', shift=1)
        self.assertEqual(self.post(self.worker, '/team-clock', json=True, **punch, use_exception='yes').status_code, 422)
        self.assertEqual(self.post(self.owner, '/owner/team', action='allow-tip-exception', shift=1,
                                   reason='POS temporarily unavailable').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', json=True, **punch).status_code, 422)
        self.assertEqual(self.post(self.worker, '/team-clock', json=True, **punch, tips='0', use_exception='yes').status_code, 422)
        self.assertEqual(self.post(self.worker, '/team-clock', **punch, use_exception='yes').status_code, 303)
        confirmation = self.worker.get('/team-clock').data
        self.assertIn(b'Clock-out saved with an approved exception. Your earnings report still needs to be recorded.', confirmation)
        self.assertNotIn(b'Your bartender tip report was submitted', confirmation)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Missing tip report', report)
        self.assertIn(b'POS temporarily unavailable', report)
        self.assertIn(b'Clock-out exception used', report)
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=1,
                                   reason='POS restored', total='100').status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Bartender tip report: Submitted.', report)
        self.assertIn(b'Clock-out exception used', report)

    def test_simultaneous_clock_ins_create_one_open_shift(self):
        self.assertEqual(self.add('Security').status_code, 303)
        self.assertEqual(self.login().status_code, 303)
        other = self.server.app.test_client()
        other.get('/team-clock')
        self.assertEqual(self.post(other, '/team-clock', action='login',
                                   credential='TB-0001', pin='654321').status_code, 303)
        start = Barrier(2, timeout=5)

        def clock_in(client):
            start.wait()
            return self.post(client, '/team-clock', json=True, action='in',
                             submission=secrets.token_urlsafe(24))

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(clock_in, (self.worker, other)))
        self.assertEqual(sorted(result.status_code for result in results), [200, 422])
        self.assertTrue(next(result for result in results if result.status_code == 200).json['saved'])
        self.assertIn('shift changed', next(result for result in results if result.status_code == 422).json['error'])
        with self.server.app.app_context():
            db = self.server.db()
            self.assertEqual(db.execute('SELECT COUNT(*) FROM team_shifts WHERE ended IS NULL').fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM team_audit WHERE action='in'").fetchone()[0], 1)

    def test_two_kiosk_stations_record_simultaneous_punches_for_their_own_employees(self):
        self.add('Security')
        self.add('Barback')
        start = Barrier(2, timeout=5)
        clients = [(self.worker, 'TB-0001', 'Front Door'),
                   (self.server.app.test_client(), 'TB-0002', 'Front Bar')]
        for client, credential, station in clients:
            client.get('/team-clock')
            signed_in = self.post(client, '/team-clock', action='login', kiosk='1',
                                  credential=credential, pin=str(654320 + int(credential[3:])), station=station)
            self.assertEqual(signed_in.status_code, 303)

        def clock_in(item):
            client, _, _ = item
            start.wait()
            return self.post(client, '/team-clock', json=True, action='in',
                             submission=secrets.token_urlsafe(24))

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(clock_in, clients)
        self.assertEqual(first.json, {'saved': True, 'destination': '/team-clock?kiosk=1&station=Front+Door'})
        self.assertEqual(second.json, {'saved': True, 'destination': '/team-clock?kiosk=1&station=Front+Bar'})
        with self.server.app.app_context():
            rows = self.server.db().execute('SELECT member,role,station FROM team_shifts ORDER BY member')
            self.assertEqual([tuple(row) for row in rows], [(1, 'Security', 'Front Door'), (2, 'Barback', 'Front Bar')])

    def test_stale_form_cannot_clock_in_next_employee_on_same_device(self):
        self.add('Security')
        self.add('Barback')
        self.assertEqual(self.login().status_code, 303)
        with self.worker.session_transaction() as state:
            old_token = state['csrf']
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.login(credential='TB-0002').status_code, 303)
        stale = self.worker.post('/team-clock', data={'action': 'in', 'csrf': old_token})
        self.assertEqual(stale.status_code, 403)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        with self.server.app.app_context():
            shifts = self.server.db().execute('SELECT member FROM team_shifts').fetchall()
            self.assertEqual([row['member'] for row in shifts], [2])

    def test_tip_lock_and_correction_preserve_original(self):
        self.add('Bartender')
        self.login()
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertIn(b'Enter POS tips and cash tips separately', self.post(self.worker, '/team-clock', action='out', shift=1).data)
        self.assertIn(b'out of date', self.post(self.worker, '/team-clock', action='out', shift=1,
                                              card_tips='105', cash_tips='20.05', digital_tips='1').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, card_tips='105', cash_tips='20.05').status_code, 303)
        for version, action in enumerate(('review', 'approve', 'lock')):
            self.assertEqual(self.post(self.owner, '/owner/team', action=action, shift=1, version=version).status_code, 303)
        self.assertIn(b'Locked', self.owner.get('/owner/team?format=csv').data)
        note = dict(action='add-tip-note', shift=1, note='Compared with closing receipts')
        self.assertEqual(self.post(self.owner, '/owner/team', **note).status_code, 303)
        self.assertIn(b'Compared with closing receipts', self.owner.get('/owner/team?shift=1').data)
        self.assertNotIn(b'Compared with closing receipts', self.worker.get('/team-clock?record=1').data)
        self.assertIn(b'Locked', self.owner.get('/owner/team?format=csv').data)
        report = self.owner.get('/owner/team?format=csv&approval=approved&tip_report=present&shift_state=completed')
        self.assertIn(b'Approved by', report.data)
        self.assertIn(b'Owner', report.data)
        self.assertNotIn(b'Sample employee', self.owner.get('/owner/team?format=csv&approval=unapproved').data)
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-tip', shift=1,
                                   version=3, total='130', reason='Recount').status_code, 303)
        export = self.owner.get('/owner/team?format=csv&shift=1').get_data(as_text=True)
        row = next(csv.DictReader(io.StringIO(export)))
        self.assertEqual(row['Reported bartender tips'], '$130.00')
        self.assertIn('Recount', row['Correction history'])
        self.assertNotIn('Bartender share', row)
        personal = self.worker.get('/team-clock?record=1').data
        self.assertIn(b'Bartender tip report history', personal)
        self.assertIn('$125.05 → $130.00'.encode(), personal)
        self.assertIn(b'Recount', personal)
        self.assertNotIn(b'Compared with closing receipts', personal)
        self.assertEqual(self.post(self.owner, '/owner/team', action='review', shift=1, version=4).status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='approve', shift=1, version=5).status_code, 303)
        self.assertIn(b'Approved by Owner', self.worker.get('/team-clock?record=1').data)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT tips FROM team_shifts').fetchone()[0], 12505)

    def test_two_owner_sessions_cannot_overwrite_a_concurrent_tip_correction(self):
        self.add('Bartender')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, card_tips='80', cash_tips='20').status_code, 303)
        other = self.server.app.test_client()
        other.get('/staff')
        self.assertEqual(self.post(other, '/staff', action='login', password='92617304').status_code, 303)
        start = Barrier(2, timeout=5)

        def correct(item):
            client, total = item
            start.wait()
            response = self.post(client, '/owner/team?shift=1', action='correct-tip', shift=1, version=0,
                                 total=total, reason=f'POS recount {total}')
            return total, response

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(correct, [(self.owner, '110'), (other, '120')]))
        self.assertEqual(sorted(response.status_code for _, response in results), [200, 303])
        saved_total = next(total for total, response in results if response.status_code == 303)
        stale = next(response for _, response in results if response.status_code == 200)
        self.assertIn(b'This report changed', stale.data)
        with self.server.app.app_context():
            rows = self.server.db().execute('SELECT previous_total,total FROM team_tip_history WHERE shift=1')
            self.assertEqual([tuple(row) for row in rows], [(10000, int(saved_total) * 100)])

    def test_owner_can_return_tip_report_for_correction(self):
        self.add('Bartender')
        self.login()
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, card_tips='100', cash_tips='25.05').status_code, 303)
        change = self.post(self.owner, '/owner/team', action='request-tip-correction', shift=1,
                           version=0, reason='Check the card total')
        self.assertEqual(change.status_code, 303)
        record = '/team-clock?record=1'
        returned = self.worker.get(record).data
        self.assertIn(b'Check the card total', returned)
        self.assertIn(b'Resubmit tip report', returned)
        self.assertIn(b'Needs correction', self.owner.get('/owner/team?format=csv').data)
        invalid = self.post(self.worker, record, action='resubmit-tip', shift=1,
                            version=1, total='130.004', reason='Confirmed')
        self.assertIn(b'value="130.004"', invalid.data)
        self.assertIn(b'value="Confirmed"', invalid.data)
        saved = self.post(self.worker, record, action='resubmit-tip', shift=1,
                          version=1, total='130', reason='Confirmed')
        self.assertEqual(saved.status_code, 303)
        self.assertEqual(saved.location, '/team-clock?record=1#team-reports')
        self.assertIn(b'Employee TB-0001', self.worker.get(record).data)
        self.assertIn(b'Employee TB-0001', self.owner.get('/owner/team?shift=1').data)
        self.assertIn(b'Submitted', self.owner.get('/owner/team?format=csv').data)
        self.assertIn(b'$130.00', self.owner.get('/owner/team?format=csv').data)

    def test_public_website_and_menu_qr_do_not_expose_team_records(self):
        self.assertEqual(self.post(self.owner, '/owner/team', action='add', name='Private Team Fixture',
                                   role='Bartender', pin='654321').status_code, 303)
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, card_tips='1200', cash_tips='34.56').status_code, 303)
        visitor = self.server.app.test_client()
        for path in ('/', '/menu', '/menu-data', '/menu/qr.png'):
            with self.subTest(path=path):
                response = visitor.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(b'Private Team Fixture', response.data)
                self.assertNotIn(b'1234.56', response.data)
        for path in ('/team-clock?record=1', '/team-clock?format=csv',
                     '/team-manager', '/owner/team?format=csv', '/owner/team/card/1.png'):
            with self.subTest(path=path):
                response = visitor.get(path)
                self.assertIn(response.status_code, (302, 403))
                self.assertNotIn(b'Private Team Fixture', response.data)

    def test_owner_and_employee_sign_ins_authorize_separate_actions(self):
        self.add('Security')
        self.assertEqual(self.post(self.owner, '/team-clock', action='in').status_code, 403)
        self.assertEqual(self.owner.get('/team-clock?format=csv').status_code, 403)
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.worker.get('/owner/team').status_code, 302)
        self.assertEqual(self.worker.get('/owner/team/audit').status_code, 403)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_shifts').fetchone()[0], 1)

    def test_personal_and_manager_reports_show_the_generation_date(self):
        self.add('Manager')
        self.assertEqual(self.login().status_code, 303)
        for path in ('/team-clock', '/team-manager'):
            with self.subTest(path=path):
                report = self.worker.get(path)
                self.assertEqual(report.status_code, 200)
                self.assertIn(b'Report generated ', report.data)

    def test_owner_schedule_assign_edit_cancel_and_private_notifications(self):
        self.add('Bartender')
        self.add('Barback')
        day = datetime.now(ZoneInfo('America/Los_Angeles')).date() + timedelta(days=2)
        fields = dict(role='Bartender', started=f'{day}T17:00', ended=f'{day}T23:00')
        assign = self.post(self.owner, '/owner/team', action='schedule-add', member=1, **fields)
        self.assertEqual(assign.status_code, 303)
        self.assertEqual(assign.location, '/owner/team#team-schedule')
        self.assertEqual(self.login(credential='TB-0002').status_code, 303)
        self.assertNotIn(b'Shift assigned', self.worker.get('/team-clock').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='read-schedule-notice', notice=1).status_code, 404)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.login().status_code, 303)
        employee = self.worker.get('/team-clock').data
        self.assertIn(b'Shift assigned', employee)
        self.assertIn(b'05:00 PM', employee)
        self.assertIn(b'Mark as read', employee)
        self.assertEqual(self.post(self.worker, '/team-clock', action='read-schedule-notice', notice=1).status_code, 303)
        self.assertNotIn(b'Mark as read', self.worker.get('/team-clock').data)
        changed = dict(fields, started=f'{day}T18:00')
        edit = self.post(self.owner, '/owner/team', action='schedule-edit', scheduled_shift=1, version=1, **changed)
        self.assertEqual(edit.status_code, 303)
        self.assertIn(b'Shift changed', self.worker.get('/team-clock').data)
        stale = self.post(self.owner, '/owner/team', action='schedule-cancel', scheduled_shift=1, version=1)
        self.assertIn(b'This scheduled shift changed', stale.data)
        cancel = self.post(self.owner, '/owner/team', action='schedule-cancel', scheduled_shift=1, version=2)
        self.assertEqual(cancel.status_code, 303)
        employee = self.worker.get('/team-clock').data
        self.assertIn(b'Shift canceled', employee)
        self.assertIn(b'No upcoming shifts assigned', employee)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.login(kiosk='1').status_code, 303)
        self.assertNotIn(b'Shift canceled', self.worker.get('/team-clock').data)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_shifts').fetchone()[0], 0)

    def test_shift_coverage_requires_owner_decision_and_tracks_responses(self):
        for _ in range(3):
            self.add('Bartender')
        day = datetime.now(ZoneInfo('America/Los_Angeles')).date() + timedelta(days=2)
        self.assertEqual(self.post(self.owner, '/owner/team', action='schedule-add', member=1,
            role='Bartender', started=f'{day}T17:00', ended=f'{day}T23:00').status_code, 303)
        self.assertEqual(self.login().status_code, 303)
        coworker, unrelated = self.server.app.test_client(), self.server.app.test_client()
        for client, badge in ((coworker, 'TB-0002'), (unrelated, 'TB-0003')):
            client.get('/team-clock')
            self.assertEqual(self.post(client, '/team-clock', action='login',
                credential=badge, pin=str(654320 + int(badge[3:]))).status_code, 303)

        def offer():
            return self.post(self.worker, '/team-clock', action='coverage-offer',
                             scheduled_shift=1, version=1, replacement='TB-0002')

        self.assertIn(b'Request coverage', self.worker.get('/team-clock').data)
        self.assertEqual(offer().status_code, 303)
        self.assertIn(b'already a coverage request', offer().data)
        self.assertIn(b'Shift coverage offered to you', coworker.get('/team-clock').data)
        self.assertNotIn(b'Accept coverage', unrelated.get('/team-clock').data)
        self.assertEqual(self.post(unrelated, '/team-clock', action='coverage-accept', coverage=1).status_code, 404)
        self.assertEqual(self.post(coworker, '/team-clock', action='coverage-decline', coverage=1).status_code, 303)
        self.assertIn(b'Shift coverage declined', self.worker.get('/team-clock').data)
        self.assertIn(b'Declined</strong> \xc2\xb7 New', self.owner.get('/owner/team').data)

        self.assertEqual(offer().status_code, 303)
        self.assertEqual(self.post(coworker, '/team-clock', action='coverage-accept', coverage=2).status_code, 303)
        self.assertIn(b'No upcoming shifts assigned', coworker.get('/team-clock').data)
        self.assertIn(b'Accepted</strong> \xc2\xb7 New', self.owner.get('/owner/team').data)
        rejected = self.post(self.owner, '/owner/team', action='coverage-deny', coverage=2, status='Accepted')
        self.assertEqual(rejected.status_code, 303)
        self.assertIn(b'Shift coverage denied', coworker.get('/team-clock').data)
        self.assertEqual(offer().status_code, 303)
        forced = self.post(self.owner, '/owner/team', action='coverage-approve', coverage=3, status='Offered')
        self.assertEqual(forced.status_code, 303)
        self.assertIn(b'No upcoming shifts assigned', self.worker.get('/team-clock').data)
        self.assertIn(b'Shift coverage approved', coworker.get('/team-clock').data)
        self.assertNotIn(b'No upcoming shifts assigned', coworker.get('/team-clock').data)
        with self.server.app.app_context():
            conn = self.server.db()
            self.assertEqual(conn.execute('SELECT member FROM team_scheduled_shifts').fetchone()[0], 2)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM team_shifts').fetchone()[0], 0)

    def test_accepted_coverage_cannot_double_book_and_can_be_retried(self):
        self.add('Bartender')
        self.add('Bartender')
        day = datetime.now(ZoneInfo('America/Los_Angeles')).date() + timedelta(days=2)
        for member, start, end in ((1, '17:00', '23:00'), (2, '20:00', '23:30')):
            self.assertEqual(self.post(self.owner, '/owner/team', action='schedule-add', member=member,
                role='Bartender', started=f'{day}T{start}', ended=f'{day}T{end}').status_code, 303)
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='coverage-offer',
            scheduled_shift=1, version=1, replacement='TB-0002').status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.login(credential='TB-0002').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='coverage-accept', coverage=1).status_code, 303)
        self.assertIn(b'teammate responded', self.post(self.owner, '/owner/team',
            action='coverage-approve', coverage=1, status='Offered').data)
        approval = dict(action='coverage-approve', coverage=1, status='Accepted')
        self.assertIn(b'already has a shift', self.post(self.owner, '/owner/team', **approval).data)
        with self.server.app.app_context():
            conn = self.server.db()
            self.assertEqual(conn.execute('SELECT member FROM team_scheduled_shifts WHERE id=1').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT status FROM team_shift_coverage').fetchone()[0], 'Accepted')
        self.assertEqual(self.post(self.owner, '/owner/team', action='schedule-cancel',
            scheduled_shift=2, version=1).status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', **approval).status_code, 303)
        self.assertIn(b'Shift coverage approved', self.worker.get('/team-clock').data)

    def test_employee_single_shift_report_is_private(self):
        self.add('Security')
        self.login()
        for shift in (1, 2):
            self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
            self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=shift).status_code, 303)
        report = self.worker.get('/team-clock?record=1')
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.data.count(b'class="team-record"'), 1)
        self.assertIn(b'Print or save PDF', report.data)
        self.assertIn(b'Download my CSV', report.data)
        export = self.worker.get('/team-clock?record=1&format=csv')
        self.assertIn('attachment', export.headers['Content-Disposition'])
        self.assertIn('no-store', export.headers['Cache-Control'])
        rows = list(csv.DictReader(io.StringIO(export.get_data(as_text=True))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['Employee ID'], 'TB-0001')
        self.assertNotIn('Reported tips', rows[0])
        self.assertNotIn('Reported bartender tips', rows[0])
        self.assertNotIn('Reported barback earnings', rows[0])
        self.assertNotIn(b'Confirm clock in', report.data)
        self.assertEqual(self.server.app.test_client().get('/team-clock?record=1').status_code, 403)
        self.add('Barback')
        self.post(self.worker, '/team-clock', action='signout')
        self.login(credential='TB-0002')
        self.assertEqual(self.worker.get('/team-clock?record=1').status_code, 404)
        self.assertEqual(self.worker.get('/team-clock?record=1&format=csv').status_code, 404)
        self.post(self.worker, '/team-clock', action='signout')
        self.login(kiosk='1')
        self.assertEqual(self.worker.get('/team-clock?format=csv').status_code, 403)

    def test_bartenders_cannot_view_each_others_tip_amounts_or_corrections(self):
        for employee, total in ((1, '126.70'), (2, '519.35')):
            self.add('Bartender')
            self.assertEqual(self.login(credential=f'TB-{employee:04d}').status_code, 303)
            self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
            self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=employee, card_tips=total, cash_tips='0').status_code, 303)
            self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-tip', shift=2, version=0,
                                   total='520', reason='Second bartender recount').status_code, 303)
        self.assertEqual(self.login(credential='TB-0001').status_code, 303)
        own = self.worker.get('/team-clock?record=1').data
        self.assertIn(b'Reported bartender tips $126.70', own)
        self.assertEqual(self.worker.get('/team-clock?record=2').status_code, 404)
        self.assertEqual(self.worker.get('/team-clock?record=2&format=csv').status_code, 404)
        history = self.worker.get('/team-clock').data
        self.assertNotIn(b'Second bartender recount', history)
        self.assertNotIn(b'$520.00', history)
        export = self.worker.get('/team-clock?format=csv').get_data(as_text=True)
        self.assertEqual([row['Reported bartender tips'] for row in csv.DictReader(io.StringIO(export))], ['$126.70'])

    def test_manager_cannot_review_or_approve_reports(self):
        self.add('Bartender')
        self.add('Manager')
        self.login()
        self.assertEqual(self.worker.get('/team-manager').status_code, 403)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, card_tips='100', cash_tips='0').status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        self.login(credential='TB-0002')
        dashboard = self.worker.get('/team-manager').data
        self.assertIn(b'Manager Console', dashboard)
        self.assertIn(b'Clocked out', dashboard)
        self.assertIn(b'/team-manager?employee=1#team-reports', dashboard)
        self.assertNotIn(b'Employees and ID cards', dashboard)
        self.assertEqual(self.worker.get('/owner/team').status_code, 302)
        self.assertEqual(self.post(self.worker, '/team-manager', action='review', shift=1, version=0).status_code, 403)
        self.assertNotIn(b'Mark reviewed', self.worker.get('/team-manager?shift=1').data)
        self.assertEqual(self.post(self.owner, '/owner/team', action='review', shift=1, version=0).status_code, 303)
        reviewed = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Bartender tip report: Reviewed.', reviewed)
        self.assertIn(b'Reviewed by Owner', reviewed)
        approve = dict(action='approve', shift=1, version=1)
        self.assertEqual(self.post(self.worker, '/team-manager', **approve).status_code, 403)
        self.assertEqual(self.post(self.owner, '/owner/team', action='manager-policy', approve='yes').status_code, 404)
        self.assertEqual(self.post(self.owner, '/owner/team', **approve).status_code, 303)
        self.assertIn(b'Approved by Owner', self.owner.get('/owner/team?shift=1').data)
        self.assertEqual(self.post(self.worker, '/team-manager', action='lock', shift=1, version=2).status_code, 403)
        export = self.owner.get('/owner/team?format=csv&shift=1').get_data(as_text=True)
        self.assertEqual(next(csv.DictReader(io.StringIO(export)))['Approved by'], 'Owner')

    def test_manager_working_now_links_to_active_shift_with_break_status(self):
        self.add('Security')
        self.add('Manager')
        self.login()
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='break', shift=1).status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        self.login(credential='TB-0002')
        dashboard = self.worker.get('/team-manager').data
        self.assertIn(b'Working now', dashboard)
        self.assertIn(b'/team-manager?shift=1">Sample employee</a>', dashboard)
        self.assertIn(b'On break', dashboard)
        report = self.worker.get('/team-manager?shift=1')
        self.assertEqual(report.status_code, 200)
        self.assertNotIn(b'Working now', report.data)
        self.assertEqual(self.worker.get('/team-manager?shift=999').status_code, 404)

    def test_manager_time_correction_remains_owner_only(self):
        self.add('Security')
        self.add('Manager')
        self.seed_timecard(reason='Paper record')
        self.assertEqual(self.login(credential='TB-0002').status_code, 303)
        with self.server.app.app_context():
            row = self.server.db().execute('SELECT started,ended FROM team_shifts WHERE id=1').fetchone()
        correction = dict(action='correct-time', shift=1, version=f'0:{row["started"]}:{row["ended"]}',
                          started='2025-01-01T18:00', ended='2025-01-02T00:00', reason='Confirmed closing time')
        self.assertEqual(self.post(self.worker, '/team-manager', **correction).status_code, 403)
        self.assertEqual(self.post(self.owner, '/owner/team', action='manager-policy', correct_time='yes').status_code, 404)
        self.assertEqual(self.post(self.owner, '/owner/team', **correction).status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Owner correction', report)
        self.assertIn(b'6h 0m', report)
        break_fix = dict(action='correct-break', shift=1, started='2025-01-01T20:00',
                         ended='2025-01-01T20:30', reason='Break from paper record')
        self.assertEqual(self.post(self.worker, '/team-manager', **break_fix).status_code, 403)
        self.assertEqual(self.post(self.owner, '/owner/team', **break_fix).status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Owner break correction', report)
        self.assertIn(b'5h 30m', report)
        dashboard = self.owner.get('/owner/team').data
        self.assertIn(b'Recent corrections', dashboard)
        self.assertIn(b'Clock correction by Owner', dashboard)
        self.assertIn(b'Break correction by Owner', dashboard)
        self.assertEqual(self.post(self.worker, '/team-manager', **correction).status_code, 403)
        self.assertEqual(self.post(self.worker, '/team-manager', **break_fix).status_code, 403)

    def test_shift_reassignment_preserves_owner_history_and_moves_employee_access(self):
        self.add('Security')
        self.add('Security')
        for member, start, end in ((1, '18:00', '21:00'), (2, '20:00', '22:00'), (1, '16:00', '17:00')):
            self.seed_timecard(member=member, started=f'2025-01-01T{start}', ended=f'2025-01-01T{end}',
                               reason='Paper log')
        correction = dict(action='reassign-time', previous_member=1, recipient=2, reason='Wrong employee selected')
        self.assertIn(b'overlaps', self.post(self.owner, '/owner/team', shift=1, **correction).data)
        self.assertEqual(self.post(self.owner, '/owner/team', shift=3, **correction).status_code, 303)
        self.assertIn(b'Assignment corrected', self.owner.get('/owner/team?shift=3').data)
        self.login()
        self.assertEqual(self.worker.get('/team-clock?record=3').status_code, 404)
        self.post(self.worker, '/team-clock', action='signout')
        self.login(credential='TB-0002')
        self.assertEqual(self.worker.get('/team-clock?record=3').status_code, 200)

    @unittest.skip('badge management was removed from the owner workflow')
    def test_lost_nfc_badge_leaves_qr_backup_usable(self):
        self.add('Security')
        self.assertEqual(self.post(self.owner, '/owner/team', action='card', member=1, card='AB1234').status_code, 303)
        with self.server.app.app_context():
            nfc_badge = self.server.db().execute("SELECT id FROM team_badges WHERE kind='NFC'").fetchone()[0]
        self.assertEqual(self.login(credential='AB1234').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1).status_code, 303)
        self.assertIn(b'NFC badge', self.owner.get('/owner/team?shift=1&format=csv').data)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.post(self.owner, '/owner/team', action='lost', member=1, badge=nfc_badge).status_code, 303)
        self.assertIn(b'Check your', self.login(credential='AB1234').data)
        with self.server.app.app_context():
            credential = self.server.db().execute("SELECT qr_token FROM team_badges WHERE kind='QR'").fetchone()[0]
        self.assertEqual(self.login(credential=credential).status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertIn(b'QR badge', self.owner.get('/owner/team?shift=2&format=csv').data)
        self.assertEqual(self.owner.get('/owner/team/card/1.png').mimetype, 'image/png')

    @unittest.skip('badge management was removed from the owner workflow')
    def test_replacing_nfc_badge_ends_its_session_and_preserves_manual_login(self):
        self.add('Security')
        self.assertEqual(self.post(self.owner, '/owner/team', action='card', member=1, card='OLD-NFC-CODE').status_code, 303)
        self.assertEqual(self.login(credential='OLD-NFC-CODE').status_code, 303)
        manual = self.server.app.test_client()
        manual.get('/team-clock')
        self.assertEqual(self.post(manual, '/team-clock', action='login', credential='TB-0001', pin='654321').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='card', member=1, card='NEW-NFC-CODE').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 403)
        self.assertIn(b'Check your', self.login(credential='OLD-NFC-CODE').data)
        self.assertEqual(self.login(credential='NEW-NFC-CODE').status_code, 303)
        self.assertEqual(manual.get('/team-clock?format=csv').mimetype, 'text/csv')
        history = self.owner.get('/owner/team').data
        self.assertIn('NFC badge · Replaced'.encode(), history)
        with self.server.app.app_context():
            new_badge = self.server.db().execute(
                "SELECT id FROM team_badges WHERE kind='NFC' AND status='Active'").fetchone()[0]
        self.assertIn(f'href="#badge-{new_badge}">View replacement badge'.encode(), history)
        self.assertNotIn(b'NEW-NFC-CODE', history)

    @unittest.skip('badge management was removed from the owner workflow')
    def test_disabled_badge_can_be_reenabled_but_lost_badge_cannot(self):
        self.add('Security')
        def owner_action(action, **fields):
            return self.post(self.owner, '/owner/team', action=action, member=1, **fields)
        self.assertEqual(owner_action('card', card='AA1234', badge_note='Front bar spare').status_code, 303)
        with self.server.app.app_context():
            nfc_badge = self.server.db().execute("SELECT id FROM team_badges WHERE kind='NFC'").fetchone()[0]
        self.assertEqual(owner_action('revoke', badge=nfc_badge, badge_note='Moved to storage').status_code, 303)
        self.assertIn(b'Check your', self.login(credential='AA1234').data)
        self.assertEqual(owner_action('enable-badge', badge=nfc_badge).status_code, 303)
        self.assertEqual(self.login(credential='AA1234').status_code, 303)
        self.assertEqual(owner_action('lost', badge=nfc_badge).status_code, 303)
        self.assertEqual(owner_action('enable-badge', badge=nfc_badge).status_code, 409)
        history = self.owner.get('/owner/team').data
        self.assertIn(b'Front bar spare', history)
        self.assertIn(b'Moved to storage', history)
        self.assertNotIn(b'Front bar spare', self.worker.get('/team-clock').data)

    def test_private_clock_requires_https_configuration_for_remote_connections(self):
        remote = {'REMOTE_ADDR': '192.0.2.42'}
        with patch.dict(self.server.app.config, SESSION_COOKIE_SECURE=False):
            self.assertEqual(self.worker.get('/team-clock', environ_overrides=remote).status_code, 403)
            self.assertEqual(self.worker.get('/team-clock', base_url='https://team.example.test',
                                             environ_overrides=remote).status_code, 403)
            self.assertEqual(self.worker.get('/team-clock', base_url='http://team.example.test').status_code, 403)
            self.assertEqual(self.worker.get('/', environ_overrides=remote).status_code, 200)
            self.assertEqual(self.worker.get('/team-clock').status_code, 200)

    def test_https_config_redirects_private_get_and_rejects_plain_http_post(self):
        with patch.object(self.server, 'PUBLIC_URL', 'https://team.example.test'), patch.dict(
                self.server.app.config, SESSION_COOKIE_SECURE=True):
            insecure = self.worker.get('/team-clock?kiosk=1')
            self.assertEqual(insecure.status_code, 308)
            self.assertEqual(insecure.location, 'https://team.example.test/team-clock?kiosk=1')
            self.assertEqual(self.worker.post('/team-clock', data={'action': 'login'}).status_code, 403)
            https = self.worker.get('/team-clock', base_url='https://team.example.test')
            self.assertEqual(https.status_code, 200)

    def test_new_employee_pin_does_not_create_a_badge(self):
        self.add('Barback')
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_badges').fetchone()[0], 0)
        self.assertEqual(self.owner.get('/owner/team/card/1').status_code, 404)
        self.assertEqual(self.owner.get('/owner/team/card/1.png').status_code, 404)

    def test_barback_clocks_out_and_can_request_a_correction_from_their_timecard(self):
        self.add('Barback')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        punch = self.worker.get('/team-clock').data
        self.assertIn(b'Clock out', punch)
        self.assertNotIn(b'Reported tips from POS', punch)
        self.assertIn(b'Reported barback earnings', punch)
        self.assertIn(b'data-tip-draft=', punch)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='0').status_code, 303)
        path = '/team-clock?record=1'
        card = self.worker.get(path).data
        self.assertIn(b'Request a correction', card)
        self.assertNotIn(b'Barback pool', card)
        self.assertEqual(self.post(self.worker, path, action='request-correction', shift=1,
                                   reason='Please verify my closing time').status_code, 303)
        self.assertIn(b'Awaiting owner review', self.worker.get(path).data)
        owner_report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Please verify my closing time', owner_report)
        self.assertEqual(self.post(self.owner, '/owner/team?shift=1', action='resolve-correction',
                                   correction_id=1, resolution='Checked against the closing sheet').status_code, 303)
        self.assertIn(b'Checked against the closing sheet', self.worker.get(path).data)

    @unittest.skip('automatic allocation was removed from the owner workflow')
    def test_owner_export_uses_current_locked_barback_allocation(self):
        self.add('Bartender')
        self.add('Barback')
        with self.server.app.app_context(), self.server.db() as db:
            db.execute("""INSERT INTO team_shifts(member,role,started,ended,tips,barback)
                       VALUES (1,'Bartender',10000,14000,10000,2000)""")
            db.execute("INSERT INTO team_shifts(member,role,started,ended) VALUES (2,'Barback',10000,14000)")
            db.execute("""INSERT INTO team_tip_history(shift,at,status,previous_total,total,reason)
                       VALUES (1,15000,'Locked',10000,10000,'')""")
        self.assertEqual(self.post(self.owner, '/owner/team', action='split-barback', shift=1,
                                   version=1, method='equal').status_code, 303)

        def exported_allocation():
            body = self.owner.get('/owner/team?format=csv&role=Barback').get_data(as_text=True)
            rows = list(csv.DictReader(io.StringIO(body)))
            self.assertEqual(len(rows), 1)
            return rows[0]['Recorded barback allocation']

        self.assertEqual(exported_allocation(), '$20.00')
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'$20.00 recorded', report)
        self.assertIn(b'$0.00 remaining', report)
        self.assertIn(b'name="allocation_version" value="1"', report)
        self.assertEqual(self.post(self.owner, '/owner/team', action='allocate-barback', shift=1,
                                   version=1, allocation_version=1, recipient=2, total='15').status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Reported tips $100.00', report)
        self.assertIn(b'$15.00 recorded', report)
        self.assertIn(b'$5.00 remaining', report)
        self.assertEqual(exported_allocation(), '$15.00')
        self.assertEqual(self.login(credential='TB-0002').status_code, 303)
        personal_path = '/team-clock?record=2&format=csv'
        self.assertNotIn(b'Recorded barback allocation', self.worker.get(personal_path).data)
        self.assertEqual(self.post(self.owner, '/owner/team', action='barback-visibility', visible='yes').status_code, 303)
        personal = self.worker.get(personal_path).get_data(as_text=True)
        self.assertEqual(next(csv.DictReader(io.StringIO(personal)))['Recorded barback allocation'], '$15.00')
        self.assertNotIn('Reported tips', personal)
        stale = self.post(self.owner, '/owner/team', action='allocate-barback', shift=1,
                          version=1, allocation_version=1, recipient=2, total='10')
        self.assertIn(b'barback allocations changed', stale.data)
        self.assertEqual(exported_allocation(), '$15.00')
        too_high = self.post(self.owner, '/owner/team', action='allocate-barback', shift=1,
                             version=1, allocation_version=2, recipient=2, total='20.01')
        self.assertIn(b'exceed this report', too_high.data)
        self.assertEqual(exported_allocation(), '$15.00')
        start = datetime.fromtimestamp(15000, ZoneInfo('America/Los_Angeles'))
        end = start + timedelta(hours=1)
        correction = dict(action='correct-time', shift=2, version='0:10000:14000',
                          started=start.strftime('%Y-%m-%dT%H:%M:%S'),
                          ended=end.strftime('%Y-%m-%dT%H:%M:%S'), reason='Corrected paper log')
        blocked = self.post(self.owner, '/owner/team', **correction)
        self.assertIn(b'remove the overlap', blocked.data)
        self.assertEqual(exported_allocation(), '$15.00')
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-tip', shift=1,
                                   version=1, total='90', reason='Recount').status_code, 303)
        self.assertEqual(exported_allocation(), '')
        self.assertEqual(self.post(self.owner, '/owner/team', **correction).status_code, 303)

    def test_report_shortcuts_use_pacific_dates_and_keep_role_filter(self):
        from urllib.parse import parse_qs, urlsplit

        pacific = ZoneInfo('America/Los_Angeles')
        today = datetime.now(pacific).date()
        monday = today - timedelta(days=today.weekday())
        response = self.owner.get('/owner/team?role=Security')
        self.assertEqual(response.status_code, 200)
        report = response.get_data(as_text=True)
        link = re.search(r'href="([^"]+)">Last week</a>', report)[1].replace('&amp;', '&')
        self.assertEqual(parse_qs(urlsplit(link).query),
                         {'role': ['Security'], 'from': [(monday - timedelta(days=7)).isoformat()],
                          'through': [(monday - timedelta(days=1)).isoformat()]})

    @unittest.skip('automatic allocation was removed from the owner workflow')
    def test_hourly_barback_split_counts_only_overlapping_work_and_balances_cents(self):
        self.add('Bartender')
        self.add('Barback')
        self.add('Barback')
        with self.server.app.app_context(), self.server.db() as db:
            db.executemany('INSERT INTO team_shifts(member,role,started,ended,tips,barback) VALUES (?,?,?,?,?,?)', [
                (1, 'Bartender', 10000, 13600, 505, 101),
                (2, 'Barback', 8200, 13600, None, None),
                (3, 'Barback', 10000, 16000, None, None),
            ])
            db.execute('INSERT INTO team_breaks(shift,started,ended) VALUES (3,11800,14200)')
            db.execute("""INSERT INTO team_tip_history(shift,at,status,previous_total,total,reason)
                VALUES (1,17000,'Locked',505,505,'')""")
        response = self.post(self.owner, '/owner/team', action='split-barback', shift=1, version=1, method='hours')
        self.assertEqual(response.status_code, 303)
        with self.server.app.app_context():
            rows = self.server.db().execute('SELECT recipient,cents FROM team_barback_allocations ORDER BY recipient')
            self.assertEqual([tuple(row) for row in rows], [(2, 67), (3, 34)])
        self.assertIn(b'$1.01 recorded', self.owner.get('/owner/team?shift=1').data)

    def test_full_team_shift_print_and_csv_use_overlapping_timecards(self):
        self.add('Bartender')
        self.add('Bartender')
        with self.server.app.app_context(), self.server.db() as db:
            db.executemany('INSERT INTO team_shifts(member,role,started,ended,tips,barback) VALUES (?,?,?,?,?,?)', [
                (1, 'Bartender', 10000, 14000, 10000, 2000),
                (2, 'Bartender', 11000, 15000, 15000, 3000),
                (1, 'Bartender', 14000, 16000, 20000, 4000),
            ])
        card = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'team_shift=1#team-reports', card)
        report = self.owner.get('/owner/team?team_shift=1').data
        self.assertEqual(report.count(b'class="team-record"'), 2)
        self.assertIn(b'Print or save PDF', report)
        self.assertIn(b'$250.00 reported', report)
        self.assertNotIn(b'bartender share', report)
        self.assertNotIn(b'barback pool', report)
        export = self.owner.get('/owner/team?team_shift=1&format=csv').get_data(as_text=True)
        self.assertCountEqual([row['Employee ID'] for row in csv.DictReader(io.StringIO(export))],
                              ['TB-0001', 'TB-0002'])
        self.assertEqual(self.owner.get('/owner/team?team_shift=999').status_code, 404)

    def test_filtered_report_totals_exclude_open_shifts_and_other_roles(self):
        self.add('Security')
        self.add('Barback')
        start = int(datetime(2026, 11, 20, 16, tzinfo=ZoneInfo('America/Los_Angeles')).timestamp())
        with self.server.app.app_context(), self.server.db() as db:
            db.executemany('INSERT INTO team_shifts(member,role,started,ended) VALUES (?,?,?,?)', [
                (1, 'Security', start, start + 7200),
                (1, 'Security', start + 86400, start + 86400 + 3600),
                (1, 'Security', start + 172800, None),
                (2, 'Barback', start, start + 3600),
            ])
            db.execute('INSERT INTO team_breaks(shift,started,ended) VALUES (?,?,?)',
                       (1, start + 1800, start + 2700))
        report = self.owner.get('/owner/team?role=Security&from=2026-11-20&through=2026-11-22').data
        self.assertIn(b'Reporting period Nov 20, 2026 through Nov 22, 2026', report)
        self.assertIn('2 shifts · 2h 45m worked · 0h 15m breaks'.encode(), report)
        today = datetime.now(ZoneInfo('America/Los_Angeles')).strftime('%B %d, %Y')
        self.assertIn(f'Reported earnings for {today}'.encode(), report)
        self.assertIn(b'aria-label="Owner Console sections"', report)
        self.assertIn(b'shift_state=completed#team-reports', report)

    def test_obsolete_owner_settings_are_unavailable(self):
        for fields in (dict(action='tip-policy', barback_percent=25),
                       dict(action='barback-visibility', visible='yes'),
                       dict(action='manager-policy', approve='yes')):
            self.assertEqual(self.post(self.owner, '/owner/team', **fields).status_code, 404)
        path = '/owner/team/audit?scope=settings'
        response = self.owner.get(path)
        self.assertNotIn(b'from 20% to 25%', response.data)
        self.assertNotIn(b'enabled barback access', response.data)
        self.assertEqual(self.worker.get(path).status_code, 403)

    @unittest.skip('automatic allocation was removed from the owner workflow')
    def test_new_split_leaves_open_and_historical_shifts_at_original_rate(self):
        self.add('Bartender')
        self.login()
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='tip-policy', barback_percent=25).status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='100').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertNotIn(b'75% bartender and 25% barback', self.worker.get('/team-clock').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=2, tips='100').status_code, 303)
        for shift, expected in ((1, '$20.00'), (2, '$25.00')):
            export = self.owner.get(f'/owner/team?format=csv&shift={shift}').get_data(as_text=True)
            self.assertEqual(next(csv.DictReader(io.StringIO(export)))['Barback share'], expected)

    @unittest.skip('automatic allocation was removed from the owner workflow')
    def test_missed_shift_uses_rate_effective_at_pacific_start(self):
        self.add('Bartender')
        pacific = ZoneInfo('America/Los_Angeles')
        effective = int(datetime(2025, 1, 2, 18, tzinfo=pacific).timestamp())
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('INSERT INTO team_tip_policy_history(effective_at,barback_percent) VALUES (?,25)', (effective,))
            db.execute('INSERT INTO team_tip_policy VALUES (1,30)')
        for shift, day, expected in ((1, '01', '$20.00'), (2, '02', '$25.00')):
            self.seed_timecard(started=f'2025-01-{day}T18:00', ended=f'2025-01-{day}T20:00',
                               reason='Paper log')
            self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=shift,
                                       total='100', reason='POS confirmed').status_code, 303)
            export = self.owner.get(f'/owner/team?format=csv&shift={shift}').get_data(as_text=True)
            row = next(csv.DictReader(io.StringIO(export)))
            self.assertEqual(row['Barback share'], expected)
            self.assertEqual(row['Late tip entry reason'], 'POS confirmed')
            self.assertTrue(row['Late tip entry time'])
            report = self.owner.get(f'/owner/team?shift={shift}').data
            self.assertIn(b'Tips entered by owner on', report)
            self.assertIn(b'POS confirmed', report)

    def test_overnight_shift_keeps_pacific_start_date_across_fall_back(self):
        self.add('Security')
        pacific = ZoneInfo('America/Los_Angeles')
        clock_in = datetime(2025, 11, 1, 23, 30, tzinfo=pacific)
        clock_out = datetime(2025, 11, 2, 2, 30, tzinfo=pacific)
        for action, instant, shift in [('in', clock_in, ''), ('out', clock_out, 1)]:
            with patch('team_clock.time') as clock:
                clock.time.return_value = instant.timestamp()
                self.assertEqual(self.login().status_code, 303)
                self.assertEqual(self.post(self.worker, '/team-clock', action=action, shift=shift).status_code, 303)
        report = self.owner.get('/owner/team?from=2025-11-01&through=2025-11-01&format=csv')
        rows = list(csv.DictReader(io.StringIO(report.get_data(as_text=True))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['Pacific work date'], 'Nov 01, 2025')
        self.assertIn('11:30 PM PDT', rows[0]['Clock in'])
        self.assertIn('02:30 AM PST', rows[0]['Clock out'])
        self.assertEqual(rows[0]['Hours'], '4.0')
        next_day = self.owner.get('/owner/team?from=2025-11-02&through=2025-11-02&format=csv')
        self.assertEqual(list(csv.DictReader(io.StringIO(next_day.get_data(as_text=True)))), [])

    def test_emergency_paper_sheet_directs_missing_timecard_to_support(self):
        self.add('Bartender')
        sheet = self.owner.get('/owner/team/emergency-sheet')
        self.assertEqual(sheet.status_code, 200)
        self.assertIn(b'Reported POS tips (bartenders only)', sheet.data)
        self.assertIn(b'Reported cash tips (bartenders only)', sheet.data)
        self.assertIn(b'Reported barback earnings', sheet.data)
        self.assertNotIn(b'Record a missed shift', sheet.data)
        self.assertIn(b'contact your Trunks IT support person', sheet.data)
        self.assertNotEqual(self.worker.get('/owner/team/emergency-sheet').status_code, 200)
        self.seed_timecard(started='2025-01-10T22:00', ended='2025-01-11T02:00',
                           reason='Emergency paper time sheet')
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-break', shift=1,
                                   started='2025-01-10T23:45', ended='2025-01-11T00:15',
                                   reason='Break recorded on paper').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=1,
                                   total='650', reason='POS total on paper').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='review-timecard', shift=1,
                                   version='0:1:0').status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        for entry in (b'3h 30m recorded', b'Reported bartender tips $650.00', b'Emergency paper time sheet',
                      b'Break recorded on paper', b'POS total on paper', b'Timecard reviewed by owner'):
            self.assertIn(entry, report)

    def test_upgrade_recovers_legacy_late_tip_audit_and_snapshots_shift_name(self):
        self.add('Bartender')
        self.seed_timecard(started='2025-01-10T18:00', ended='2025-01-10T23:00', reason='Paper times')
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=1,
                                   total='100', reason='Older POS audit note').status_code, 303)
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('DROP TABLE team_late_tip_entries')
            db.execute('ALTER TABLE team_shifts DROP COLUMN employee_name')
        spec = spec_from_file_location('_team_clock_upgraded_server', self.server.__file__)
        upgraded = module_from_spec(spec)
        spec.loader.exec_module(upgraded)
        with upgraded.app.app_context():
            db = upgraded.db()
            entry = db.execute('SELECT shift,reason FROM team_late_tip_entries').fetchone()
            self.assertEqual(tuple(entry), (1, 'Older POS audit note'))
            shift = db.execute('SELECT employee_name,tips FROM team_shifts WHERE id=1').fetchone()
            self.assertEqual(tuple(shift), ('Sample employee', 10000))

    def test_backup_restore_keeps_timecard_review_and_late_tip_reason(self):
        from team_clock import badge_digest

        self.add('Bartender')
        badge = secrets.token_urlsafe(32)
        disabled = secrets.token_urlsafe(32)
        with self.server.app.app_context(), self.server.db() as db:
            for code, status in ((badge, 'Active'), (disabled, 'Disabled')):
                db.execute("""INSERT INTO team_badges(member,kind,digest,qr_token,issued,status)
                              VALUES (1, 'QR', ?, ?, ?, ?)""",
                           (badge_digest(code), code, int(time.time()), status))
        self.assertEqual(self.login().status_code, 303)
        self.seed_timecard(started='2025-01-10T18:00', ended='2025-01-10T23:00', reason='Paper times')
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=1,
                                   total='100', reason='Verified after POS recovery').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='review-timecard', shift=1,
                                   version='0:0:0').status_code, 303)
        snapshot = self.server.app.test_cli_runner().invoke(args=['backup'])
        self.assertEqual(snapshot.exit_code, 0, snapshot.output)
        snapshot_bytes = Path(snapshot.output.strip()).read_bytes()
        self.assertNotIn(badge.encode(), snapshot_bytes)
        self.assertNotIn(disabled.encode(), snapshot_bytes)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute(
                "SELECT qr_token FROM team_badges WHERE status='Active'"
            ).fetchone()[0], badge)
        with tempfile.TemporaryDirectory() as restored:
            shutil.copyfile(snapshot.output.strip(), Path(restored) / 'bar.sqlite')
            with patch.dict(os.environ, {'TRUNKS_STATE': restored}):
                spec = spec_from_file_location('_team_clock_restored_server', self.server.__file__)
                server = module_from_spec(spec)
                spec.loader.exec_module(server)
            with server.app.app_context():
                self.assertEqual(server.db().execute('SELECT COUNT(*) FROM team_sessions').fetchone()[0], 0)
                badges = server.db().execute(
                    'SELECT digest, qr_token, status FROM team_badges ORDER BY id'
                ).fetchall()
                self.assertEqual([tuple(row) for row in badges], [
                    (badge_digest(badge), None, 'Active'), (badge_digest(disabled), None, 'Disabled'),
                ])
            owner = server.app.test_client()
            owner.get('/staff')
            self.assertEqual(self.post(owner, '/staff', action='login', password='92617304').status_code, 303)
            report = owner.get('/owner/team?shift=1').data
            self.assertIn(b'Timecard reviewed by owner', report)
            self.assertIn(b'Verified after POS recovery', report)
            self.assertIn(b'Reported bartender tips $100.00', report)

    def test_cli_qr_badge_file_is_private_and_failed_publish_preserves_active_badge(self):
        import stat
        from nfc_bridge import issue_qr

        self.add('Security')
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / 'badge.png'
            target.write_bytes(b'old file')
            target.chmod(0o644)
            database_path = self.server.STATE / 'bar.sqlite'
            issue_qr(database_path, 1, target)
            original = target.read_bytes()
            self.assertTrue(original.startswith(b'\x89PNG'))
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            with self.server.app.app_context():
                original_id = self.server.db().execute(
                    "SELECT id FROM team_badges WHERE status='Active'"
                ).fetchone()[0]
            with patch('nfc_bridge.Path.replace', side_effect=OSError('Synthetic publish failure')):
                with self.assertRaises(OSError):
                    issue_qr(database_path, 1, target)
            self.assertEqual(target.read_bytes(), original)
            self.assertEqual(list(Path(temporary).iterdir()), [target])
            with self.server.app.app_context():
                rows = self.server.db().execute('SELECT id,status FROM team_badges').fetchall()
                self.assertEqual([tuple(row) for row in rows], [(original_id, 'Active')])

    def test_owner_schedule_resolves_repeated_hour_and_preserves_a_saved_choice(self):
        self.add('Security')
        path = '/owner/team'
        november = datetime(datetime.now(ZoneInfo('America/Los_Angeles')).year + 1, 11, 1).date()
        day = november + timedelta(days=(6 - november.weekday()) % 7)
        fields = dict(started=f'{day}T01:30', ended=f'{day}T03:00', role='Security', member=1)
        self.assertNotIn(b'name="started_occurrence"', self.owner.get(path).data)
        ambiguous = self.post(self.owner, path, action='schedule-add', **fields).data
        self.assertIn(b'name="started_occurrence" required', ambiguous)
        self.assertIn(b'First time', ambiguous)
        self.assertIn(b'01:30 AM PDT', ambiguous)
        self.assertIn(b'01:30 AM PST', ambiguous)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_scheduled_shifts').fetchone()[0], 0)
        self.assertEqual(self.post(self.owner, path, action='schedule-add', **fields,
                                   started_occurrence='second').status_code, 303)
        edit = self.owner.get(path + '?scheduled_shift=1').data
        self.assertIn(b'option value="second" selected>Second time', edit)
        changed = dict(fields, ended=f'{day}T04:00')
        self.assertEqual(self.post(self.owner, path, action='schedule-edit', scheduled_shift=1, version=1,
                                   **changed).status_code, 303)
        with self.server.app.app_context():
            row = self.server.db().execute('SELECT starts,ends,version FROM team_scheduled_shifts').fetchone()
            self.assertEqual((row['ends'] - row['starts']) // 60, 150)
            self.assertEqual(row['version'], 2)

    def test_employee_acknowledges_only_current_timecard_revision(self):
        self.add('Security')
        self.login()
        self.seed_timecard(reason='Paper')
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-break', shift=1,
                                   started='2025-01-01T20:00', ended='2025-01-01T20:30', reason='Paper').status_code, 303)
        self.assertIn(b'timecard changed', self.post(self.worker, '/team-clock', action='acknowledge-time',
                                                    shift=1, version='0:0').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='acknowledge-time',
                                   shift=1, version='0:1').status_code, 303)
        self.assertIn(b'Employee acknowledged', self.owner.get('/owner/team?shift=1').data)
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-break', shift=1,
                                   started='2025-01-01T21:00', ended='2025-01-01T21:15', reason='Second break').status_code, 303)
        self.assertNotIn(b'Employee acknowledged', self.owner.get('/owner/team?shift=1').data)

    def test_manual_role_reports_and_export_have_no_calculated_shares(self):
        for role in ('Bartender', 'Barback', 'Security'):
            self.assertEqual(self.add(role).status_code, 303)
        for member, role in enumerate(('Bartender', 'Barback', 'Security'), 1):
            self.assertEqual(self.login(credential=f'TB-{member:04d}').status_code, 303)
            self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
            page = self.worker.get('/team-clock').data
            if role == 'Bartender':
                self.assertIn(b'Reported tips from POS', page)
            elif role == 'Barback':
                self.assertIn(b'Reported barback earnings', page)
            else:
                self.assertNotIn(b'name="tips"', page)
            fields = {'card_tips': '0', 'cash_tips': '0'} if role == 'Bartender' else {'tips': '0'} if role == 'Barback' else {}
            self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=member, **fields).status_code, 303)
            receipt = self.worker.get('/team-clock').data
            expected = {'Bartender': b'Your bartender tip report was submitted with your clock-out.',
                        'Barback': b'Your barback earnings report was submitted with your clock-out.',
                        'Security': b'<strong>Clocked out</strong>'}[role]
            self.assertIn(expected, receipt)
            self.assertEqual(self.post(self.worker, '/team-clock', action='signout').status_code, 303)
        export = self.owner.get('/owner/team?format=csv').get_data(as_text=True)
        rows = list(csv.DictReader(io.StringIO(export)))
        self.assertEqual(len(rows), 3)
        for banned in ('Bartender share', 'Barback share', 'Barback pool', 'Allocation', 'Percentage'):
            self.assertNotIn(banned, rows[0])
        self.assertEqual(next(row for row in rows if row['Role'] == 'Bartender')['Reported bartender tips'], '$0.00')
        self.assertEqual(next(row for row in rows if row['Role'] == 'Barback')['Reported barback earnings'], '$0.00')
        self.assertEqual(next(row for row in rows if row['Role'] == 'Security')['Reported barback earnings'], '')

    def test_two_same_day_assignments_match_their_own_timecards(self):
        self.add('Security')
        pacific = ZoneInfo('America/Los_Angeles')
        def instant(hour):
            return int(datetime(2025, 1, 10, hour, tzinfo=pacific).timestamp())
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('INSERT INTO team_scheduled_shifts(member,role,starts,ends) VALUES (1,?,?,?)',
                       ('Security', instant(12), instant(16)))
            db.execute('INSERT INTO team_scheduled_shifts(member,role,starts,ends) VALUES (1,?,?,?)',
                       ('Security', instant(18), instant(22)))
        for start, end in (('12:05', '16:00'), ('18:05', '22:00')):
            self.seed_timecard(started=f'2025-01-10T{start}', ended=f'2025-01-10T{end}',
                               reason='Paper time sheet')
        owner_rows = list(csv.DictReader(io.StringIO(
            self.owner.get('/owner/team?format=csv').get_data(as_text=True))))
        for row in owner_rows:
            expected = '12:00 PM PST' if '12:05 PM PST' in row['Clock in'] else '06:00 PM PST'
            self.assertIn(expected, row['Scheduled start'])
            self.assertTrue(row['Owner timestamp'])
            self.assertIn('Owner recorded missed shift: Paper time sheet', row['Correction history'])
        self.assertEqual(self.login().status_code, 303)
        employee_rows = list(csv.DictReader(io.StringIO(
            self.worker.get('/team-clock?format=csv').get_data(as_text=True))))
        for row in employee_rows:
            expected = '12:00 PM PST' if '12:05 PM PST' in row['Clock in'] else '06:00 PM PST'
            self.assertIn(expected, row['Scheduled start'])
            self.assertTrue(row['Owner timestamp'])
        self.assertIn(b'06:00 PM PST', self.owner.get('/owner/team?shift=2').data)
        self.assertIn(b'Owner timestamp:', self.owner.get('/owner/team?shift=2').data)

    def test_timecard_keeps_scheduled_hours_after_assignment_changes(self):
        self.add('Security')
        pacific = ZoneInfo('America/Los_Angeles')
        def instant(hour):
            return int(datetime(2025, 1, 10, hour, tzinfo=pacific).timestamp())
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('INSERT INTO team_scheduled_shifts(member,role,starts,ends) VALUES (1,?,?,?)',
                       ('Security', instant(12), instant(16)))
        self.seed_timecard(started='2025-01-10T12:05', ended='2025-01-10T16:00',
                           reason='Paper time sheet')
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('UPDATE team_scheduled_shifts SET starts=?,ends=?,version=version+1 WHERE id=1',
                       (instant(13), instant(17)))
        owner_row = next(csv.DictReader(io.StringIO(
            self.owner.get('/owner/team?format=csv').get_data(as_text=True))))
        self.assertIn('12:00 PM PST', owner_row['Scheduled start'])
        self.assertIn('04:00 PM PST', owner_row['Scheduled end'])
        self.assertIn(b'12:00 PM PST', self.owner.get('/owner/team?shift=1').data)

    def test_clock_in_snapshots_assigned_hours_for_later_schedule_edits(self):
        self.add('Security')
        now = int(time.time())
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('INSERT INTO team_scheduled_shifts(member,role,starts,ends) VALUES (1,?,?,?)',
                       ('Security', now - 600, now + 7200))
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        def scheduled_start():
            export = self.owner.get('/owner/team?format=csv').get_data(as_text=True)
            return next(csv.DictReader(io.StringIO(export)))['Scheduled start']
        original = scheduled_start()
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('UPDATE team_scheduled_shifts SET starts=?,ends=?,version=version+1 WHERE id=1',
                       (now + 3600, now + 10800))
        self.assertEqual(scheduled_start(), original)

    def test_owner_schedule_editor_uses_a_chooser_and_not_an_upcoming_list(self):
        self.add('Security')
        assigned = self.post(self.owner, '/owner/team', action='schedule-add', member=1, role='Security',
                             started='2027-01-01T17:00', ended='2027-01-01T23:00')
        self.assertEqual(assigned.status_code, 303)
        page = self.owner.get('/owner/team').data
        self.assertIn(b'data-schedule-editor', page)
        self.assertIn(b'data-schedule-choice', page)
        self.assertNotIn(b'<h3>Upcoming shifts</h3>', page)
        self.assertNotIn(b'data-barback-percent', page)
        self.assertNotIn(b'Change personal PIN', self.worker.get('/team-clock').data)
        for obsolete in (b'Profile photo', b'Generate random NFC code', b'Print employee badge',
                         b'Barback pool', b'Bartender share', b'Barback share',
                         b'Tip percentage', b'Repeated hour'):
            self.assertNotIn(obsolete, page)

    def test_owner_can_correct_missing_barback_report_with_reason(self):
        self.add('Barback')
        self.seed_timecard(started='2025-01-01T18:00', ended='2025-01-01T22:00',
                           reason='Paper time sheet')
        page = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Missing earnings report', page)
        self.assertIn(b'Record missing barback earnings', page)
        self.assertIn(b'Enter a reason', self.post(self.owner, '/owner/team', action='record-missing-tip',
                                                  shift=1, total='12').data)
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=1,
                                   total='12', reason='Barback confirmed cash count').status_code, 303)
        export = self.owner.get('/owner/team?shift=1&format=csv').get_data(as_text=True)
        row = next(csv.DictReader(io.StringIO(export)))
        self.assertEqual(row['Reported barback earnings'], '$12.00')
        self.assertEqual(row['Reported bartender tips'], '')
        self.assertIn('Barback confirmed cash count', row['Correction history'])
        self.assertTrue(row['Owner timestamp'])
        printable = self.owner.get('/owner/team?shift=1').data
        for required in (b'Work date:', b'Scheduled:', b'Employee timestamp:', b'Review status:',
                         b'Owner timestamp:', b'Reported barback earnings $12.00',
                         b'Barback confirmed cash count'):
            self.assertIn(required, printable)
        self.assertIn(b'Barback confirmed cash count', self.owner.get('/owner/team/audit').data)

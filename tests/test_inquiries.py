"""Check group receipts and the staff mail retry path on disposable data."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
import fcntl
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import re
import sqlite3
from stat import S_IMODE
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch


def field(response, name):
    return re.search(rb'name="' + name.encode() + rb'"[^>]*\bvalue="([^"]+)"', response.data)[1].decode()


class GroupInquiriesTest(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory(prefix='trunks-inquiries-')
        self.addCleanup(state.cleanup)
        env = patch.dict(os.environ, {
            'TRUNKS_STATE': state.name,
            'TRUNKS_SMTP_HOST': '',
            'TRUNKS_SMTP_PORT': '587',
            'TRUNKS_SMTP_USER': '',
            'TRUNKS_MAIL_FROM': '',
            'TRUNKS_MAIL_TO': '',
            'TRUNKS_PUBLIC_URL': '',
        })
        env.start()
        self.addCleanup(env.stop)
        spec = spec_from_file_location('_trunks_inquiries_test', Path(__file__).resolve().parents[1] / 'server.py')
        self.server = module_from_spec(spec)
        sys.modules[spec.name] = self.server
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(self.server)
        self.app = self.server.app
        self.guest = self.app.test_client()

    def form(self):
        response = self.guest.get('/groups')
        self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
        return dict(csrf=field(response, 'csrf'), submission_id=field(response, 'submission_id'),
                    name='QA guest', email='guest@example.test',
                    day=(datetime.now(self.server.LA).date() + timedelta(days=2)).isoformat(),
                    guests='12', note='Test data only')

    def get_inquiries(self):
        with self.app.app_context():
            return self.server.rows('SELECT * FROM inquiries ORDER BY id')

    def test_group_note_limits_keep_the_draft_and_allow_retry(self):
        page = self.guest.get('/groups')
        self.assertIn(b'maxlength="1200" aria-describedby="group-note-limit"', page.data)
        self.assertIn(b'Up to 1,200 characters.', page.data)
        # One emoji uses two of the character units counted by the browser.
        note = '🎉' * 600
        entry = dict(self.form(), note=note + 'a')
        review = self.guest.post('/groups', data=entry)
        self.assertEqual(review.status_code, 400)
        self.assertIn(b'Keep the note to 1,200 characters or fewer', review.data)
        self.assertIn(entry['note'].encode(), review.data)
        self.assertEqual(field(review, 'submission_id'), entry['submission_id'])
        self.assertFalse(self.get_inquiries())
        saved = self.guest.post('/groups', data=dict(entry, note=note))
        self.assertEqual(saved.status_code, 303)
        self.assertEqual(self.get_inquiries()[0]['note'], note)

    def test_group_confirmations_follow_their_redirects_across_tabs(self):
        first = self.form()
        second = dict(self.form(), name='Second guest')
        responses = [self.guest.post('/groups', data=entry) for entry in (first, second)]
        self.assertEqual([response.status_code for response in responses], [303, 303])
        links = [response.headers['Location'] for response in responses]
        self.assertNotEqual(*links)
        self.assertNotIn(first['submission_id'], links[0])
        self.assertNotIn(first['email'], links[0])

        fresh = self.guest.get('/groups')
        self.assertIn(b'Plan a group visit', fresh.data)
        self.assertNotIn(b'Your inquiry reached', fresh.data)
        for link in reversed(links):
            receipt = self.guest.get(link)
            self.assertIn(b'Your inquiry reached', receipt.data)
            self.assertIn(b'Send another inquiry', receipt.data)
            self.assertEqual(receipt.headers['Cache-Control'], 'private, no-store')

        repeated = self.guest.post('/groups', data=first, follow_redirects=True)
        self.assertIn(b'Your inquiry reached', repeated.data)
        self.assertEqual(len(self.get_inquiries()), 2)

    def test_group_confirmation_requires_same_session_and_expires(self):
        entry = self.form()
        now = int(time.time())
        with patch('itsdangerous.timed.TimestampSigner.get_timestamp', return_value=now):
            posted = self.guest.post('/groups', data=entry)
        link = posted.headers['Location']
        self.assertIn(b'Your inquiry reached', self.guest.get(link).data)
        self.assertIn(b'Plan a group visit', self.app.test_client().get(link).data)
        with patch('itsdangerous.timed.TimestampSigner.get_timestamp', return_value=now + 301):
            expired = self.guest.get(link)
        self.assertNotIn(b'Your inquiry reached', expired.data)
        self.assertIn(b'Plan a group visit', expired.data)
        self.assertEqual(len(self.get_inquiries()), 1)

    def test_group_draft_can_be_resubmitted_after_the_browser_session_changes(self):
        entry = self.form()
        for existing_count in (0, 1):
            new_session = self.app.test_client()
            stale = new_session.post('/groups', data=entry)
            self.assertEqual(stale.status_code, 403)
            self.assertEqual(stale.headers['Cache-Control'], 'private, no-store')
            self.assertIn(b'Your details are still here.', stale.data)
            self.assertNotIn(b'Your inquiry reached', stale.data)
            self.assertEqual(len(self.get_inquiries()), existing_count)
            for name in ('name', 'email', 'day', 'guests', 'submission_id'):
                self.assertEqual(field(stale, name), entry[name])
            self.assertIn(entry['note'].encode(), stale.data)

            fresh_csrf = field(stale, 'csrf')
            self.assertNotEqual(fresh_csrf, entry['csrf'])
            retried = new_session.post('/groups', data=dict(entry, csrf=fresh_csrf), follow_redirects=True)
            self.assertIn(b'Your inquiry reached', retried.data)
            self.assertEqual(len(self.get_inquiries()), 1)

    def test_multiline_inquiry_retry_matches_browser_and_legacy_line_endings(self):
        entry = dict(self.form(), note='First line\nSecond line')
        self.assertEqual(self.guest.post('/groups', data=entry).status_code, 303)
        browser_retry = self.guest.post('/groups', data=dict(entry, note='First line\r\nSecond line'))
        self.assertEqual(browser_retry.status_code, 303)

        with self.app.app_context():
            self.server.write('UPDATE inquiries SET note=? WHERE submission_id=?',
                              ('First line\r\nSecond line', entry['submission_id']))
        legacy_retry = self.guest.post('/groups', data=entry, follow_redirects=True)
        self.assertIn(b'Your inquiry reached', legacy_retry.data)
        self.assertEqual(len(self.get_inquiries()), 1)

    def test_edited_draft_requires_a_new_confirmation(self):
        entry = self.form()
        receipt = self.guest.post('/groups', data=entry, follow_redirects=True)
        self.assertIn(b'Your inquiry reached', receipt.data)
        self.assertIn(b'Send another inquiry', receipt.data)
        retry = self.guest.post('/groups', data=dict(entry, guests='012'), follow_redirects=True)
        self.assertIn(b'Your inquiry reached', retry.data)
        self.assertEqual(len(self.get_inquiries()), 1)

        draft = dict(entry, guests='20')
        review = self.guest.post('/groups', data=draft, follow_redirects=True)
        self.assertEqual(review.status_code, 409)
        self.assertEqual(review.headers['Cache-Control'], 'private, no-store')
        self.assertIn(b'already sent an earlier inquiry', review.data)
        self.assertNotIn(b'Your inquiry reached', review.data)
        self.assertEqual(field(review, 'guests'), '20')
        self.assertEqual(field(review, 'email'), entry['email'])
        fresh = field(review, 'submission_id')
        self.assertNotEqual(fresh, entry['submission_id'])
        self.assertEqual([row['guests'] for row in self.get_inquiries()], [12])

        sent = self.guest.post('/groups', data=dict(draft, submission_id=fresh), follow_redirects=True)
        self.assertIn(b'Your inquiry reached', sent.data)
        self.assertEqual([row['guests'] for row in self.get_inquiries()], [12, 20])

    def test_email_outage_queues_retry_without_losing_inquiry(self):
        config = ('127.0.0.1', 'sender@example.test', 'staff@example.test')
        entry = self.form()
        with patch.object(self.server, 'inquiry_mail_config', return_value=config), \
             patch.object(self.server.smtplib, 'SMTP') as smtp:
            connection = smtp.return_value.__enter__.return_value
            connection.send_message.side_effect = OSError('local test outage')
            result = self.guest.post('/groups', data=entry, follow_redirects=True)
            self.assertIn(b'Your inquiry reached', result.data)
            inquiry = self.get_inquiries()[0]
            self.assertEqual(inquiry['notification_attempts'], 0)
            self.assertIsNotNone(inquiry['notification_due'])
            self.guest.post('/groups', data=entry)
            self.assertEqual(smtp.call_count, 0)

            runner = self.app.test_cli_runner()
            failed = runner.invoke(args=['retry-inquiry-mail'])
            self.assertEqual(failed.exit_code, 0, failed.output)
            self.assertIn('Sent 0. Rescheduled 1.', failed.output)
            inquiry = self.get_inquiries()[0]
            self.assertEqual(inquiry['notification_attempts'], 1)
            self.assertGreater(inquiry['notification_due'], datetime.now().timestamp())
            self.guest.post('/groups', data=entry)
            self.assertEqual(smtp.call_count, 1)

            backup = runner.invoke(args=['backup'])
            self.assertEqual(backup.exit_code, 0, backup.output)
            with closing(sqlite3.connect(backup.output.strip())) as snapshot:
                self.assertEqual(snapshot.execute(
                    'SELECT guests,notification_due FROM inquiries'
                ).fetchone(), (12, None))
            self.assertIsNotNone(self.get_inquiries()[0]['notification_due'])

            with self.app.app_context():
                self.server.write('UPDATE inquiries SET notification_due=0 WHERE id=?', (inquiry['id'],))
            connection.send_message.side_effect = None
            # A failure while closing SMTP happens after the server has accepted the mail.
            smtp.return_value.__exit__.side_effect = OSError('connection closed after delivery')
            retried = runner.invoke(args=['retry-inquiry-mail'])
            self.assertEqual(retried.exit_code, 0, retried.output)
            self.assertIn('Sent 1. Rescheduled 0.', retried.output)
            self.assertIsNone(self.get_inquiries()[0]['notification_due'])
            self.assertEqual(self.get_inquiries()[0]['notification_attempts'], 2)
            self.assertEqual(smtp.call_count, 2)
            self.assertIn('Sent 0. Rescheduled 0.', runner.invoke(args=['retry-inquiry-mail']).output)
            self.assertEqual(smtp.call_count, 2)
            messages = [call.args[0] for call in connection.send_message.call_args_list]
            self.assertEqual(messages[0]['Message-ID'], messages[1]['Message-ID'])

    def test_backup_leaves_last_good_snapshot_when_cleanup_fails(self):
        runner = self.app.test_cli_runner()
        with self.app.app_context(), self.server.db() as conn:
            conn.execute('INSERT INTO login_attempts VALUES (?, ?)', ('192.0.2.1', 1))
        result = runner.invoke(args=['backup'])
        self.assertEqual(result.exit_code, 0, result.output)
        snapshot = Path(result.output.strip())
        self.assertEqual(S_IMODE(snapshot.stat().st_mode), 0o600)
        with closing(sqlite3.connect(snapshot)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone(), ('ok',))
            self.assertEqual(conn.execute('SELECT count(*) FROM login_attempts').fetchone(), (0,))

        with self.app.app_context(), self.server.db() as conn:
            conn.execute('''CREATE TRIGGER test_backup_failure BEFORE DELETE ON login_attempts
                            BEGIN SELECT RAISE(ABORT, 'simulated cleanup failure'); END''')
        failed = runner.invoke(args=['backup'])
        self.assertNotEqual(failed.exit_code, 0)
        self.assertIn('Could not finish the database backup', failed.output)
        self.assertEqual(list(snapshot.parent.iterdir()), [snapshot])
        with self.app.app_context():
            self.assertEqual(len(self.server.rows('SELECT * FROM login_attempts')), 1)

    def test_public_pages_keep_working_while_activity_counts_cannot_write(self):
        routes = {
            '/events/1': ('Event views', b'Christmas'),
            '/events/1/calendar.ics': ('Calendar downloads', b'BEGIN:VCALENDAR'),
            '/groups': ('Group page views', b'Plan a group visit'),
        }
        with closing(sqlite3.connect(self.server.STATE/'bar.sqlite')) as writer, writer:
            writer.execute('BEGIN IMMEDIATE')
            writer.execute('UPDATE settings SET ends=19')
            for path, (_, expected) in routes.items():
                with self.subTest(path=path):
                    response = self.guest.get(path)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(expected, response.data)
            self.assertEqual(self.guest.get('/menu-data').json['hours']['ends'], 20)
        self.assertEqual(self.guest.get('/menu-data').json['hours']['ends'], 19)

        for path in routes:
            self.assertEqual(self.guest.get(path).status_code, 200)
        with self.app.app_context():
            counts = dict(self.server.rows('SELECT action, SUM(count) FROM metrics GROUP BY action'))
        self.assertEqual(counts, {name: 1 for name, _ in routes.values()})

    def test_inquiry_form_preserves_the_draft_when_a_write_times_out(self):
        entry = self.form()
        database = self.server.STATE/'bar.sqlite'
        with closing(sqlite3.connect(database)) as writer, writer, \
             closing(sqlite3.connect(database, timeout=0)) as attempt:
            writer.execute('BEGIN IMMEDIATE')
            with patch.object(self.server, 'db', return_value=attempt):
                response = self.guest.post('/groups', data=entry)
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.headers['Retry-After'], '2')
            self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
            self.assertIn(b'Please wait a moment and select Send inquiry again', response.data)
            self.assertNotIn(b'Your inquiry reached', response.data)
            for name in ('name', 'email', 'day', 'guests', 'submission_id'):
                self.assertEqual(field(response, name), entry[name])
            self.assertIn(entry['note'].encode(), response.data)
            self.assertEqual(self.get_inquiries(), [])

        for _ in range(2):
            receipt = self.guest.post('/groups', data=entry, follow_redirects=True)
            self.assertIn(b'Your inquiry reached', receipt.data)
        self.assertEqual(len(self.get_inquiries()), 1)

    def test_overlapping_workers_claim_only_one_delivery(self):
        inquiry = self.form()
        self.assertEqual(self.guest.post('/groups', data=inquiry).status_code, 303)
        inquiry_id = self.get_inquiries()[0]['id']
        with self.app.app_context():
            self.server.write('UPDATE inquiries SET notification_due=0 WHERE id=?', (inquiry_id,))
        accepted, release = Event(), Event()

        def hold_delivery(message):
            accepted.set()
            if not release.wait(5):
                raise AssertionError('Test did not release the SMTP call')

        def send():
            with self.app.app_context():
                return self.server.deliver_inquiry_notification(inquiry_id)

        config = ('127.0.0.1', 'sender@example.test', 'staff@example.test')
        with patch.object(self.server, 'inquiry_mail_config', return_value=config), \
             patch.object(self.server.smtplib, 'SMTP') as smtp, ThreadPoolExecutor(2) as pool:
            smtp.return_value.__enter__.return_value.send_message.side_effect = hold_delivery
            first = pool.submit(send)
            try:
                self.assertTrue(accepted.wait(5))
                self.assertIsNone(pool.submit(send).result(timeout=4))
            finally:
                release.set()
            self.assertTrue(first.result(timeout=5))
            self.assertEqual(smtp.call_count, 1)

    def test_scheduled_worker_skips_an_active_worker_even_if_mail_is_due(self):
        config = ('127.0.0.1', 'sender@example.test', 'staff@example.test')
        runner = self.app.test_cli_runner()
        with patch.object(self.server, 'inquiry_mail_config', return_value=config), \
             patch.object(self.server.smtplib, 'SMTP') as smtp:
            self.assertIn('Sent 0. Rescheduled 0.', runner.invoke(args=['retry-inquiry-mail']).output)
            lock_path = self.server.STATE/'inquiry-mail.lock'
            self.assertEqual(S_IMODE(lock_path.stat().st_mode), 0o600)
            self.assertEqual(self.guest.post('/groups', data=self.form()).status_code, 303)
            with lock_path.open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                skipped = runner.invoke(args=['retry-inquiry-mail'])
                self.assertEqual(skipped.exit_code, 0, skipped.output)
                self.assertIn('Staff email delivery is already running.', skipped.output)
                self.assertEqual(self.get_inquiries()[0]['notification_attempts'], 0)
                smtp.assert_not_called()
            self.assertIn('Sent 1. Rescheduled 0.', runner.invoke(args=['retry-inquiry-mail']).output)
            self.assertIsNone(self.get_inquiries()[0]['notification_due'])
            smtp.assert_called_once()

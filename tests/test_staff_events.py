"""Test the staff session lifecycle and Pacific-time calendar behavior."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


def form_token(response):
    return re.search(rb'name="csrf" value="([^"]+)"', response.data)[1].decode()


class StaffAndEventsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        state = tempfile.TemporaryDirectory(prefix='trunks-staff-events-')
        cls.addClassCleanup(state.cleanup)
        env = patch.dict(os.environ, {
            'TRUNKS_STATE': state.name,
            'TRUNKS_OWNER_PIN': '30718592',
            'TRUNKS_PUBLIC_URL': '',
            'TRUNKS_SMTP_HOST': '',
        })
        env.start()
        cls.addClassCleanup(env.stop)
        spec = spec_from_file_location('_trunks_staff_events_test', Path(__file__).resolve().parents[1] / 'server.py')
        cls.server = module_from_spec(spec)
        sys.modules[spec.name] = cls.server
        cls.addClassCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(cls.server)
        cls.app = cls.server.app

    def sign_in(self, client, pin='30718592'):
        csrf = form_token(client.get('/staff'))
        response = client.post('/staff', data={'action': 'login', 'pin': pin, 'csrf': csrf})
        self.assertEqual(response.status_code, 303)
        desk = client.get('/staff')
        self.assertIn(b'Group inquiries', desk.data)
        return form_token(desk)

    def test_staff_login_expiration_sign_out_and_rotation(self):
        first, second = self.app.test_client(), self.app.test_client()
        first_csrf = self.sign_in(first)
        self.sign_in(second)
        with self.app.app_context():
            self.assertEqual(len(self.server.rows('SELECT token_hash FROM staff_sessions')), 2)

        signed_out = first.post('/staff', data={'action': 'logout', 'csrf': first_csrf})
        self.assertEqual(signed_out.status_code, 303)
        self.assertIn(b'Owner PIN', first.get('/staff').data)
        self.assertIn(b'Group inquiries', second.get('/staff').data)
        with self.app.app_context():
            self.assertEqual(len(self.server.rows('SELECT token_hash FROM staff_sessions')), 1)
            self.server.write('UPDATE staff_sessions SET expires=?', (0,))

        self.assertIn(b'Owner PIN', second.get('/staff').data)
        self.sign_in(second)
        with self.app.app_context():
            self.assertEqual(len(self.server.rows('SELECT token_hash FROM staff_sessions')), 1)
        new_pin = '04920726'
        reset = self.app.test_cli_runner().invoke(args=['reset-owner-pin'], input=(new_pin + '\n') * 2)
        self.assertEqual(reset.exit_code, 0, reset.output)
        self.assertIn(b'Owner PIN', second.get('/staff').data)
        csrf = form_token(second.get('/staff'))
        for rejected in ('Not-a-numeric-password', '30718592'):
            response = second.post('/staff', data={'action': 'login', 'pin': rejected, 'csrf': csrf})
            self.assertEqual(response.status_code, 403)
        self.sign_in(second, pin=new_pin)
        backup = self.app.test_cli_runner().invoke(args=['backup'])
        self.assertEqual(backup.exit_code, 0, backup.output)
        with closing(sqlite3.connect(backup.output.strip())) as snapshot:
            self.assertEqual(snapshot.execute('SELECT count(*) FROM staff_sessions').fetchone(), (0,))
            self.assertEqual(snapshot.execute('SELECT count(*) FROM drinks').fetchone(), (42,))
        self.assertIn(b'Group inquiries', second.get('/staff').data)

    def test_event_form_rejects_a_time_skipped_by_clocks(self):
        staff = self.app.test_client()
        csrf = self.sign_in(staff)
        invalid = staff.post('/staff', data={
            'action': 'event', 'csrf': csrf, 'title': 'Spring gap QA',
            'creation_id': secrets.token_urlsafe(24),
            'start': '2027-03-14T02:30', 'end': '2027-03-14T04:00',
            'visible': 'on',
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertIn(b'Choose valid start and end times in Pacific time.', invalid.data)
        self.assertEqual(staff.post('/staff', data={'action': 'logout', 'csrf': csrf}).status_code, 303)

    def test_happy_hour_controls_preserve_the_daily_schedule(self):
        staff, guest = self.app.test_client(), self.app.test_client()
        csrf = self.sign_in(staff)
        expiry = self.server.next_closing_timestamp()
        for mode, expected in (('on', 'on'), ('off', 'off'), ('schedule', None)):
            with patch.object(self.server, 'next_closing_timestamp', return_value=expiry):
                response = staff.post('/staff', data={'action': 'happy-mode', 'csrf': csrf, 'mode': mode})
            self.assertEqual(response.status_code, 303)
            hours = guest.get('/menu-data').json['hours']
            self.assertEqual((hours['opens'], hours['ends']), (13, 20))
            self.assertEqual(hours['happy_override'], expected)
            if expected:
                self.assertEqual(hours['happy_override_until'], expiry)
                if expected == 'on':
                    backup = self.app.test_cli_runner().invoke(args=['backup'])
                    self.assertEqual(backup.exit_code, 0, backup.output)
                    with closing(sqlite3.connect(backup.output.strip())) as snapshot:
                        self.assertEqual(snapshot.execute(
                            'SELECT opens,ends,happy_override,happy_override_until FROM settings'
                        ).fetchone(), (13, 20, None, None))
                    self.assertEqual(guest.get('/menu-data').json['hours']['happy_override'], 'on')
            else:
                self.assertIsNone(hours['happy_override_until'])
        self.assertEqual(staff.post('/staff', data={'action': 'logout', 'csrf': csrf}).status_code, 303)

    def test_saved_event_art_overrides_title_and_refreshes_homepage(self):
        staff, guest = self.app.test_client(), self.app.test_client()
        csrf = self.sign_in(staff)
        now = datetime.now(self.server.LA).replace(tzinfo=None, second=0, microsecond=0)
        version = re.search(rb'id="next-events" data-version="([^"]+)"', guest.get('/').data)[1].decode()
        form = {
            'action': 'event', 'csrf': csrf, 'title': 'Christmas Countdown Test',
            'creation_id': secrets.token_urlsafe(24),
            'start': (now + timedelta(days=2)).isoformat(timespec='minutes'),
            'end': (now + timedelta(days=2, hours=2)).isoformat(timespec='minutes'),
            'visible': 'on', 'art': 'new-year-countdown',
        }
        self.assertEqual(staff.post('/staff', data=form).status_code, 303)
        with self.app.app_context():
            event = self.server.rows('SELECT id,version FROM events WHERE creation_id=?',
                                     (form['creation_id'],))[0]
        url = f"/events/{event['id']}"
        self.assertIn(b'event-art art-amber new-year-countdown-scene', guest.get(url).data)
        changed = guest.get('/menu-data', query_string={'events_version': version}).json['events']
        self.assertIn('next-event art-amber new-year-countdown-scene', changed['spotlight'])
        self.assertIn(f'data-event-id="{event["id"]}"', changed['spotlight'])
        form.pop('creation_id')
        form.update(id=event['id'], version=event['version'], art='pride-street')
        self.assertEqual(staff.post('/staff', data=form).status_code, 303)
        detail = guest.get(url).data
        self.assertIn(b'event-art art-amber pride-street-scene', detail)
        self.assertNotIn(b'new-year-countdown-scene', detail)
        changed = guest.get('/menu-data', query_string={'events_version': changed['version']}).json['events']
        self.assertIn('next-event art-amber pride-street-scene', changed['spotlight'])
        self.assertIn(f'data-event-id="{event["id"]}"', changed['spotlight'])
        self.assertEqual(staff.post('/staff', data={'action': 'logout', 'csrf': csrf}).status_code, 303)

    def test_happy_hour_override_ends_at_the_current_shift_closing(self):
        cases = [
            # Before and after Pacific midnight have the same closing time.
            (datetime(2027, 1, 2, 7, 59, tzinfo=timezone.utc), (2027, 1, 2, 10)),
            (datetime(2027, 1, 2, 8, 1, tzinfo=timezone.utc), (2027, 1, 2, 10)),
            # At closing, the next manual choice is for the next shift.
            (datetime(2027, 1, 2, 10, tzinfo=timezone.utc), (2027, 1, 3, 10)),
            # Spring skips 2 AM, so the shift closes at the first valid instant.
            (datetime(2027, 3, 14, 9, 59, tzinfo=timezone.utc), (2027, 3, 14, 10)),
            # The repeated 1 AM hour still belongs to the same shift.
            (datetime(2027, 11, 7, 9, 30, tzinfo=timezone.utc), (2027, 11, 7, 10)),
        ]
        for current, expected in cases:
            with self.subTest(current=current):
                self.assertEqual(
                    self.server.next_closing_timestamp(current),
                    datetime(*expected, tzinfo=timezone.utc).timestamp(),
                )

    def test_calendar_exports_the_same_instant_through_fall_back(self):
        title = 'Trunks: Après 🪩, música y café; ' * 4 + 'Fin'
        description = 'Celebrate with música.\nBring a friend, or two; all are welcome. 🎶'
        with self.app.app_context(), self.server.db() as db:
            event_id = db.execute(
                'INSERT INTO events(title,start,end,description,visible) VALUES(?,?,?,?,1)',
                (title, '2027-11-07T00:45', '2027-11-07T01:10', description),
            ).lastrowid
            active = datetime(2027, 11, 7, 8, 5, tzinfo=timezone.utc)
            repeated_hour = active + timedelta(hours=1)
            self.assertIn(event_id, [e['id'] for e in self.server.upcoming(active)])
            self.assertNotIn(event_id, [e['id'] for e in self.server.upcoming(repeated_hour)])

        guest = self.app.test_client()
        download = guest.get(f'/events/{event_id}/calendar.ics')
        self.assertEqual(download.status_code, 200)
        lines = download.data.split(b'\r\n')
        self.assertTrue(all(len(line) <= 75 for line in lines))
        for line in lines:
            line.decode('utf-8')
        unfolded = download.data.replace(b'\r\n ', b'').decode('utf-8')
        self.assertIn('DTSTART:20271107T074500Z\r\n', unfolded)
        self.assertIn('DTEND:20271107T081000Z\r\n', unfolded)
        self.assertIn('SUMMARY:' + title.replace(',', r'\,').replace(';', r'\;') + '\r\n', unfolded)
        self.assertIn(r'DESCRIPTION:Celebrate with música.\nBring a friend\, or two\; all are welcome. 🎶', unfolded)
        page = guest.get(f'/events/{event_id}')
        self.assertEqual(page.status_code, 200)
        google = re.search(r'https://calendar.google.com/calendar/render\?[^"]+', page.text)[0]
        dates = parse_qs(urlsplit(google.replace('&amp;', '&')).query)['dates'][0]
        self.assertEqual(dates, '20271107T074500Z/20271107T081000Z')

    def test_annual_event_moves_forward_when_spring_skips_its_start(self):
        with self.app.app_context(), self.server.db() as db:
            event_id = db.execute(
                'INSERT INTO events(title,start,end,description,visible,annual) VALUES(?,?,?,?,1,1)',
                ('Annual spring QA', '2026-03-14T02:30', '2026-03-14T03:30', ''),
            ).lastrowid
            now = datetime(2027, 3, 13, tzinfo=timezone.utc)
            event = next(e for e in self.server.upcoming(now) if e['id'] == event_id)
        self.assertEqual(event['start'], '2027-03-14T03:30')
        self.assertEqual(event['end'], '2027-03-14T04:30')

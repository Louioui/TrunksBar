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
import tempfile
import time
from threading import Barrier
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo


class TeamClockTest(unittest.TestCase):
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

    def add(self, role, pin='654321'):
        return self.post(self.owner, '/owner/team', action='add', role=role, name='Sample employee', pin=pin)

    def login(self, credential='TB-0001', pin='654321', kiosk='0'):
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
        self.assertEqual(self.owner.get('/owner/team/card/1').status_code, 200)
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

    def test_employee_pin_change_ends_other_sessions(self):
        self.assertEqual(self.add('Security').status_code, 303)
        self.assertEqual(self.login().status_code, 303)
        other = self.server.app.test_client()
        other.get('/team-clock')
        self.assertEqual(self.post(other, '/team-clock', action='login',
                                   credential='TB-0001', pin='654321').status_code, 303)
        change = dict(action='change-pin', new_pin='654322', confirm_pin='654322')
        self.assertIn(b'did not match', self.post(self.worker, '/team-clock', current_pin='999999', **change).data)
        self.assertEqual(self.post(self.worker, '/team-clock', current_pin='654321', **change).status_code, 303)
        self.assertEqual(self.post(other, '/team-clock', action='in').status_code, 403)
        self.assertIn(b'My shift records', self.worker.get('/team-clock').data)
        self.post(self.worker, '/team-clock', action='signout')
        self.assertIn(b'Check your', self.login().data)
        self.assertEqual(self.login(pin='654322').status_code, 303)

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
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1).status_code, 303)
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

    def test_pin_change_has_a_separate_attempt_limit(self):
        self.add('Security')
        self.login()
        change = dict(action='change-pin', current_pin='000000', new_pin='654322', confirm_pin='654322')
        with patch('team_clock.time.time', return_value=time.time()):
            for _ in range(15):
                self.assertIn(b'did not match', self.post(self.worker, '/team-clock', **change).data)
            self.assertEqual(self.post(self.worker, '/team-clock', **change).status_code, 429)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)

    def test_employee_photo_is_private_and_strips_exif(self):
        from PIL import Image

        self.add('Security')
        self.login()
        original = io.BytesIO()
        exif = Image.Exif()
        exif[270] = 'Private metadata'
        Image.new('RGB', (800, 400)).save(original, 'JPEG', exif=exif)
        original.seek(0)
        path = '/owner/team/photo/1'
        self.assertEqual(self.post(self.owner, path, action='upload', photo=(original, 'sample.jpg')).status_code, 303)
        photo = self.owner.get(path)
        self.assertEqual(photo.mimetype, 'image/jpeg')
        self.assertIn('no-store', photo.headers['Cache-Control'])
        with Image.open(io.BytesIO(photo.data)) as image:
            self.assertEqual(image.size, (512, 256))
            self.assertFalse(image.getexif())
        self.assertEqual(self.worker.get(path).status_code, 403)
        self.assertEqual(self.post(self.owner, path, action='remove').status_code, 303)
        self.assertEqual(self.owner.get(path).status_code, 404)

    def test_employee_creation_saves_optional_photo_with_invitation(self):
        from PIL import Image

        fields = dict(action='add', role='Security', name='New employee')
        invalid = self.post(self.owner, '/owner/team', **fields, photo=(io.BytesIO(b'invalid'), 'bad.png'))
        self.assertEqual(invalid.status_code, 400)
        original = io.BytesIO()
        Image.effect_noise((400, 400), 80).save(original, 'PNG')
        self.assertGreater(original.tell(), 16384)
        original.seek(0)
        created = self.post(self.owner, '/owner/team', **fields, photo=(original, 'photo.png'))
        self.assertIn(b'one-time setup code', created.data)
        self.assertEqual(self.owner.get('/owner/team/photo/1').mimetype, 'image/jpeg')
        self.assertEqual(self.owner.get('/owner/team/photo/2').status_code, 404)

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
        self.assertIn(b'Employee ID or card', self.worker.get('/team-clock?kiosk=1').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1).status_code, 403)
        with self.server.app.app_context():
            self.assertEqual(self.server.db().execute('SELECT COUNT(*) FROM team_shifts').fetchone()[0], 1)

    def test_bartender_clock_out_retry_preserves_tip_amount_and_original_punch(self):
        self.add('Bartender')
        self.assertEqual(self.login(kiosk='1').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in',
                                   submission=secrets.token_urlsafe(24)).status_code, 303)
        self.assertEqual(self.login(kiosk='1').status_code, 303)
        submitted = dict(action='out', shift=1, tips='125.05', cash_tips='25.05',
                         card_tips='105.00', tip_adjustment='-5',
                         submission=secrets.token_urlsafe(24))
        self.assertEqual(self.post(self.worker, '/team-clock', json=True, **submitted).status_code, 200)
        with self.server.app.app_context():
            saved_at = self.server.db().execute('SELECT ended FROM team_shifts').fetchone()[0]
        altered = dict(submitted, tip_adjustment='-4')
        self.assertEqual(self.post(self.worker, '/team-clock', json=True, **altered).status_code, 409)
        with patch('team_clock.time') as clock:
            clock.time.return_value = saved_at + 10
            retry = self.post(self.worker, '/team-clock', json=True, **submitted)
        self.assertEqual(retry.json, {'saved': True, 'destination': '/team-clock?kiosk=1'})
        with self.server.app.app_context():
            db = self.server.db()
            self.assertEqual([tuple(row) for row in db.execute('SELECT ended,tips,barback FROM team_shifts')],
                             [(saved_at, 12505, 2501)])
            self.assertEqual([tuple(row) for row in db.execute('SELECT adjustment FROM team_tip_details')], [(-500,)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM team_audit WHERE action='out'").fetchone()[0], 1)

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
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missed-shift', member=1,
                                   started='2025-01-01T18:00', ended='2025-01-01T23:00',
                                   reason='Paper log').status_code, 303)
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
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1).status_code, 303)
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
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='10').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        opened = self.worker.get('/team-clock').data
        self.assertIn('Security · Clocked in'.encode(), opened)
        self.assertNotIn(b'Reported tips from POS', opened)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=2).status_code, 303)
        export = self.owner.get('/owner/team?format=csv').get_data(as_text=True)
        self.assertCountEqual([(row['Role'], row['Reported tips']) for row in csv.DictReader(io.StringIO(export))],
                              [('Bartender', '$10.00'), ('Security', '—')])

    def test_bartender_tip_amount_boundaries(self):
        self.add('Bartender')
        self.login()
        for shift, amount, expected in ((1, '0', '$0.00'), (2, '9999999.99', '$2,000,000.00')):
            self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
            self.assertIn(b'Submit tip report and clock out', self.worker.get('/team-clock').data)
            for invalid in ('-0.01', '10000000', '1.001'):
                response = self.post(self.worker, '/team-clock', json=True, action='out', shift=shift, tips=invalid)
                self.assertEqual(response.status_code, 422)
            self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=shift, tips=amount).status_code, 303)
            export = self.owner.get(f'/owner/team?format=csv&shift={shift}').get_data(as_text=True)
            self.assertEqual(next(csv.DictReader(io.StringIO(export)))['Barback share'], expected)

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
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Missing tip report', report)
        self.assertIn(b'POS temporarily unavailable', report)
        self.assertIn(b'Clock-out exception used', report)
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=1,
                                   reason='POS restored', total='100').status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Tip report: Submitted.', report)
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
                                  credential=credential, pin='654321', station=station)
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
        self.assertIn(b'Enter reported tips', self.post(self.worker, '/team-clock', action='out', shift=1).data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='125.05',
                                   cash_tips='25.05', card_tips='105', tip_adjustment='-5',
                                   tip_notes='=sample').status_code, 303)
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
        self.assertIn(b'Completed,Owner', report.data)
        self.assertNotIn(b'Sample employee', self.owner.get('/owner/team?format=csv&approval=unapproved').data)
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-tip', shift=1,
                                   version=3, total='130', reason='Recount').status_code, 303)
        self.assertIn(b'$104.00', self.owner.get('/owner/team?format=csv').data)
        export = self.owner.get('/owner/team?format=csv&shift=1').get_data(as_text=True)
        row = next(csv.DictReader(io.StringIO(export)))
        self.assertEqual(row['Reported tips'], '$130.00')
        self.assertEqual(row['Original reported tips'], '$125.05')
        self.assertEqual(row['Original cash tips'], '$25.05')
        self.assertEqual(row['Original card tips'], '$105.00')
        self.assertEqual(row['Original POS adjustment'], '-$5.00')
        self.assertEqual(row['Tip notes'], "'=sample")
        personal = self.worker.get('/team-clock?record=1').data
        self.assertIn(b'Tip report history', personal)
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
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='100').status_code, 303)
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
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='125.05').status_code, 303)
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
        self.assertIn(b'$104.00', self.owner.get('/owner/team?format=csv').data)

    def test_public_website_and_menu_qr_do_not_expose_team_records(self):
        self.assertEqual(self.post(self.owner, '/owner/team', action='add', name='Private Team Fixture',
                                   role='Bartender', pin='654321').status_code, 303)
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='1234.56').status_code, 303)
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
            self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=employee, tips=total).status_code, 303)
            self.post(self.worker, '/team-clock', action='signout')
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-tip', shift=2, version=0,
                                   total='520', reason='Second bartender recount').status_code, 303)
        self.assertEqual(self.login(credential='TB-0001').status_code, 303)
        own = self.worker.get('/team-clock?record=1').data
        self.assertIn(b'Reported tips $126.70', own)
        self.assertEqual(self.worker.get('/team-clock?record=2').status_code, 404)
        self.assertEqual(self.worker.get('/team-clock?record=2&format=csv').status_code, 404)
        history = self.worker.get('/team-clock').data
        self.assertNotIn(b'Second bartender recount', history)
        self.assertNotIn(b'$520.00', history)
        export = self.worker.get('/team-clock?format=csv').get_data(as_text=True)
        self.assertEqual([row['Reported tips'] for row in csv.DictReader(io.StringIO(export))], ['$126.70'])

    def test_manager_can_review_and_needs_owner_delegation_to_approve(self):
        self.add('Bartender')
        self.add('Manager')
        self.login()
        self.assertEqual(self.worker.get('/team-manager').status_code, 403)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='100').status_code, 303)
        self.post(self.worker, '/team-clock', action='signout')
        self.login(credential='TB-0002')
        dashboard = self.worker.get('/team-manager').data
        self.assertIn(b'Manager Console', dashboard)
        self.assertIn(b'Clocked out', dashboard)
        self.assertIn(b'/team-manager?employee=1#team-reports', dashboard)
        self.assertNotIn(b'Employees and ID cards', dashboard)
        self.assertEqual(self.worker.get('/owner/team').status_code, 302)
        self.assertEqual(self.post(self.worker, '/team-manager', action='review', shift=1, version=0).status_code, 303)
        reviewed = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Tip report: Reviewed.', reviewed)
        self.assertIn(b'Reviewed by Manager TB-0002', reviewed)
        approve = dict(action='approve', shift=1, version=1)
        self.assertEqual(self.post(self.worker, '/team-manager', **approve).status_code, 403)
        self.assertEqual(self.post(self.owner, '/owner/team', action='manager-policy', approve='yes').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-manager', **approve).status_code, 303)
        self.assertIn(b'Approved by Manager TB-0002', self.owner.get('/owner/team?shift=1').data)
        self.assertEqual(self.post(self.worker, '/team-manager', action='lock', shift=1, version=2).status_code, 403)
        export = self.owner.get('/owner/team?format=csv&shift=1').get_data(as_text=True)
        self.assertEqual(next(csv.DictReader(io.StringIO(export)))['Approved by'], 'Manager TB-0002')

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

    def test_manager_time_correction_requires_current_owner_permission(self):
        self.add('Security')
        self.add('Manager')
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missed-shift', member=1,
                                   started='2025-01-01T18:00', ended='2025-01-01T23:00',
                                   reason='Paper record').status_code, 303)
        self.assertEqual(self.login(credential='TB-0002').status_code, 303)
        with self.server.app.app_context():
            row = self.server.db().execute('SELECT started,ended FROM team_shifts WHERE id=1').fetchone()
        correction = dict(action='correct-time', shift=1, version=f'0:{row["started"]}:{row["ended"]}',
                          started='2025-01-01T18:00', ended='2025-01-02T00:00', reason='Confirmed closing time')
        self.assertEqual(self.post(self.worker, '/team-manager', **correction).status_code, 403)
        self.assertEqual(self.post(self.owner, '/owner/team', action='manager-policy', correct_time='yes').status_code, 303)
        self.assertIn(b'Save clock correction', self.worker.get('/team-manager?shift=1').data)
        self.assertEqual(self.post(self.worker, '/team-manager', **correction).status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Manager TB-0002 correction', report)
        self.assertIn(b'6h 0m', report)
        break_fix = dict(action='correct-break', shift=1, started='2025-01-01T20:00',
                         ended='2025-01-01T20:30', reason='Break from paper record')
        self.assertEqual(self.post(self.worker, '/team-manager', **break_fix).status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        self.assertIn(b'Manager TB-0002 break correction', report)
        self.assertIn(b'5h 30m', report)
        dashboard = self.owner.get('/owner/team').data
        self.assertIn(b'Recent corrections', dashboard)
        self.assertIn(b'Clock correction by Manager TB-0002', dashboard)
        self.assertIn(b'Break correction by Manager TB-0002', dashboard)
        self.assertEqual(self.post(self.owner, '/owner/team', action='manager-policy').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-manager', **correction).status_code, 403)
        self.assertEqual(self.post(self.worker, '/team-manager', **break_fix).status_code, 403)

    def test_shift_reassignment_preserves_owner_history_and_moves_employee_access(self):
        self.add('Security')
        self.add('Security')
        for member, start, end in ((1, '18:00', '21:00'), (2, '20:00', '22:00'), (1, '16:00', '17:00')):
            self.assertEqual(self.post(self.owner, '/owner/team', action='record-missed-shift', member=member,
                                       started=f'2025-01-01T{start}', ended=f'2025-01-01T{end}',
                                       reason='Paper log').status_code, 303)
        correction = dict(action='reassign-time', previous_member=1, recipient=2, reason='Wrong employee selected')
        self.assertIn(b'overlaps', self.post(self.owner, '/owner/team', shift=1, **correction).data)
        self.assertEqual(self.post(self.owner, '/owner/team', shift=3, **correction).status_code, 303)
        self.assertIn(b'Assignment corrected', self.owner.get('/owner/team?shift=3').data)
        self.login()
        self.assertEqual(self.worker.get('/team-clock?record=3').status_code, 404)
        self.post(self.worker, '/team-clock', action='signout')
        self.login(credential='TB-0002')
        self.assertEqual(self.worker.get('/team-clock?record=3').status_code, 200)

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

    def test_printed_qr_uses_configured_site_address(self):
        self.add('Barback')
        with patch.object(self.server, 'PUBLIC_URL', 'https://team.example.test'):
            with patch('team_clock.qrcode.make', wraps=self.server.qrcode.make) as make:
                self.assertEqual(self.owner.get('/owner/team/card/1.png').mimetype, 'image/png')
                destination = make.call_args.args[0]
                self.assertTrue(destination.startswith('https://team.example.test/team-clock?card='))
            badge = self.owner.get('/owner/team/card/1')
            self.assertIn(b'https://team.example.test/team-clock', badge.data)
            self.assertIn(b'Print badge or save PDF', badge.data)
            self.assertIn(b'download="Trunks-TB-0001-QR.png"', badge.data)
            self.assertEqual(self.worker.get('/owner/team/card/1.png').status_code, 403)

    def test_barback_clocks_out_and_can_request_a_correction_from_their_timecard(self):
        self.add('Barback')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        punch = self.worker.get('/team-clock').data
        self.assertIn(b'Clock out', punch)
        self.assertNotIn(b'Reported tips from POS', punch)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1).status_code, 303)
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
        self.assertIn(b'$200.00 bartender share', report)
        self.assertIn(b'$50.00 barback pool', report)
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
        self.assertIn(f'Reported tips for {today}'.encode(), report)
        self.assertIn(b'aria-label="Owner Console sections"', report)
        self.assertIn(b'role=Bartender&amp;shift_state=completed#team-reports', report)

    def test_owner_settings_audit_records_changes_without_duplicate_saves(self):
        for fields in (dict(action='tip-policy', barback_percent=25),
                       dict(action='barback-visibility', visible='yes'),
                       dict(action='manager-policy', approve='yes')):
            for _ in range(2):
                self.assertEqual(self.post(self.owner, '/owner/team', **fields).status_code, 303)
        path = '/owner/team/audit?scope=settings'
        response = self.owner.get(path)
        self.assertIn(b'from 20% to 25%', response.data)
        self.assertIn(b'enabled barback access', response.data)
        self.assertIn(b'Tip approval: allowed', response.data)
        self.assertEqual(response.data.count(b'class="team-record"'), 3)
        self.assertEqual(self.worker.get(path).status_code, 403)

    def test_new_split_leaves_open_and_historical_shifts_at_original_rate(self):
        self.add('Bartender')
        self.login()
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='tip-policy', barback_percent=25).status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=1, tips='100').status_code, 303)
        self.assertEqual(self.post(self.worker, '/team-clock', action='in').status_code, 303)
        self.assertIn(b'75% bartender and 25% barback', self.worker.get('/team-clock').data)
        self.assertEqual(self.post(self.worker, '/team-clock', action='out', shift=2, tips='100').status_code, 303)
        for shift, expected in ((1, '$20.00'), (2, '$25.00')):
            export = self.owner.get(f'/owner/team?format=csv&shift={shift}').get_data(as_text=True)
            self.assertEqual(next(csv.DictReader(io.StringIO(export)))['Barback share'], expected)

    def test_missed_shift_uses_rate_effective_at_pacific_start(self):
        self.add('Bartender')
        pacific = ZoneInfo('America/Los_Angeles')
        effective = int(datetime(2025, 1, 2, 18, tzinfo=pacific).timestamp())
        with self.server.app.app_context(), self.server.db() as db:
            db.execute('INSERT INTO team_tip_policy_history(effective_at,barback_percent) VALUES (?,25)', (effective,))
            db.execute('INSERT INTO team_tip_policy VALUES (1,30)')
        for shift, day, expected in ((1, '01', '$20.00'), (2, '02', '$25.00')):
            saved = self.post(self.owner, '/owner/team', action='record-missed-shift', member=1,
                              started=f'2025-01-{day}T18:00', ended=f'2025-01-{day}T20:00', reason='Paper log')
            self.assertEqual(saved.status_code, 303)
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

    def test_emergency_paper_shift_can_be_reconstructed_and_reviewed(self):
        self.add('Bartender')
        sheet = self.owner.get('/owner/team/emergency-sheet')
        self.assertEqual(sheet.status_code, 200)
        self.assertIn(b'Reported POS tip total', sheet.data)
        self.assertIn(b'Record a missed shift', sheet.data)
        self.assertNotEqual(self.worker.get('/owner/team/emergency-sheet').status_code, 200)
        response = self.post(self.owner, '/owner/team', action='record-missed-shift', member=1,
                             started='2025-01-10T22:00', ended='2025-01-11T02:00',
                             reason='Emergency paper time sheet')
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='correct-break', shift=1,
                                   started='2025-01-10T23:45', ended='2025-01-11T00:15',
                                   reason='Break recorded on paper').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=1,
                                   total='650', reason='POS total on paper').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='review-timecard', shift=1,
                                   version='0:1:0').status_code, 303)
        report = self.owner.get('/owner/team?shift=1').data
        for entry in (b'3h 30m recorded', b'$520.00', b'$130.00', b'Emergency paper time sheet',
                      b'Break recorded on paper', b'POS total on paper', b'Timecard reviewed by owner'):
            self.assertIn(entry, report)

    def test_upgrade_recovers_legacy_late_tip_audit_and_snapshots_shift_name(self):
        self.add('Bartender')
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missed-shift', member=1,
                                   started='2025-01-10T18:00', ended='2025-01-10T23:00',
                                   reason='Paper times').status_code, 303)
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
        self.add('Bartender')
        self.assertEqual(self.login().status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missed-shift', member=1,
                                   started='2025-01-10T18:00', ended='2025-01-10T23:00',
                                   reason='Paper times').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missing-tip', shift=1,
                                   total='100', reason='Verified after POS recovery').status_code, 303)
        self.assertEqual(self.post(self.owner, '/owner/team', action='review-timecard', shift=1,
                                   version='0:0:0').status_code, 303)
        snapshot = self.server.app.test_cli_runner().invoke(args=['backup'])
        self.assertEqual(snapshot.exit_code, 0, snapshot.output)
        with tempfile.TemporaryDirectory() as restored:
            shutil.copyfile(snapshot.output.strip(), Path(restored) / 'bar.sqlite')
            with patch.dict(os.environ, {'TRUNKS_STATE': restored}):
                spec = spec_from_file_location('_team_clock_restored_server', self.server.__file__)
                server = module_from_spec(spec)
                spec.loader.exec_module(server)
            with server.app.app_context():
                self.assertEqual(server.db().execute('SELECT COUNT(*) FROM team_sessions').fetchone()[0], 0)
            owner = server.app.test_client()
            owner.get('/staff')
            self.assertEqual(self.post(owner, '/staff', action='login', password='92617304').status_code, 303)
            report = owner.get('/owner/team?shift=1').data
            self.assertIn(b'Timecard reviewed by owner', report)
            self.assertIn(b'Verified after POS recovery', report)
            self.assertIn(b'Reported tips $100.00', report)

    def test_repeated_hour_must_be_disambiguated_and_skipped_hour_is_invalid(self):
        self.add('Security')
        fields = dict(action='record-missed-shift', member=1, reason='Paper log')
        repeated = dict(started='2025-11-02T01:15', ended='2025-11-02T01:45')
        self.assertIn(b'Enter a reason and valid Pacific', self.post(self.owner, '/owner/team', **fields, **repeated).data)
        self.assertEqual(self.post(self.owner, '/owner/team', **fields, **repeated,
                                   started_occurrence='first', ended_occurrence='second').status_code, 303)
        self.assertIn(b'1h 30m', self.owner.get('/owner/team?shift=1').data)
        skipped = self.post(self.owner, '/owner/team', **fields, started='2025-03-09T02:15',
                            ended='2025-03-09T03:45', started_occurrence='first')
        self.assertIn(b'Enter a reason and valid Pacific', skipped.data)

    def test_employee_acknowledges_only_current_timecard_revision(self):
        self.add('Security')
        self.login()
        self.assertEqual(self.post(self.owner, '/owner/team', action='record-missed-shift', member=1,
                                   started='2025-01-01T18:00', ended='2025-01-01T23:00', reason='Paper').status_code, 303)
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

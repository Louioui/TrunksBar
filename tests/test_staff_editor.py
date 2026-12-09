"""Verify staff edit reviews, retries, and poster validation on disposable state."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import os
from pathlib import Path
import re
from secrets import token_urlsafe
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image


def csrf(response):
    return re.search(rb'name="csrf" value="([^"]+)"', response.data)[1].decode()


class StaffEditorTest(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory(prefix='trunks-editor-')
        self.addCleanup(state.cleanup)
        env = patch.dict(os.environ, {
            'TRUNKS_STATE': state.name, 'TRUNKS_OWNER_PIN': '82351670',
            'TRUNKS_PUBLIC_URL': '', 'TRUNKS_SMTP_HOST': '',
        })
        env.start()
        self.addCleanup(env.stop)
        spec = spec_from_file_location('_trunks_editor_test', Path(__file__).resolve().parents[1] / 'server.py')
        self.server = module_from_spec(spec)
        sys.modules[spec.name] = self.server
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(self.server)
        self.client = self.server.app.test_client()
        sign_in = self.client.get('/staff')
        self.assertEqual(self.client.post('/staff', data={
            'action': 'login', 'csrf': csrf(sign_in), 'password': '82351670',
        }).status_code, 303)
        self.token = csrf(self.client.get('/staff'))

    def save(self, **fields):
        return self.client.post('/staff', data=dict(csrf=self.token, **fields), follow_redirects=True)

    def rows(self, query, arguments=()):
        with self.server.app.app_context():
            return self.server.rows(query, arguments)

    def test_each_staff_redirect_displays_only_its_own_confirmation(self):
        drink = self.client.post('/staff', data=dict(
            csrf=self.token, action='drink', creation_id=token_urlsafe(24),
            category='Cocktails', name='Tab test drink', price='$10', visible='on'))
        schedule = self.client.post('/staff', data=dict(
            csrf=self.token, action='hours', schedule_version='0', opens=13, ends=21))
        self.assertEqual(drink.status_code, 303)
        self.assertEqual(schedule.status_code, 303)

        # Both submissions finished before either tab followed its redirect.
        for result, section, message in (
            (drink, b'staff-drinks', b'Drink saved.'),
            (schedule, b'happy-hours', b'Happy-hour times saved.'),
        ):
            response = self.client.get(result.headers['Location'])
            self.assertEqual(response.data.count(b'data-result-param="notice"'), 1)
            self.assertIn(message, response.data)
            heading = response.data.find(b'id="' + section + b'"')
            notice = response.data.find(b'data-result-param="notice"')
            self.assertGreaterEqual(heading, 0)
            self.assertGreater(notice, heading)
        self.assertNotIn(b'data-result-param="notice"', self.client.get('/staff').data)

    def test_staff_confirmation_is_specific_to_the_login_and_expires(self):
        now = int(time.time())
        with patch('itsdangerous.timed.TimestampSigner.get_timestamp', return_value=now):
            response = self.client.post('/staff', data=dict(csrf=self.token, action='happy-mode', mode='off'))
        notice_url = response.headers['Location']
        self.assertIn(b'Happy hour is off until closing.', self.client.get(notice_url).data)

        another_login = self.server.app.test_client()
        sign_in = another_login.get('/staff')
        self.assertEqual(another_login.post('/staff', data={
            'action': 'login', 'csrf': csrf(sign_in), 'password': '82351670',
        }).status_code, 303)
        self.assertNotIn(b'data-result-param="notice"', another_login.get(notice_url).data)

        with patch('itsdangerous.timed.TimestampSigner.get_timestamp', return_value=now + 301):
            expired = self.client.get(notice_url)
        self.assertEqual(expired.status_code, 200)
        self.assertIn(b'Off until closing', expired.data)
        self.assertNotIn(b'data-result-param="notice"', expired.data)

    def test_edited_add_draft_gets_review_instead_of_false_duplicate_receipt(self):
        draft = dict(action='drink', creation_id=token_urlsafe(24), category='Cocktails',
                     name='Test drink', price='$10', visible='on')
        self.assertIn(b'Drink saved.', self.save(**draft).data)
        self.assertIn(b'This drink was already saved.', self.save(**draft).data)
        review = self.save(**dict(draft, price='$12'))
        self.assertEqual(review.status_code, 409)
        self.assertIn(b'This form already added a drink.', review.data)
        self.assertIn(b'value="$12"', review.data)
        renewed = re.search(rb'name="creation_id" value="([^"]+)"',
                            review.data.split(b'id="staff-drinks"', 1)[1])[1].decode()
        self.assertNotEqual(renewed, draft['creation_id'])
        self.assertEqual([r[0] for r in self.rows("SELECT price FROM drinks WHERE name='Test drink'")], ['$10'])
        self.assertIn(b'Drink saved.', self.save(**dict(draft, price='$12', creation_id=renewed)).data)
        stored = self.rows("SELECT price FROM drinks WHERE name='Test drink' ORDER BY id")
        self.assertEqual([r[0] for r in stored], ['$10', '$12'])

    def test_retry_and_old_form_cannot_overwrite_a_newer_price(self):
        drink_id = self.rows("SELECT id FROM drinks WHERE name='Imported Beer'")[0][0]
        entry = dict(action='drink', id=drink_id, version=0, category='Happy Hour',
                     name='Imported Beer', visible='on', price='$14')
        self.assertIn(b'Drink saved.', self.save(**entry).data)
        self.assertIn(b'This drink was already saved.', self.save(**entry).data)
        old = dict(entry, price='$9')
        review = self.save(**old)
        self.assertEqual(review.status_code, 409)
        self.assertIn(b'Currently saved', review.data)
        self.assertIn(b'<dd>$14</dd>', review.data)
        self.assertIn(b'value="$9"', review.data)
        unversioned = old.copy()
        unversioned.pop('version')
        self.assertEqual(self.save(**unversioned).status_code, 409)
        self.assertEqual(tuple(self.rows('SELECT price,version FROM drinks WHERE id=?', (drink_id,))[0]), ('$14', 1))
        self.assertIn(b'Drink saved.', self.save(**dict(old, version=1)).data)
        self.assertEqual(tuple(self.rows('SELECT price,version FROM drinks WHERE id=?', (drink_id,))[0]), ('$9', 2))

    def test_menu_read_and_last_updated_agree_during_a_staff_save(self):
        with closing(sqlite3.connect(self.server.STATE/'bar.sqlite')) as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode=WAL').fetchone(), ('wal',))
        drink_id = self.rows("SELECT id FROM drinks WHERE name='Imported Beer'")[0][0]
        select_rows = self.server.rows

        def save_after_menu_read(query, arguments=()):
            result = select_rows(query, arguments)
            if query == 'select * from drinks where visible order by id':
                with self.server.app.app_context():
                    response = self.save(action='drink', id=drink_id, version=0, category='Happy Hour',
                                         name='Imported Beer', visible='on', price='$14')
                self.assertIn(b'Drink saved.', response.data)
            return result

        guest = self.server.app.test_client()
        with patch.object(self.server, 'rows', side_effect=save_after_menu_read):
            original = guest.get('/menu-data').json
        self.assertEqual(dict(original['menu']['Happy Hour'])['Imported Beer'], '')
        self.assertIsNone(original['hours']['menu_updated'])

        updated = guest.get('/menu-data').json
        self.assertEqual(dict(updated['menu']['Happy Hour'])['Imported Beer'], '')
        self.assertIsNotNone(updated['hours']['menu_updated'])

    def test_happy_hour_page_reads_hours_and_specials_from_one_snapshot(self):
        with closing(sqlite3.connect(self.server.STATE/'bar.sqlite')) as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode=WAL').fetchone(), ('wal',))
        drink_id = self.rows("SELECT id FROM drinks WHERE name='Imported Beer'")[0][0]
        select_rows = self.server.rows

        def save_during_read(query, arguments=()):
            result = select_rows(query, arguments)
            if query == 'select * from drinks where visible order by id':
                with self.server.app.app_context():
                    hours = self.save(action='hours', schedule_version='0', opens=13, ends=21)
                    price = self.save(action='drink', id=drink_id, version=0, category='Happy Hour',
                                      name='Imported Beer', visible='on', price='$14')
                self.assertIn(b'Happy-hour times saved.', hours.data)
                self.assertIn(b'Drink saved.', price.data)
            return result

        guest = self.server.app.test_client()
        with patch.object(self.server, 'rows', side_effect=save_during_read):
            initial = guest.get('/happy-hour')
        self.assertIn(b'1:00 PM to 8:00 PM Pacific', initial.data)
        self.assertIn(b'<span>Imported Beer</span>', initial.data)
        self.assertNotIn(b'$6', initial.data)
        self.assertEqual(initial.headers['Cache-Control'], 'private, no-cache')

        current = guest.get('/happy-hour')
        self.assertIn(b'1:00 PM to 9:00 PM Pacific', current.data)
        self.assertIn(b'<span>Imported Beer</span>', current.data)
        self.assertNotIn(b'$14', current.data)
        self.assertIn(b'<script defer src="/menu-refresh.js"></script>', current.data)

    def test_stale_happy_hour_schedule_requires_review_and_preserves_the_draft(self):
        second = self.server.app.test_client()
        sign_in = second.get('/staff')
        self.assertEqual(second.post('/staff', data={
            'action': 'login', 'csrf': csrf(sign_in), 'password': '82351670',
        }).status_code, 303)
        page = second.get('/staff')
        version_pattern = rb'name="schedule_version" value="(\d+)"'
        version = re.search(version_pattern, page.data)[1].decode()
        self.assertIn(b'Happy-hour times saved.', self.save(action='hours', schedule_version=version,
                                                           opens=14, ends=19).data)
        draft = dict(action='hours', csrf=csrf(page), schedule_version=version, opens=13, ends=21)
        review = second.post('/staff', data=draft)
        self.assertEqual(review.status_code, 409)
        self.assertIn(b'Currently saved', review.data)
        self.assertIn('2:00 PM–7:00 PM Pacific'.encode(), review.data)
        form = review.data.split(b'aria-label="Daily happy-hour schedule"', 1)[1].split(b'</form>', 1)[0]
        self.assertIn(b'value="13" selected', form)
        self.assertIn(b'value="21" selected', form)
        self.assertEqual(tuple(self.rows('SELECT opens,ends,schedule_version FROM settings')[0]), (14, 19, 1))

        reviewed = dict(draft, schedule_version=re.search(version_pattern, form)[1].decode())
        self.assertEqual(second.post('/staff', data=reviewed).status_code, 303)
        self.assertEqual(second.post('/staff', data=reviewed).status_code, 303)
        self.assertEqual(tuple(self.rows('SELECT opens,ends,schedule_version FROM settings')[0]), (13, 21, 2))

        invalid = second.post('/staff', data=dict(reviewed, opens=20, ends=15))
        self.assertEqual(invalid.status_code, 400)
        self.assertIn(b'Choose an end time after the start time.', invalid.data)
        self.assertEqual(tuple(self.rows('SELECT opens,ends,schedule_version FROM settings')[0]), (13, 21, 2))

    def save_while_database_busy(self, **fields):
        path = self.server.STATE/'bar.sqlite'
        with closing(sqlite3.connect(path)) as writer, writer, \
             closing(sqlite3.connect(path, timeout=0)) as attempt:
            writer.execute('BEGIN IMMEDIATE')
            attempt.row_factory = sqlite3.Row
            with patch.object(self.server, 'db', return_value=attempt):
                response = self.save(**fields)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers['Retry-After'], '2')
        self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
        return response

    def test_busy_happy_hour_override_shows_the_current_setting_and_allows_retry(self):
        changes = (
            ('on', 'turn Happy Hour on', b'Using the daily schedule', None, b'Happy hour is on until closing.'),
            ('off', 'turn Happy Hour off', b'On until closing', 'on', b'Happy hour is off until closing.'),
            ('schedule', 'switch to the daily schedule', b'Off until closing', 'off',
             b'Happy hour is back on the daily schedule.'),
        )
        guest = self.server.app.test_client()
        for mode, description, current_label, current_mode, confirmation in changes:
            with self.subTest(mode=mode):
                draft = {'action': 'happy-mode', 'mode': mode}
                retry = self.save_while_database_busy(**draft)
                self.assertIn(f'Could not {description}.'.encode(), retry.data)
                self.assertIn(current_label, retry.data)
                self.assertEqual(guest.get('/menu-data').json['hours']['happy_override'], current_mode)
                saved = self.save(**draft)
                self.assertIn(confirmation, saved.data)
                self.assertEqual(guest.get('/menu-data').json['hours']['happy_override'],
                                 None if mode == 'schedule' else mode)

    def test_busy_happy_hour_schedule_keeps_its_original_version(self):
        self.assertIn(b'Happy-hour times saved.', self.save(action='hours', schedule_version='0', opens=14, ends=19).data)
        draft = dict(action='hours', schedule_version='0', opens=13, ends=21)
        retry = self.save_while_database_busy(**draft)
        form = retry.data.split(b'aria-label="Daily happy-hour schedule"', 1)[1].split(b'</form>', 1)[0]
        self.assertIn(b'The times could not be saved', form)
        self.assertIn(b'name="schedule_version" value="0"', form)
        self.assertIn(b'value="21" selected', form)
        self.assertEqual(self.save(**draft).status_code, 409)
        self.assertEqual(tuple(self.rows('SELECT opens,ends,schedule_version FROM settings')[0]), (14, 19, 1))

    def test_staff_desk_returns_retry_response_when_database_cannot_be_read(self):
        path = self.server.STATE/'bar.sqlite'
        with closing(sqlite3.connect(path)) as writer, writer, \
             closing(sqlite3.connect(path, timeout=0)) as attempt:
            writer.execute('BEGIN EXCLUSIVE')
            with patch.object(self.server, 'db', return_value=attempt):
                response = self.client.get('/staff', headers={'Accept': 'text/html'})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers['Retry-After'], '2')
        self.assertIn(b'Temporarily unavailable', response.data)
        self.assertIn(b'Return to website settings', response.data)
        self.assertIn(b'Group inquiries', self.client.get('/staff').data)

    def test_save_and_apply_preserves_override_draft_and_rejects_stale_writes(self):
        previous = dict(action='happy-save', mode='off', schedule_version='0')
        busy = self.save_while_database_busy(**previous)
        self.assertIn(b'Could not turn Happy Hour off.', busy.data)
        self.assertIn(b'value="off" selected', busy.data)
        self.assertIn(b'name="schedule_version" value="0"', busy.data)

        self.assertIn(b'Happy hour is on until closing.',
                      self.save(**dict(previous, mode='on')).data)
        conflict = self.save(**previous)
        self.assertEqual(conflict.status_code, 409)
        self.assertIn(b'On until closing', conflict.data)
        self.assertIn(b'value="off" selected', conflict.data)
        self.assertIn(b'name="schedule_version" value="1"', conflict.data)

        schedule = dict(action='happy-save', mode='schedule', schedule_version='1', opens=14, ends=21)
        self.assertIn(b'Daily hours saved and applied.', self.save(**schedule).data)
        self.assertIn(b'Daily hours saved and applied.', self.save(**schedule).data)
        self.assertEqual(tuple(self.rows(
            'SELECT opens,ends,happy_override,happy_override_until,schedule_version FROM settings'
        )[0]), (14, 21, None, None, 2))

    def test_simple_event_editor_publishes_and_keeps_existing_scheduling_flags(self):
        original = dict(action='event', title='Recurring community night', start='2030-07-20T20:00',
                        end='2030-07-21T01:00', art='amber')
        self.assertIn(b'Event saved.', self.save(**original, creation_id=token_urlsafe(24),
                                               annual='on', featured='on').data)
        event_id = self.rows('SELECT id FROM events WHERE title=?', (original['title'],))[0]['id']
        revised = dict(original, id=event_id, version=0, event_editor='simple',
                       art='pride-vinyl-lounge')
        self.assertIn(b'Event saved.', self.save(**revised).data)
        self.assertEqual(tuple(self.rows(
            'SELECT visible,annual,featured,art FROM events WHERE id=?', (event_id,)
        )[0]), (1, 1, 1, 'pride-vinyl-lounge'))
        self.assertEqual(self.server.app.test_client().get(f'/events/{event_id}/calendar.ics').status_code, 200)

    def test_event_with_a_time_outside_the_calendar_range_preserves_the_draft(self):
        response = self.save(action='event', event_editor='simple', title='Invalid date QA',
                             start='9999-12-31T15:00', end='9999-12-31T20:00',
                             creation_id=token_urlsafe(24), art='pride-vinyl-lounge')
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'Choose valid start and end times in Pacific time.', response.data)
        self.assertIn(b'value="Invalid date QA"', response.data)
        self.assertIn(b'name="art" value="pride-vinyl-lounge"', response.data)
        self.assertFalse(self.rows('SELECT id FROM events WHERE title=?', ('Invalid date QA',)))

    def test_event_editors_share_one_artwork_library_and_keep_individual_selections(self):
        for index, theme in enumerate(('christmas', 'new-year', 'pride-vinyl-lounge')):
            saved = self.save(action='event', event_editor='simple', title=f'Artwork check {index}',
                              start='2030-12-12T15:00', end='2030-12-12T20:00',
                              creation_id=token_urlsafe(24), art=theme)
            self.assertIn(b'Event saved.', saved.data)
        page = self.client.get('/staff').data
        self.assertEqual(page.count(b'id="staff-artwork-library"'), 1)
        self.assertEqual(page.count(b'name="art_choice" value="pride-vinyl-lounge"'), 1)
        self.assertIn(b'name="art" value="pride-vinyl-lounge"', page)

    def test_busy_event_editor_keeps_draft_and_prompts_to_reselect_image(self):
        draft = dict(action='event', title='Event waiting to save', start='2030-01-10T20:00',
                     end='2030-01-10T22:00', description='Draft text', visible='on',
                     art='amber', creation_id=token_urlsafe(24))
        image = BytesIO()
        with Image.new('RGB', (8, 8), '#ffa440') as source:
            source.save(image, 'PNG')
        picture = image.getvalue()
        retry = self.save_while_database_busy(**draft, poster=(BytesIO(picture), 'poster.png'))
        self.assertIn(b'Your draft is still here.', retry.data)
        self.assertIn(b'Select your image again before saving.', retry.data)
        self.assertIn(b'value="Event waiting to save"', retry.data)
        self.assertIn(b'Draft text', retry.data)
        self.assertIn(draft['creation_id'].encode(), retry.data)
        self.assertEqual(self.rows('SELECT id FROM events WHERE creation_id=?', (draft['creation_id'],)), [])
        self.assertIn(b'Event saved.', self.save(**draft, poster=(BytesIO(picture), 'poster.png')).data)
        self.assertEqual(len(self.rows('SELECT id FROM events WHERE creation_id=? AND image IS NOT NULL',
                                       (draft['creation_id'],))), 1)

    def test_rescheduled_event_keeps_its_identity_and_updates_the_calendar_revision(self):
        create = dict(action='event', title='Reschedule test', description='Synthetic test',
                      start='2030-11-12T18:00', end='2030-11-12T21:00', art='amber', visible='on')
        initial_time = datetime.now(timezone.utc).replace(microsecond=0)
        with patch.object(self.server, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = initial_time
            self.assertIn(b'Event saved.', self.save(**create, creation_id=token_urlsafe(24)).data)
        event_id = self.rows("SELECT id FROM events WHERE title='Reschedule test'")[0][0]
        guest = self.server.app.test_client()
        path = f'/events/{event_id}/calendar.ics'
        original = guest.get(path)
        self.assertEqual(original.headers['Cache-Control'], 'no-cache')
        self.assertIn(f'UID:event-{event_id}-2030-11-12@trunksbar.local'.encode(), original.data)
        stamp = initial_time.strftime('%Y%m%dT%H%M%SZ')
        self.assertIn(f'SEQUENCE:0\r\nDTSTAMP:{stamp}'.encode(), original.data)
        self.assertIn(b'DTSTART:20301113T020000Z', original.data)
        self.assertEqual(guest.get(path).data, original.data)

        revised_time = initial_time + timedelta(seconds=2)
        revised = dict(create, id=event_id, version=0, start='2030-11-13T19:00', end='2030-11-13T22:00')
        with patch.object(self.server, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = revised_time
            self.assertIn(b'Event saved.', self.save(**revised).data)
        updated = guest.get(path)
        self.assertIn(f'UID:event-{event_id}-2030-11-12@trunksbar.local'.encode(), updated.data)
        revised_stamp = revised_time.strftime('%Y%m%dT%H%M%SZ')
        self.assertIn(f'SEQUENCE:1\r\nDTSTAMP:{revised_stamp}'.encode(), updated.data)
        self.assertIn(b'DTSTART:20301114T030000Z', updated.data)
        self.assertIn(f'URL:http://localhost/events/{event_id}'.encode(), updated.data)
        self.assertIn(b'This event was already saved.', self.save(**revised).data)
        self.assertEqual(guest.get(path).data, updated.data)
        hidden = dict(revised, version=1)
        hidden.pop('visible')
        self.assertIn(b'Event saved.', self.save(**hidden).data)
        removed = guest.get(path)
        self.assertEqual(removed.status_code, 404)
        self.assertIn('no-store', removed.headers['Cache-Control'])

    def test_annual_calendar_identity_tracks_the_occurrence_year(self):
        create = dict(action='event', title='Annual identity test', description='Synthetic test',
                      start='2030-12-15T18:00', end='2030-12-15T21:00', art='amber', visible='on', annual='on')
        self.assertIn(b'Event saved.', self.save(**create, creation_id=token_urlsafe(24)).data)
        event_id = self.rows("SELECT id FROM events WHERE title='Annual identity test'")[0][0]
        guest = self.server.app.test_client()
        path = f'/events/{event_id}/calendar.ics'
        revised = dict(create, id=event_id, version=0, start='2030-12-16T19:00', end='2030-12-16T22:00')
        self.assertIn(b'Event saved.', self.save(**revised).data)
        with patch.object(self.server, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = datetime(2030, 12, 15, 12, tzinfo=timezone.utc)
            this_year = guest.get(path).data
            clock.now.return_value = datetime(2030, 12, 17, 12, tzinfo=timezone.utc)
            next_year = guest.get(path).data
        self.assertIn(f'UID:event-{event_id}-2030-12-15@trunksbar.local'.encode(), this_year)
        self.assertIn(f'UID:event-{event_id}-2031-12-15@trunksbar.local'.encode(), next_year)
        self.assertIn(b'DTSTART:20301217T030000Z', this_year)
        self.assertIn(b'DTSTART:20311217T030000Z', next_year)

    def test_public_poster_uses_phone_orientation_and_drops_embedded_metadata(self):
        upload = BytesIO()
        with Image.new('RGB', (1700, 1000), '#ffbd58') as poster:
            exif = poster.getexif()
            exif[274] = 6  # Rotate clockwise, as a phone photo can specify.
            exif[315] = 'Private test metadata'
            poster.save(upload, 'JPEG', exif=exif)
        upload.seek(0)
        result = self.save(action='event', event_editor='simple', creation_id=token_urlsafe(24),
                           title='Portrait Poster QA', start='2030-05-01T19:00', end='2030-05-02T01:00',
                           art='amber', poster=(upload, 'phone-photo.jpg'))
        self.assertIn(b'Event saved.', result.data)
        event_id = self.rows('SELECT id FROM events WHERE title=?', ('Portrait Poster QA',))[0]['id']
        guest = self.server.app.test_client()
        response = guest.get(f'/events/{event_id}/poster.jpg')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['Cache-Control'], 'no-cache')
        with Image.open(BytesIO(response.data)) as published:
            self.assertEqual(published.format, 'JPEG')
            self.assertEqual(published.size, (847, 1440))
            self.assertFalse(published.getexif())

    def test_oversized_image_and_poster_removal_review_preserve_event(self):
        poster = BytesIO()
        with Image.new('RGB', (80, 80), '#123456') as image:
            image.save(poster, 'PNG')
        poster.seek(0)
        entry = dict(action='event', title='Test poster', description='Synthetic test',
                     start='2027-01-10T20:00', end='2027-01-10T22:00', art='amber', visible='on')
        oversized = BytesIO(bytes(self.server.MAX_POSTER_BYTES + 1))
        invalid = self.save(**entry, creation_id=token_urlsafe(24), poster=(oversized, 'large.png'))
        # Werkzeug's simulated large request uses a temporary multipart stream.
        invalid.request.environ['wsgi.input'].close()
        self.assertEqual(invalid.status_code, 413)
        self.assertIn(b'The image is too large.', invalid.data)
        self.assertIn(b'value="Test poster"', invalid.data)
        self.assertIn(b'Event saved.', self.save(**entry, creation_id=token_urlsafe(24),
                                                poster=(poster, 'poster.png')).data)
        event_id = self.rows("SELECT id FROM events WHERE title='Test poster'")[0][0]
        guest = self.server.app.test_client()
        image_response = guest.get(f'/events/{event_id}/poster.jpg')
        self.assertEqual(image_response.status_code, 200)
        self.assertEqual(image_response.headers['Cache-Control'], 'no-cache')
        current = dict(entry, id=event_id, version=0, title='Test poster renamed')
        self.assertIn(b'Event saved.', self.save(**current).data)
        review = self.save(**entry, id=event_id, version=0, remove_poster='on')
        self.assertEqual(review.status_code, 409)
        self.assertIn(b'<dd>Test poster renamed</dd>', review.data)
        self.assertRegex(review.data, rb'name="remove_poster"\s+checked')
        self.assertNotIn(b'Select your image again', review.data)
        self.assertEqual(guest.get(f'/events/{event_id}/poster.jpg').status_code, 200)
        self.assertIn(b'Event saved.', self.save(**dict(current, version=1, remove_poster='on')).data)
        self.assertEqual(guest.get(f'/events/{event_id}/poster.jpg').status_code, 404)

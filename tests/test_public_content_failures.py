"""Customer content remains available when imported event rows are invalid."""
from importlib.util import module_from_spec,spec_from_file_location
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]

class PublicContentFailureTests(unittest.TestCase):
    def setUp(self):
        state=self.enterContext(tempfile.TemporaryDirectory(prefix='trunks-public-content-'))
        environment={key:value for key,value in os.environ.items() if not key.startswith(('TRUNKS_','SUPABASE_','PG'))}
        environment.update(TRUNKS_STATE=state,TRUNKS_PUBLIC_URL='https://public.example.invalid')
        self.enterContext(patch.dict(os.environ,environment,clear=True))
        spec=spec_from_file_location('_trunks_public_content_failure',ROOT/'server.py')
        self.server=module_from_spec(spec)
        spec.loader.exec_module(self.server)
        self.client=self.server.app.test_client()

    def test_invalid_imported_event_does_not_break_other_public_content(self):
        with self.server.app.app_context():
            self.server.write('DELETE FROM events',())
            for title,start,end in (
                ('Synthetic valid event','2027-06-01T18:00','2027-06-01T22:00'),
                ('Synthetic invalid date','not-a-date','2027-06-01T22:00'),
                ('Synthetic reversed dates','2027-06-02T22:00','2027-06-02T18:00'),
            ):
                self.server.write('INSERT INTO events(title,start,end,description,visible) VALUES (?,?,?,?,1)',(title,start,end,'Synthetic public content only'))
        for path in ('/','/events','/menu-data','/sitemap.xml'):
            response=self.client.get(path,headers={'Accept':'text/html'})
            self.assertEqual(response.status_code,200,path)
            self.assertNotIn(b'Synthetic invalid date',response.data)
            self.assertNotIn(b'Synthetic reversed dates',response.data)
        self.assertIn(b'Synthetic valid event',self.client.get('/events').data)
        with self.server.app.app_context():
            self.assertEqual(len(self.server.rows('SELECT id FROM events')),3,'Public fallback must not delete the imported records')

    def test_empty_content_and_missing_events_have_safe_recovery_states(self):
        with self.server.app.app_context():
            self.server.write('DELETE FROM events',())
            self.server.write('UPDATE drinks SET visible=0',())
        events=self.client.get('/events')
        self.assertEqual(events.status_code,200)
        self.assertIn(b'Check back for upcoming events.',events.data)
        self.assertEqual(self.client.get('/menu').status_code,200)
        missing=self.client.get('/events/999999',headers={'Accept':'text/html'})
        self.assertEqual(missing.status_code,404)
        self.assertIn(b'Page unavailable',missing.data)
        self.assertIn(b'See current events',missing.data)
        for path in ('/events/999999/calendar.ics','/events/999999/poster.jpg'):
            response=self.client.get(path)
            self.assertEqual(response.status_code,404)
            self.assertNotIn(b'Traceback',response.data)

    def test_empty_photo_gallery_explains_the_state_and_offers_public_navigation(self):
        with patch('photography.PHOTOS', []):
            response=self.client.get('/gallery')
        self.assertEqual(response.status_code,200)
        self.assertIn(b'No photos are available right now.',response.data)
        self.assertIn(b'Explore the drink menu',response.data)
        self.assertIn(b'See upcoming events',response.data)
        self.assertNotIn(b'data-night-photo',response.data)
        self.assertNotIn(b'/api/staff',response.data)

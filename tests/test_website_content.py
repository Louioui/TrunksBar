import unittest
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4
from unittest.mock import Mock, patch

from flask import Flask

from staff_api import staff_api
from website_content import (current_event_occurrence, default_website_content,
                             validate_group_inquiry, validate_website_content)


class WebsiteContentTests(unittest.TestCase):
    def test_default_menu_and_annual_roll_forward(self):
        self.assertTrue(default_website_content('menu')['items'])
        event = default_website_content('events')['items'][0]
        rolled = current_event_occurrence(event, now=datetime(2027, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(datetime.fromisoformat(rolled['starts_at']).year, 2027)
        self.assertEqual(datetime.fromisoformat(rolled['ends_at']).year, 2027)

    def test_group_inquiry_validation(self):
        fields = dict(submission_id=str(uuid4()), name='Visitor', email='visitor@example.com',
                      visit_day='2027-01-20', guests=10, note='', website='')
        self.assertEqual(validate_group_inquiry(fields)['guests'], 10)
        with self.assertRaises(ValueError):
            validate_group_inquiry({**fields, 'website': 'spam'})
        with self.assertRaises(ValueError):
            validate_group_inquiry({**fields, 'email': 'invalid'})

    def test_menu_rejects_prices_and_photo_ids_must_be_approved(self):
        with self.assertRaises(ValueError):
            validate_website_content('menu', {'items': [
                {'name': 'Lemonade', 'category': 'Cocktails', 'visible': True, 'price': 12}
            ]})
        with self.assertRaises(ValueError):
            validate_website_content('photos', {'ids': ['unapproved']}, photos={'approved'})

    def test_events_require_available_artwork_and_valid_dates(self):
        event = dict(id='1', title='Christmas', description='',
                     starts_at='2026-12-25T11:00:00-08:00',
                     ends_at='2026-12-26T02:00:00-08:00', art='christmas',
                     visible=True, featured=True, annual=True)
        self.assertEqual(validate_website_content('events', {'items': [event]}, artwork={'christmas'})['items'][0]['id'], '1')
        with self.assertRaises(ValueError):
            validate_website_content('events', {'items': [{**event, 'art': 'missing'}]}, artwork={'christmas'})
        with self.assertRaises(ValueError):
            validate_website_content('events', {'items': [{**event, 'ends_at': event['starts_at']}]}, artwork={'christmas'})

    def test_owner_auth_and_stale_draft(self):
        auth, repository = Mock(), Mock()
        auth.resolve_owner.return_value = (uuid4(), uuid4())
        repository.save_website_draft.return_value = None
        app = Flask(__name__)
        app.register_blueprint(staff_api(auth, repository))
        client = app.test_client()
        path = '/api/staff/owner/website/menu'
        self.assertEqual(client.get(path).status_code, 401)
        self.assertEqual(client.put(path, json={'expected_version': 0, 'content': {'items': []}}).status_code, 401)
        headers = {'Authorization': 'Bearer ' + 'own_' + 'a' * 43}
        self.assertEqual(client.put(path, headers=headers,
                                    json={'expected_version': 0, 'content': {'items': []}}).status_code, 409)
        repository.save_website_draft.assert_called_once()

    def test_public_feed_contains_only_published_content(self):
        auth, repository = Mock(), Mock()
        public_owner = uuid4()
        repository.published_website_section.return_value = (
            {'items': [{'name': 'Lemonade', 'category': 'Cocktails', 'visible': True}]},
            3, datetime(2026, 12, 10, tzinfo=timezone.utc),
        )
        app = Flask(__name__)
        app.register_blueprint(staff_api(auth, repository, public_owner_id=public_owner))
        response = app.test_client().get('/api/staff/public/website/menu')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json), {'section', 'version', 'content', 'published_at'})
        self.assertEqual(response.json['version'], 3)
        self.assertNotIn('draft', response.json)
        repository.published_website_section.assert_called_once_with(public_owner, 'menu')
        self.assertEqual(app.test_client().get('/api/staff/public/website/inquiries').status_code, 404)

    def test_public_group_inquiry_and_event_page(self):
        auth, repository = Mock(), Mock()
        public_owner = uuid4()
        app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        app.config['WEBSITE_ARTWORK'] = {'amber': ('Amber', None)}
        app.register_blueprint(staff_api(auth, repository, public_owner_id=public_owner))
        client = app.test_client()
        fields = dict(submission_id=str(uuid4()), name='Visitor', email='visitor@example.com',
                      visit_day='2027-01-20', guests=10, note='', website='')
        self.assertEqual(client.post('/api/staff/public/group-inquiries', json=fields).status_code, 503)
        with patch.dict('os.environ', {'TRUNKS_GROUP_INQUIRIES_ENABLED': '1'}):
            self.assertEqual(client.post('/api/staff/public/group-inquiries', json=fields).status_code, 201)
        repository.submit_group_inquiry.assert_called_once()
        self.assertEqual(client.get('/api/staff/owner/group-inquiries').status_code, 401)
        repository.published_website_section.return_value = None
        response = client.get('/api/staff/public/events/1')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Christmas', response.data)
        self.assertNotIn('X-Robots-Tag', response.headers)
        self.assertIn('public', response.headers['Cache-Control'])
        self.assertIn('DTSTART:', client.get('/api/staff/public/events/1/calendar.ics').text)


if __name__ == '__main__':
    unittest.main()

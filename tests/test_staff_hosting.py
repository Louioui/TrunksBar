"""A dedicated staff host serves the protected Supabase UI and its assets."""
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class StaffHostingTests(unittest.TestCase):
    def load(self, **settings):
        state = self.enterContext(tempfile.TemporaryDirectory(prefix='trunks-staff-host-'))
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(('TRUNKS_', 'SUPABASE_', 'PG'))}
        environment.update(TRUNKS_STATE=state, TRUNKS_PUBLIC_URL='https://staff.example.invalid',
            TRUNKS_ENV='test', TRUNKS_SUPABASE_API='1', TRUNKS_STAFF_ONLY='1',
            SUPABASE_URL='https://synthetic.example.invalid', SUPABASE_ANON_KEY='synthetic-key',
            TRUNKS_STAFF_DATABASE_URL='host=/tmp/unconnected-test dbname=postgres user=synthetic',
            TRUNKS_STAFF_PIN_LOOKUP_KEY='synthetic-lookup-key-at-least-32-bytes')
        environment.update(settings)
        with patch.dict(os.environ, environment, clear=True):
            spec = spec_from_file_location('_trunks_staff_host_test', ROOT / 'server.py')
            server = module_from_spec(spec); spec.loader.exec_module(server)
        return server.app.test_client()

    def test_staff_pages_assets_health_and_https_enforcement(self):
        client = self.load()
        response = client.get('/', base_url='https://localhost')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, '/api/staff/owner/console')
        for path in ('/api/staff/owner/console', '/api/staff/team/clock', '/style.css',
                     '/supabase-owner.css', '/supabase-owner.js', '/supabase-clock.js', '/assets/favicon.svg'):
            with client.get(path, base_url='https://localhost') as response:
                self.assertEqual(response.status_code, 200, path)
        self.assertEqual(client.get('/api/staff/team/clock', base_url='http://localhost').status_code, 403)
        self.assertEqual(client.get('/healthz').json, {'status': 'ok'})
        for path in ('/api/staff/owner/overview', '/api/staff/team/status', '/api/staff/owner/timecards'):
            response = client.get(path, base_url='https://localhost')
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers['Cache-Control'], 'private, no-store')

    def test_legacy_staff_and_customer_routes_are_absent_on_dedicated_host(self):
        client = self.load()
        for path in ('/staff', '/owner/team', '/team-clock', '/scan', '/menu', '/menu-data', '/events',
                     '/gallery', '/groups', '/sitemap.xml', '/team-clock.js', '/server.py', '/.env', '/backup.sql'):
            for method in ('GET', 'POST'):
                response = client.open(path, method=method, base_url='https://localhost')
                self.assertEqual(response.status_code, 404, (method, path))
                self.assertNotIn(b'Traceback', response.data)

    def test_staff_only_requires_api_and_default_customer_mode_stays_available(self):
        with self.assertRaisesRegex(RuntimeError, 'requires the Supabase staff API'):
            self.load(TRUNKS_SUPABASE_API='0')
        client = self.load(TRUNKS_STAFF_ONLY='0')
        self.assertEqual(client.get('/', base_url='https://localhost').status_code, 200)
        self.assertEqual(client.get('/menu', base_url='https://localhost').status_code, 200)

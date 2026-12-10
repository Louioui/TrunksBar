import fcntl
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4
from datetime import datetime, timezone

from flask import Flask

from staff_api import staff_api
from staff_reports import (list_weekly_export_jobs, read_weekly_archive, retry_weekly_csv,
                           run_scheduled_weekly_csv, WeeklyExportBusy, _write_private_text)
from test_staff_reports import timecard


class StaffExportStatusTests(TestCase):
    def setUp(self):
        self.owner, self.org = uuid4(), uuid4()
        self.repository = Mock()
        self.repository.active_owner_organization.return_value = self.org
        self.repository.owner_timecards.return_value = [timecard()]
        self.now = datetime(2026, 11, 3, 16, tzinfo=timezone.utc)
        self.first = '2026-10-26'

    def failed(self, directory):
        with patch.object(self.repository, 'owner_timecards', side_effect=RuntimeError('sensitive synthetic failure')):
            with self.assertRaises(RuntimeError):
                run_scheduled_weekly_csv(self.repository, self.owner, directory, now=self.now)

    def test_failed_export_is_retryable_and_completed_archive_is_verified_immutable(self):
        with TemporaryDirectory() as directory:
            self.failed(directory)
            job, = list_weekly_export_jobs(directory, self.org)
            self.assertEqual((job['status'], job['retryable'], job['attempts']), ('failed', True, 1))
            self.assertNotIn('sensitive', json.dumps(job))
            self.assertIsNone(job['sha256'])
            saved = retry_weekly_csv(self.repository, self.owner, directory, self.first)
            self.assertEqual((saved['status'], saved['attempts'], saved['retryable'], saved['row_count']),
                             ('completed', 2, False, 1))
            archive = Path(directory)/str(self.org)/saved['filename']
            original = archive.read_bytes()
            self.assertEqual(saved['sha256'], sha256(original).hexdigest())
            self.repository.owner_timecards.side_effect = AssertionError('Completed archive must not be regenerated')
            self.assertEqual(retry_weekly_csv(self.repository, self.owner, directory, self.first), saved)
            self.assertEqual(archive.read_bytes(), original)
            archive.write_bytes(b'corrupted saved file')
            with self.assertRaises(ValueError):
                retry_weekly_csv(self.repository, self.owner, directory, self.first)
            with self.assertRaises(ValueError):
                read_weekly_archive(directory, self.org, self.first)
            broken, = list_weekly_export_jobs(directory, self.org)
            self.assertEqual((broken['status'], broken['retryable']), ('failed', False))
            self.assertIn('backup', broken['message'])
            self.assertEqual(archive.read_bytes(), b'corrupted saved file')

    def test_pending_interruption_and_failed_completion_metadata_recover_existing_snapshot(self):
        for boundary in ('before_csv', 'before_completed_metadata'):
            with self.subTest(boundary=boundary), TemporaryDirectory() as directory:
                def interrupted(path, content):
                    if ((boundary == 'before_csv' and path.suffix == '.csv')
                            or (boundary == 'before_completed_metadata' and path.suffix == '.json'
                                and json.loads(content)['status'] == 'completed')):
                        # BaseException models abrupt termination: normal exception
                        # recovery intentionally cannot mark the interrupted job failed.
                        raise KeyboardInterrupt
                    return _write_private_text(path, content)
                with patch('staff_reports._write_private_text', side_effect=interrupted):
                    with self.assertRaises(KeyboardInterrupt):
                        run_scheduled_weekly_csv(self.repository, self.owner, directory, now=self.now)
                before, = list_weekly_export_jobs(directory, self.org)
                self.assertEqual((before['status'], before['retryable']), ('pending', True))
                with self.assertRaises(FileNotFoundError):
                    read_weekly_archive(directory, self.org, self.first)
                if boundary == 'before_completed_metadata':
                    self.repository.owner_timecards.side_effect = AssertionError('Published file must survive retry')
                after = retry_weekly_csv(self.repository, self.owner, directory, self.first)
                self.assertEqual(after['status'], 'completed')
                self.assertIsNone(run_scheduled_weekly_csv(self.repository, self.owner, directory, now=self.now))
                self.assertEqual(list_weekly_export_jobs(directory, self.org)[0]['sha256'], after['sha256'])
                self.repository.owner_timecards.side_effect = None

    def test_manual_and_scheduled_jobs_share_the_lock_and_reject_unknown_week(self):
        with TemporaryDirectory() as directory:
            self.failed(directory)
            with (Path(directory)/str(self.org)/'.weekly-export.lock').open('r+') as locked:
                fcntl.flock(locked, fcntl.LOCK_EX)
                with self.assertRaises(WeeklyExportBusy):
                    retry_weekly_csv(self.repository, self.owner, directory, self.first)
                self.assertIsNone(run_scheduled_weekly_csv(self.repository, self.owner, directory, now=self.now))
            with self.assertRaises(FileNotFoundError):
                retry_weekly_csv(self.repository, self.owner, directory, '2026-10-19')
            with self.assertRaises(ValueError):
                retry_weekly_csv(self.repository, self.owner, directory, '2026-10-27')

    def test_export_api_denies_public_employee_and_other_organization(self):
        auth = Mock()
        auth.resolve_owner.return_value = (self.owner, self.org)
        token = {'Authorization':'Bearer own_'+'a'*43}
        with TemporaryDirectory() as directory:
            self.failed(directory)
            app = Flask(__name__)
            app.register_blueprint(staff_api(auth, self.repository, weekly_archive_dir=directory))
            client = app.test_client()
            route = '/api/staff/owner/weekly-exports'
            for headers in ({}, {'Authorization':'Bearer '+'a'*43}):
                self.assertEqual(client.get(route, headers=headers).status_code, 401)
                self.assertEqual(client.post(route+'/'+self.first+'/retry', json={}, headers=headers).status_code, 401)
            response = client.get(route, headers=token)
            self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
            self.assertEqual(response.json['exports'][0]['status'], 'failed')
            auth.resolve_owner.return_value = (uuid4(), uuid4())
            self.repository.active_owner_organization.return_value = auth.resolve_owner.return_value[1]
            self.assertEqual(client.get(route, headers=token).json, {'exports':[]})
            self.assertEqual(client.post(route+'/'+self.first+'/retry', json={}, headers=token).status_code, 404)

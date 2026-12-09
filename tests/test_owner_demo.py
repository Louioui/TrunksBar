"""Check the private demo with a separate database and inherited launch settings."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]

CHECK_DEMO = r"""
from datetime import datetime, timedelta
import re
from unittest.mock import patch

import owner_demo
import server

client = owner_demo.app.test_client()
origin = 'https://demo.example.test'
viewer = ('trunks', 'Viewer-Isolation-Test')
headers = {'X-Forwarded-For': '192.0.2.42'}
def get(path, *, auth=viewer):
    return client.get(path, base_url=origin, auth=auth, headers=headers)
def submit(path, **fields):
    page = get(path)
    assert page.status_code == 200, f'Cannot use the authenticated demo form at {path}: {page.status_code}'
    fields['csrf'] = re.search(r'name="csrf" value="([^"]+)"', page.text)[1]
    if path == '/groups':
        fields['submission_id'] = re.search(r'name="submission_id" value="([^"]+)"', page.text)[1]
    return client.post(path, base_url=origin, auth=viewer, headers=headers, data=fields)

challenge = get('/menu', auth=None)
assert challenge.status_code == 401
assert 'Basic' in challenge.headers['WWW-Authenticate']
assert challenge.headers['Cache-Control'] == 'private, no-store'
assert get('/menu', auth=('trunks', 'Incorrect-Viewer-Password')).status_code == 401
assert get('/menu').status_code == 200
for source, target in [('/qr.png', '/'), ('/menu/qr.png', '/menu')]:
    make_qr = server.qrcode.make
    with patch.object(server.qrcode, 'make', wraps=make_qr) as generated:
        assert get(source).status_code == 200
        generated.assert_called_once_with(origin + target)

assert submit('/staff', action='login', password='61927083').status_code == 303
assert 'Owner preview.' in get('/staff').text
assert 'Tap sample card' in get('/team-clock').text
assert 'Tap sample keyfob' in get('/team-clock').text
assert submit('/owner/team', action='add', name='Demo Bard', role='Bartender', pin='682903').status_code == 303
assert 'Badge and sign-in access' not in get('/owner/team').text
assert 'Assign NFC card' not in get('/owner/team').text
for sample in ('DEMO-NFC-CARD', 'DEMO-NFC-KEYFOB'):
    assert submit('/owner/team', action='register-nfc', member=1, credential=sample).status_code == 303
    assert submit('/team-clock', action='login', credential=sample, credential_kind='NFC').status_code == 303
    assert 'Demo Bard' in get('/team-clock').text
    assert submit('/team-clock', action='signout').status_code == 303
assert 'Badge disabled' in submit('/team-clock', action='login', credential='DEMO-NFC-CARD').text
visit = (datetime.now(server.LA).date() + timedelta(days=2)).isoformat()
saved = submit('/groups', name='Owner Demo QA Guest', email='guest@example.test',
               day=visit, guests=8, note='Sample inquiry for the private demo.')
assert saved.status_code == 303
assert 'Owner Demo QA Guest' in get('/staff').text
with server.app.app_context():
    entry = server.rows('SELECT id,name,notification_due,notification_attempts FROM inquiries')[0]
    assert tuple(entry)[1:] == ('Owner Demo QA Guest', None, 0), 'Demo inquiry must stay off the email queue'
    # Simulate a demo inquiry queued before isolation was enforced.
    server.write('UPDATE inquiries SET notification_due=0 WHERE id=?', (entry['id'],))

server.app.config.pop('OWNER_DEMO')
with patch.object(server.smtplib, 'SMTP') as smtp:
    worker = server.app.test_cli_runner().invoke(args=['retry-inquiry-mail'])
    assert worker.exit_code == 0 and 'Staff email is not configured.' in worker.output
    smtp.assert_not_called()
"""


class OwnerDemoTest(unittest.TestCase):
    def test_proxied_demo_uses_its_own_qrs_and_keeps_inquiries_off_the_mail_queue(self):
        with tempfile.TemporaryDirectory(prefix='trunks-owner-demo-test-') as state:
            directory = Path(state)
            (directory / '.owner-demo').touch()
            (directory / 'viewer-password').write_text('Viewer-Isolation-Test')
            env = {
                **os.environ,
                'TRUNKS_STATE': state,
                'TRUNKS_OWNER_PIN': '61927083',
                'TRUNKS_PUBLIC_URL': 'https://demo.example.test',
                'TRUNKS_PREVIEW_QR_ORIGIN': 'https://elsewhere.example.test',
                'TRUNKS_TRUST_LOOPBACK_PROXY': '1',
                'TRUNKS_SMTP_HOST': '127.0.0.1',
                'TRUNKS_SMTP_PORT': '1',
                'TRUNKS_MAIL_FROM': 'sender@example.test',
                'TRUNKS_MAIL_TO': 'staff@example.test',
            }
            result = subprocess.run([sys.executable, '-c', CHECK_DEMO], cwd=ROOT, env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)

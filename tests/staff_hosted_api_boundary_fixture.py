"""Read-only Data API probes and local-scope Auth revocation on a test branch."""
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID

from psycopg.conninfo import make_conninfo

from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository


def check_hosted_api_boundary(private_folder):
    private = Path(private_folder)
    config = json.loads((private / 'config.json').read_text())
    branch = config['project_ref']
    assert branch == 'xytwjrxyeiluawwniqlt' and config['host'] == f'db.{branch}.supabase.co'
    evidence = Path(mkdtemp(prefix='trunks-hosted-api-boundary-'))
    print(f'Hosted API boundary evidence: {evidence}', flush=True)
    key = (private / 'publishable-key.txt').read_text().strip()
    origin = f'https://{branch}.supabase.co'
    owner = config['owners'][1]
    dsn = make_conninfo(host=config['host'], dbname='postgres', user=config['database_user'],
        password=config['database_password'], sslrootcert='/tmp/trunks-branch-ca.crt')
    repo = StaffRepository(dsn, pin_lookup_key=config['lookup_key'].encode())
    auth = SupabaseOwnerAuth(origin, key, repo)
    request = Request(origin + '/auth/v1/token?grant_type=password', method='POST',
        data=json.dumps({'email': owner['email'], 'password': owner['auth_password']}).encode(),
        headers={'apikey': key, 'Content-Type': 'application/json'})
    with urlopen(request, timeout=10) as response:
        assert response.status == 200
        provider = json.load(response)
    access = provider['access_token']
    assert auth._provider_user(access) == UUID(owner['id'])
    segment = access.split('.')[1]
    claims = json.loads(base64.urlsafe_b64decode(segment + '=' * (-len(segment) % 4)))
    assert claims['sub'] == owner['id']
    app_token = 'own_' + secrets.token_urlsafe(32)
    assert repo.create_owner_session(UUID(owner['id']), UUID(claims['session_id']), app_token,
                                     datetime.fromtimestamp(claims['exp'], timezone.utc))
    assert auth.resolve_owner(app_token) == (UUID(owner['id']), UUID(owner['organization_id']))
    checks = []
    for actor in ('anonymous', 'authenticated_owner'):
        for schema in ('public', 'trunks_staff'):
            for table in ('employees', 'timecards', 'tip_reports', 'employee_pin_credentials',
                          'owner_pin_credentials', 'owner_sessions'):
                headers = {'apikey': key, 'Accept-Profile': schema}
                if actor == 'authenticated_owner': headers['Authorization'] = 'Bearer ' + access
                request = Request(origin + '/rest/v1/' + table + '?select=*&limit=0', headers=headers)
                try:
                    with urlopen(request, timeout=10) as response:
                        status = response.status
                except HTTPError as error:
                    with error:
                        status = error.code
                        payload = json.load(error)
                    # The private schema is deliberately not a Data API schema;
                    # public table paths are absent. No row contents are read.
                    assert payload.get('code') in ('PGRST106', 'PGRST205', '42501'), (status, payload.get('code'))
                assert status in (401, 403, 404, 406), (actor, schema, table, status)
                checks.append({'actor': actor, 'schema': schema, 'table': table, 'status': status})
    request = Request(origin + '/auth/v1/logout?scope=local', method='POST', data=b'',
        headers={'apikey': key, 'Authorization': 'Bearer ' + access})
    with urlopen(request, timeout=10) as response:
        assert response.status in (200, 204)
    # JWT expiry and app revocation are different guarantees. The provider JWT
    # may remain cryptographically valid, but the linked app session must end.
    assert auth.resolve_owner(app_token) is None
    provider_user_after_logout = auth._provider_user(access)
    (evidence / 'result.json').write_text(json.dumps({'result': 'passed', 'checks': checks,
        'actual_provider_logout': True, 'linked_app_session_revoked': True,
        'provider_user_endpoint_still_accepts_jwt': provider_user_after_logout is not None,
        'scope': 'Actual isolated Supabase preview branch, six private tables, anonymous and authenticated-owner Data API requests; zero-row probes only, no production requests or private response rows read'}, indent=2))
    print(f'Passed {len(checks)} real Data API boundary checks and provider-to-app revocation.', flush=True)

import base64
from datetime import datetime, timedelta, timezone
import io
import json
import unittest
from unittest.mock import Mock
from uuid import uuid4

from staff_auth import OWNER_SESSION, OwnerAuthUnavailable, SupabaseOwnerAuth


def auth_token(owner, auth_session, expires):
    payload = base64.urlsafe_b64encode(json.dumps({
        "sub": str(owner), "session_id": str(auth_session), "exp": int(expires.timestamp()),
    }).encode()).decode().rstrip("=")
    return "fixture." + payload + ".signature"


class OwnerSessionsTests(unittest.TestCase):
    def setUp(self):
        self.owner = uuid4()
        self.provider_session = uuid4()
        self.expires = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=1)
        self.repo = Mock()
        self.auth = SupabaseOwnerAuth("https://synthetic.example", "test-publishable", self.repo)
        self.auth._opener = Mock()

    def provider_returns(self, provider_owner, verified_owner):
        provider = auth_token(provider_owner, self.provider_session, self.expires)
        self.auth._opener.open.side_effect = [
            io.BytesIO(json.dumps({"access_token": provider, "refresh_token": "server-only"}).encode()),
            io.BytesIO(json.dumps({"id": str(verified_owner)}).encode()),
        ]
        return provider

    def test_sign_in_issues_a_trunks_session_for_verified_identity(self):
        provider = self.provider_returns(self.owner, self.owner)
        self.repo.create_owner_session.return_value = True
        token = self.auth.sign_in("owner@example.invalid", "synthetic credentials")
        self.assertRegex(token, OWNER_SESSION)
        self.assertNotEqual(token, provider)
        self.repo.create_owner_session.assert_called_once_with(
            self.owner, self.provider_session, token, self.expires,
        )
        request = self.auth._opener.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer " + provider)
        self.assertIsNone(self.auth.resolve_owner(provider))
        self.repo.resolve_owner_session.assert_not_called()

    def test_inconsistent_provider_identity_fails_closed(self):
        self.provider_returns(self.owner, uuid4())
        with self.assertRaises(OwnerAuthUnavailable):
            self.auth.sign_in("owner@example.invalid", "synthetic credentials")
        self.repo.create_owner_session.assert_not_called()

    def test_non_member_cannot_create_a_session(self):
        self.provider_returns(self.owner, self.owner)
        self.repo.create_owner_session.return_value = False
        self.assertIsNone(self.auth.sign_in("owner@example.invalid", "synthetic credentials"))

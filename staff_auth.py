"""Authenticate owners with Supabase and issue revocable Trunks sessions."""

import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import re
import secrets
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from werkzeug.security import check_password_hash

OWNER_SESSION = re.compile(r"own_[A-Za-z0-9_-]{43}")
OWNER_PIN = re.compile(r"[0-9]{10,12}")


@dataclass(frozen=True)
class OwnerPinLogin:
    owner_id: UUID
    email: str = field(repr=False)
    password: str = field(repr=False)

    @classmethod
    def from_environment(cls, environment):
        names = ("TRUNKS_STAFF_OWNER_ID", "TRUNKS_STAFF_OWNER_EMAIL", "TRUNKS_STAFF_OWNER_AUTH_PASSWORD")
        values = tuple(environment.get(name) for name in names)
        if not any(values) and environment.get("TRUNKS_ENV") != "production":
            return None
        if not all(values):
            raise RuntimeError("Owner PIN sign-in requires " + ", ".join(names) + ".")
        owner_id, email, password = values
        try:
            owner_id = UUID(owner_id)
        except ValueError:
            raise RuntimeError("TRUNKS_STAFF_OWNER_ID must be the owner's Supabase Auth UUID.") from None
        if not re.fullmatch(r"[^\s@]+@[^\s@]+", email) or len(email) > 254:
            raise RuntimeError("TRUNKS_STAFF_OWNER_EMAIL must be a valid email address.")
        if not 24 <= len(password.encode("utf-8")) <= 72 or password.isdigit():
            raise RuntimeError("Provision a separate, randomly generated Supabase Auth password for the owner.")
        return cls(owner_id, email, password)


class OwnerAuthUnavailable(RuntimeError):
    """The identity provider could not verify this session."""


class OwnerAuthRateLimited(RuntimeError):
    """The identity provider is temporarily limiting sign-in requests."""


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SupabaseOwnerAuth:
    def __init__(self, project_url, publishable_key, repository, *, pin_login=None):
        origin = urlsplit(project_url)
        if (origin.scheme != "https" or not origin.hostname or origin.username
                or origin.password or origin.path not in ("", "/")
                or origin.query or origin.fragment or not publishable_key):
            raise ValueError("Configure an HTTPS Supabase project origin and publishable key.")
        self._user_url = project_url.rstrip("/") + "/auth/v1/user"
        self._token_url = project_url.rstrip("/") + "/auth/v1/token?grant_type=password"
        self._publishable_key = publishable_key
        self._repository = repository
        self._pin_login = pin_login
        self._opener = build_opener(_RejectRedirects())

    def sign_in(self, email: str, password: str) -> str | None:
        if self._pin_login is not None:
            return None
        return self._sign_in(email, password)

    def sign_in_with_pin(self, pin: str) -> str | None:
        configured = self._pin_login
        if configured is None or not OWNER_PIN.fullmatch(pin):
            return None
        credential = self._repository.reserve_owner_pin_attempt(configured.owner_id)
        if credential is None:
            raise OwnerAuthRateLimited
        pin_hash, pin_version = credential
        if not check_password_hash(pin_hash, pin):
            return None
        return self._sign_in(configured.email, configured.password, pin_version=pin_version)

    def _sign_in(self, email: str, password: str, *, pin_version=None) -> str | None:
        request = Request(
            self._token_url,
            data=json.dumps({"email": email, "password": password}).encode(),
            headers={"apikey": self._publishable_key, "Content-Type": "application/json"},
        )
        try:
            with self._opener.open(request, timeout=5) as response:
                token = json.loads(response.read(65536))["access_token"]
            if not isinstance(token, str):
                raise ValueError
        except HTTPError as error:
            error.close()
            if error.code in (400, 401, 403):
                return None
            if error.code == 429:
                raise OwnerAuthRateLimited from None
            raise OwnerAuthUnavailable("Owner sign-in is temporarily unavailable.") from None
        except (URLError, TimeoutError, ValueError, KeyError, TypeError):
            raise OwnerAuthUnavailable("Owner sign-in is temporarily unavailable.") from None
        owner_id = self._provider_user(token)
        if owner_id is None:
            return None
        if pin_version is not None and owner_id != self._pin_login.owner_id:
            return None
        # This token came directly from the configured HTTPS Auth endpoint and
        # was verified with /user. Only the session ID and expiry are retained.
        try:
            claims_segment = token.split(".")[1]
            payload = claims_segment + "=" * (-len(claims_segment) % 4)
            claims = json.loads(base64.b64decode(payload, altchars=b"-_", validate=True))
            auth_session_id = UUID(claims["session_id"])
            if UUID(claims["sub"]) != owner_id or type(claims["exp"]) is not int:
                raise ValueError
            expires_at = datetime.fromtimestamp(claims["exp"], timezone.utc)
        except (IndexError, KeyError, TypeError, ValueError, OverflowError, OSError, AttributeError):
            raise OwnerAuthUnavailable("Owner sign-in is temporarily unavailable.") from None
        app_token = "own_" + secrets.token_urlsafe(32)
        version = {"pin_version": pin_version} if pin_version is not None else {}
        if not self._repository.create_owner_session(owner_id, auth_session_id, app_token, expires_at, **version):
            return None
        return app_token

    def _provider_user(self, access_token: str) -> UUID | None:
        if not access_token or not access_token.isascii() or any(
            char.isspace() or not char.isprintable() for char in access_token
        ):
            return None
        request = Request(self._user_url, headers={
            "apikey": self._publishable_key,
            "Authorization": "Bearer " + access_token,
        })
        try:
            with self._opener.open(request, timeout=5) as response:
                return UUID(json.loads(response.read(65536))["id"])
        except HTTPError as error:
            error.close()
            if error.code in (401, 403):
                return None
            raise OwnerAuthUnavailable("Owner sign-in is temporarily unavailable.") from None
        except (URLError, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
            raise OwnerAuthUnavailable("Owner sign-in is temporarily unavailable.") from None

    def resolve_owner(self, token: str) -> tuple[UUID, UUID] | None:
        if not OWNER_SESSION.fullmatch(token):
            return None
        if self._pin_login is not None:
            return self._repository.resolve_owner_session(token, pin_owner_id=self._pin_login.owner_id)
        return self._repository.resolve_owner_session(token)

    def sign_out(self, token: str) -> None:
        if OWNER_SESSION.fullmatch(token):
            self._repository.revoke_owner_session(token)

"""Server-side calls to the private Trunks PostgreSQL schema."""

from decimal import Decimal
from datetime import datetime, timezone
import hashlib
import hmac
import json
import re
import secrets
from uuid import UUID

import psycopg
from psycopg.errors import ForeignKeyViolation, InvalidParameterValue, NoDataFound, RaiseException
from psycopg.rows import dict_row
from staff_reports import PACIFIC
from werkzeug.security import check_password_hash, generate_password_hash

SETUP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class EarningsReportUnconfirmed(RuntimeError):
    """The checkout returned a timecard before the earnings were saved."""


class DemoBadgeDisabled(RuntimeError):
    """The matched simulated badge cannot issue a Team Clock session."""


class NfcBadgeDisabled(RuntimeError):
    """The matched physical badge has been disabled."""


class NfcBadgeAlreadyAssigned(RuntimeError):
    """The physical badge belongs to another employee or was retired."""


class NfcBadgeRateLimited(RuntimeError):
    """Too many unrecognized scans from this kiosk."""


class ClockInSessionStale(RuntimeError):
    """A shift closed since this employee session began."""


class ReportedTipsChanged(RuntimeError):
    """The amount changed after the owner opened the correction form."""


class BreakInProgress(RuntimeError):
    """An employee must end their break before clocking out."""


class EmployeeAccessChanged(RuntimeError):
    """An owner submitted an outdated employee access form."""


class CoverageOfferUnavailable(RuntimeError):
    """The employee does not own an available coverage offer."""


class CoverageOfferChanged(RuntimeError):
    """The coverage offer is no longer eligible for withdrawal."""


class GroupInquiryRateLimited(RuntimeError):
    """The public inquiry intake has received too many requests."""


class GroupInquiryConflict(RuntimeError):
    """A submission ID was reused with different inquiry details."""


class StaffRepository:
    def __init__(self, database_url: str, *, require_tls: bool = True, pin_lookup_key: bytes):
        if not database_url:
            raise ValueError("A staff database connection string is required.")
        self._database_url = database_url
        if len(pin_lookup_key) < 32:
            raise ValueError("The staff PIN lookup key must contain at least 32 bytes.")
        self._pin_lookup_key = pin_lookup_key
        self._connection_options = {
            "connect_timeout": 5,
            "options": "-c statement_timeout=5000 -c lock_timeout=3000 -c idle_in_transaction_session_timeout=10000",
        }
        if require_tls:
            self._connection_options["sslmode"] = "verify-full"

    def _scalar(self, statement, parameters):
        # The connection context commits on success and rolls back on error.
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            with connection.cursor() as cursor:
                cursor.execute(statement, parameters)
                return cursor.fetchone()[0]

    def clock_in(self, employee_id: UUID, source: str, schedule_id: UUID | None = None) -> UUID:
        return self._scalar(
            "select trunks_staff.clock_in(%s::uuid, %s::text, %s::uuid)",
            (employee_id, source, schedule_id),
        )

    def clock_out(
        self, employee_id: UUID, timecard_id: UUID,
        pos_tips: Decimal | None = None, cash_tips: Decimal | None = None,
    ) -> UUID:
        return self._scalar(
            "select trunks_staff.clock_out(%s::uuid, %s::uuid, %s::numeric, %s::numeric)",
            (employee_id, timecard_id, pos_tips, cash_tips),
        )

    def clear_owner_updates(self, owner_id: UUID) -> int:
        return self._scalar(
            "select trunks_staff.clear_owner_updates(%s::uuid)", (owner_id,)
        )

    def active_owner_organization(self, owner_id: UUID) -> UUID | None:
        return self._scalar(
            """select (select organization_id from trunks_staff.owner_users
                       where id = %s::uuid and active)""",
            (owner_id,),
        )

    def reserve_owner_pin_attempt(self, owner_id: UUID):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            # One fixed window for the owner across all clients and app instances.
            return connection.execute(
                """update trunks_staff.owner_pin_credentials p
                   set attempts = case when window_started_at <= now() - interval '1 minute'
                                       then 1 else attempts + 1 end,
                       window_started_at = case when window_started_at <= now() - interval '1 minute'
                                                then now() else window_started_at end
                   where owner_id = %s
                     and (attempts < 8 or window_started_at <= now() - interval '1 minute')
                     and exists (select 1 from trunks_staff.owner_users o where o.id = p.owner_id and o.active)
                   returning pin_hash, pin_version""",
                (owner_id,),
            ).fetchone()

    def reset_owner_pin(self, owner_id: UUID, pin: str) -> bool:
        pin_hash = generate_password_hash(pin)
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            updated = connection.execute(
                """insert into trunks_staff.owner_pin_credentials (owner_id, pin_hash)
                   select id, %s from trunks_staff.owner_users where id = %s and active
                   on conflict (owner_id) do update set pin_hash = excluded.pin_hash,
                       pin_version = excluded.pin_version, window_started_at = now(), attempts = 0
                   returning owner_id""",
                (pin_hash, owner_id),
            ).fetchone()
            if updated is None:
                return False
            connection.execute("delete from trunks_staff.owner_sessions where owner_id = %s", (owner_id,))
            return True

    def create_owner_session(self, owner_id, auth_session_id, token, provider_expires_at, *, pin_version=None):
        token_hash = hashlib.sha256(token.encode("ascii")).digest()
        try:
            with psycopg.connect(self._database_url, **self._connection_options) as connection:
                version_column, version_value, version_parameter = "", "", ()
                if pin_version is not None:
                    # The PIN may have changed while the identity provider was responding.
                    current = connection.execute(
                        """select pin_version from trunks_staff.owner_pin_credentials
                           where owner_id = %s and pin_version = %s for share""",
                        (owner_id, pin_version),
                    ).fetchone()
                    if current is None:
                        return False
                    version_column, version_value, version_parameter = ", pin_version", ", %s", (pin_version,)
                connection.execute(
                    """delete from trunks_staff.owner_sessions
                       where owner_id = %s and expires_at <= now()""", (owner_id,),
                )
                issued = connection.execute(
                    f"""insert into trunks_staff.owner_sessions
                           (token_hash, owner_id, auth_session_id, expires_at{version_column})
                       select %s, id, %s, least(%s, now() + interval '30 minutes'){version_value}
                       from trunks_staff.owner_users
                       where id = %s and active and %s > now()
                       on conflict (auth_session_id) do nothing
                       returning owner_id""",
                    (token_hash, auth_session_id, provider_expires_at, *version_parameter, owner_id, provider_expires_at),
                ).fetchone()
        except ForeignKeyViolation:
            # The provider session or owner membership ended during sign-in.
            return False
        return issued is not None

    def resolve_owner_session(self, token, *, pin_owner_id=None):
        token_hash = hashlib.sha256(token.encode("ascii")).digest()
        pin_filter, pin_parameters = "", ()
        if pin_owner_id is not None:
            pin_filter = """and o.id = %s and exists (
                select 1 from trunks_staff.owner_pin_credentials p
                where p.owner_id = o.id and p.pin_version = s.pin_version)"""
            pin_parameters = (pin_owner_id,)
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            return connection.execute(
                f"""select o.id, o.organization_id
                   from trunks_staff.owner_sessions s join trunks_staff.owner_users o on o.id = s.owner_id
                   where s.token_hash = %s and s.expires_at > now() and o.active {pin_filter}""",
                (token_hash, *pin_parameters),
            ).fetchone()

    def revoke_owner_session(self, token):
        token_hash = hashlib.sha256(token.encode("ascii")).digest()
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            connection.execute(
                "delete from trunks_staff.owner_sessions where token_hash = %s", (token_hash,),
            )

    def assign_shift(self, owner_id, employee_id, shift_id, role, starts_at, ends_at):
        return self._scalar(
            "select trunks_staff.assign_shift(%s, %s, %s, %s, %s, %s)",
            (owner_id, employee_id, shift_id, role, starts_at, ends_at),
        )

    def change_shift(self, owner_id, shift_id, version, cancel, starts_at=None, ends_at=None):
        return self._scalar(
            "select trunks_staff.change_shift(%s,%s,%s,%s,%s,%s)",
            (owner_id, shift_id, version, cancel, starts_at, ends_at),
        )

    def create_employee(self, owner_id, code, name, role):
        return self._scalar(
            """with added as (
                   insert into trunks_staff.employees (organization_id, employee_code, full_name, role)
                   select organization_id, %s, %s, %s from trunks_staff.owner_users
                   where id = %s and active
                   returning id, organization_id
               ), logged as (
                   insert into trunks_staff.audit_events
                       (organization_id, actor_type, actor_owner_id, action, entity_type, entity_id)
                   select organization_id, 'owner', %s, 'employee_created', 'employee', id from added
               )
               select (select id from added)""",
            (code, name, role, owner_id, owner_id),
        )

    def website_section(self, owner_id, section):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            return connection.execute(
                """select w.draft,w.draft_version,w.published,w.published_version,w.published_at
                   from trunks_staff.website_sections w
                   join trunks_staff.owner_users o on o.organization_id=w.organization_id
                   where o.id=%s and o.active and w.section=%s""",
                (owner_id, section),
            ).fetchone()

    def published_website_section(self, owner_id, section):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            return connection.execute(
                """select w.published,w.published_version,w.published_at
                   from trunks_staff.website_sections w
                   join trunks_staff.owner_users o on o.organization_id=w.organization_id
                   where o.id=%s and o.active and w.section=%s
                         and w.published_version>0""",
                (owner_id, section),
            ).fetchone()

    def save_website_draft(self, owner_id, section, content, expected_version):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            organization = connection.execute(
                "select organization_id from trunks_staff.owner_users where id=%s and active",
                (owner_id,),
            ).fetchone()
            if not organization:
                return None
            organization = organization[0]
            connection.execute(
                """insert into trunks_staff.website_sections(organization_id,section)
                   values(%s,%s) on conflict do nothing""", (organization, section),
            )
            row = connection.execute(
                """update trunks_staff.website_sections set draft=%s::jsonb,
                       draft_version=draft_version+1
                   where organization_id=%s and section=%s and draft_version=%s
                   returning draft_version""",
                (json.dumps(content), organization, section, expected_version),
            ).fetchone()
            return row[0] if row else None

    def publish_website_draft(self, owner_id, section, expected_draft_version,
                              expected_published_version):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            row = connection.execute(
                """select w.organization_id,w.draft,w.draft_version,w.published_version
                   from trunks_staff.website_sections w
                   join trunks_staff.owner_users o on o.organization_id=w.organization_id
                   where o.id=%s and o.active and w.section=%s for update of w""",
                (owner_id, section),
            ).fetchone()
            if (not row or row[2] != expected_draft_version
                    or row[3] != expected_published_version):
                return None
            organization, content, _, version = row
            if not content:
                return None
            version += 1
            connection.execute(
                """update trunks_staff.website_sections set published=draft,
                       published_version=%s,published_by=%s,published_at=now()
                   where organization_id=%s and section=%s""",
                (version, owner_id, organization, section),
            )
            connection.execute(
                """insert into trunks_staff.website_publication_history
                   (organization_id,section,version,content,published_by)
                   values(%s,%s,%s,%s::jsonb,%s)""",
                (organization, section, version, json.dumps(content), owner_id),
            )
            return version

    def discard_website_draft(self, owner_id, section, expected_draft_version, initial):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            row = connection.execute(
                """update trunks_staff.website_sections w
                   set draft=case when w.published_version>0 then w.published else %s::jsonb end,
                       draft_version=w.draft_version+1
                   from trunks_staff.owner_users o
                   where o.id=%s and o.active and w.organization_id=o.organization_id
                     and w.section=%s and w.draft_version=%s
                   returning w.draft_version""",
                (json.dumps(initial), owner_id, section, expected_draft_version),
            ).fetchone()
            return row[0] if row else None

    def restore_website_publication(self, owner_id, section, expected_published_version):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            row = connection.execute(
                """select w.organization_id,w.published_version
                   from trunks_staff.website_sections w
                   join trunks_staff.owner_users o on o.organization_id=w.organization_id
                   where o.id=%s and o.active and w.section=%s for update of w""",
                (owner_id, section),
            ).fetchone()
            if not row or row[1] != expected_published_version or row[1] < 2:
                return None
            organization, version = row
            previous = connection.execute(
                """select content from trunks_staff.website_publication_history
                   where organization_id=%s and section=%s and version=%s""",
                (organization, section, version - 1),
            ).fetchone()
            if not previous:
                return None
            restored = connection.execute(
                """update trunks_staff.website_sections
                   set draft=%s::jsonb,draft_version=draft_version+1,
                       published=%s::jsonb,published_version=published_version+1,
                       published_by=%s,published_at=now()
                   where organization_id=%s and section=%s
                   returning draft_version,published_version""",
                (json.dumps(previous[0]), json.dumps(previous[0]), owner_id,
                 organization, section),
            ).fetchone()
            connection.execute(
                """insert into trunks_staff.website_publication_history
                   (organization_id,section,version,content,published_by)
                   values(%s,%s,%s,%s::jsonb,%s)""",
                (organization, section, restored[1], json.dumps(previous[0]), owner_id),
            )
            return restored

    def submit_group_inquiry(self, owner_id, inquiry, source_hash):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            organization = connection.execute(
                "select organization_id from trunks_staff.owner_users where id=%s and active",
                (owner_id,),
            ).fetchone()
            if not organization:
                return None
            organization = organization[0]
            existing = connection.execute(
                """select id,name,email,visit_day,guests,note
                   from trunks_staff.group_inquiries
                   where organization_id=%s and submission_id=%s""",
                (organization, inquiry['submission_id']),
            ).fetchone()
            if existing:
                if existing[1:] != (inquiry['name'], inquiry['email'], inquiry['visit_day'],
                                   inquiry['guests'], inquiry['note']):
                    raise GroupInquiryConflict()
                return existing[0]
            for fingerprint, limit in ((source_hash, 20), ('0' * 64, 200)):
                allowed = connection.execute(
                    """insert into trunks_staff.group_inquiry_rate_limits as r
                       (organization_id,source_hash,window_start,attempts)
                       values(%s,%s,date_trunc('hour',now()),1)
                       on conflict (organization_id,source_hash,window_start)
                       do update set attempts=r.attempts+1 where r.attempts<%s
                       returning attempts""",
                    (organization, fingerprint, limit),
                ).fetchone()
                if not allowed:
                    raise GroupInquiryRateLimited()
            return connection.execute(
                """insert into trunks_staff.group_inquiries
                   (organization_id,submission_id,name,email,visit_day,guests,note)
                   values(%s,%s,%s,%s,%s,%s,%s)
                   on conflict (organization_id,submission_id) do nothing
                   returning id""",
                (organization, inquiry['submission_id'], inquiry['name'], inquiry['email'],
                 inquiry['visit_day'], inquiry['guests'], inquiry['note']),
            ).fetchone()

    def owner_group_inquiries(self, owner_id):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            return connection.execute(
                """select i.id,i.name,i.email,i.visit_day,i.guests,i.note,
                          i.status,i.received_at,i.handled_at
                   from trunks_staff.group_inquiries i
                   join trunks_staff.owner_users o on o.organization_id=i.organization_id
                   where o.id=%s and o.active
                   order by (i.status='new') desc,i.received_at desc
                   limit 200""", (owner_id,),
            ).fetchall()

    def mark_group_inquiry_handled(self, owner_id, inquiry_id):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            return connection.execute(
                """update trunks_staff.group_inquiries i
                   set status='handled',handled_at=now(),handled_by=%s
                   from trunks_staff.owner_users o
                   where o.id=%s and o.active and i.organization_id=o.organization_id
                     and i.id=%s and i.status='new'
                   returning i.id""", (owner_id, owner_id, inquiry_id),
            ).fetchone()

    def deactivate_employee(self, owner_id: UUID, employee_id: UUID) -> bool:
        return self._scalar(
            """with target as (
                   select e.id, e.organization_id, e.active from trunks_staff.employees e
                   join trunks_staff.owner_users o using (organization_id)
                   where o.id = %s and o.active and e.id = %s for update of e
               ), deactivated as (
                   update trunks_staff.employees e set active = false from target
                   where e.id = target.id and target.active
                   returning e.id, e.organization_id
               ), revoked as (
                   delete from trunks_staff.employee_sessions
                   where employee_id in (select id from deactivated)
               ), logged as (
                   insert into trunks_staff.audit_events
                       (organization_id, actor_type, actor_owner_id, action, entity_type, entity_id)
                   select organization_id, 'owner', %s, 'employee_deactivated', 'employee', id
                   from deactivated
               )
               select exists (select 1 from target)""",
            (owner_id, employee_id, owner_id),
        )

    def _access_version(self, employee_id, pin_hash, setup_hash, setup_expires):
        payload = json.dumps([str(employee_id), pin_hash, setup_hash,
                              setup_expires.astimezone(timezone.utc).isoformat() if setup_expires else None],
                             separators=(",", ":")).encode()
        return hmac.digest(self._pin_lookup_key, b"trunks-employee-access-version:" + payload, "sha256").hex()

    def _check_access_version(self, connection, employee_id, expected_version):
        if expected_version is None:
            return  # Trusted administrator/internal calls may deliberately reset current access.
        state = connection.execute(
            "select pin_hash,setup_code_hash,setup_expires_at from trunks_staff.employee_pin_credentials where employee_id=%s",
            (employee_id,),
        ).fetchone() or (None, None, None)
        if not hmac.compare_digest(self._access_version(employee_id, *state), expected_version):
            raise EmployeeAccessChanged()

    def reset_employee_pin(self, owner_id: UUID, employee_id: UUID, pin: str, *, expected_version=None) -> bool:
        if not re.fullmatch(r"[0-9]{6,12}", pin):
            raise ValueError("Use a PIN with 6 to 12 digits.")
        verifier = generate_password_hash(pin)
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            # Keep the owner guard before employee locks, matching scheduling
            # operations. Notification FK key-share checks remain compatible.
            owner = connection.execute(
                """select organization_id from trunks_staff.owner_users
                   where id=%s and active for no key update""", (owner_id,),
            ).fetchone()
            if owner is None:
                return False
            target = connection.execute(
                """
                   select e.id, e.organization_id from trunks_staff.employees e
                   where e.organization_id = %s and e.id = %s and e.active
                   for update of e
                """, (owner[0], employee_id),
            ).fetchone()
            if target is None:
                return False
            # The employee lock serializes mutations; this fresh statement sees
            # any credential update committed while this request waited.
            self._check_access_version(connection, employee_id, expected_version)
            connection.execute(
                """insert into trunks_staff.employee_pin_credentials (employee_id, pin_hash, pin_lookup)
                   values (%s, %s, %s)
                   on conflict (employee_id) do update set pin_hash = excluded.pin_hash,
                       pin_lookup = excluded.pin_lookup, setup_code_hash = null,
                       setup_expires_at = null,
                       locked_until = null, failed_attempt_count = 0""",
                (employee_id, verifier, self._pin_lookup(pin)),
            )
            # A fresh statement sees sessions committed before the lock was acquired.
            connection.execute(
                "delete from trunks_staff.employee_sessions where employee_id = %s", (employee_id,),
            )
            connection.execute(
                """insert into trunks_staff.audit_events
                       (organization_id, actor_type, actor_owner_id, action, entity_type, entity_id)
                   values (%s, 'owner', %s, 'pin_reset', 'employee', %s)""",
                (target[1], owner_id, employee_id),
            )
            return True

    def _setup_lookup(self, code: str) -> str:
        return hmac.digest(self._pin_lookup_key, b"trunks-staff-setup:" + code.encode("ascii"), "sha256").hex()

    def issue_employee_setup(self, owner_id: UUID, employee_id: UUID, *, expected_version=None) -> str | None:
        code = "".join(secrets.choice(SETUP_ALPHABET) for _ in range(16))
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            owner = connection.execute(
                """select organization_id from trunks_staff.owner_users
                   where id=%s and active for no key update""", (owner_id,),
            ).fetchone()
            if owner is None:
                return None
            target = connection.execute(
                """select e.id, e.organization_id from trunks_staff.employees e
                   where e.id = %s and e.active and e.organization_id = %s for update of e
                """, (employee_id, owner[0]),
            ).fetchone()
            if target is None:
                return None
            self._check_access_version(connection, employee_id, expected_version)
            connection.execute(
                """insert into trunks_staff.employee_pin_credentials(employee_id, setup_code_hash, setup_expires_at)
                   values (%s, %s, clock_timestamp() + interval '24 hours')
                   on conflict (employee_id) do update set setup_code_hash = excluded.setup_code_hash,
                       setup_expires_at = excluded.setup_expires_at""", (employee_id, self._setup_lookup(code)),
            )
            connection.execute(
                """insert into trunks_staff.audit_events
                       (organization_id, actor_type, actor_owner_id, action, entity_type, entity_id)
                   values (%s,'owner',%s,'pin_setup_issued','employee',%s)""", (target[1], owner_id, employee_id),
            )
        return "-".join(code[offset:offset + 4] for offset in range(0, len(code), 4))

    def redeem_employee_setup(self, code: str, pin: str) -> bool:
        digest = self._setup_lookup(code)
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            target = connection.execute(
                """select e.id, e.organization_id from trunks_staff.employees e
                   join trunks_staff.employee_pin_credentials p on p.employee_id = e.id
                   where e.active and p.setup_code_hash = %s and p.setup_expires_at > clock_timestamp()
                   for update of e""", (digest,),
            ).fetchone()
            if target is None:
                return False
            consumed = connection.execute(
                """update trunks_staff.employee_pin_credentials set pin_hash = %s, pin_lookup = %s,
                       setup_code_hash = null, setup_expires_at = null, locked_until = null, failed_attempt_count = 0
                   where employee_id = %s and setup_code_hash = %s and setup_expires_at > clock_timestamp()""",
                (generate_password_hash(pin), self._pin_lookup(pin), target[0], digest),
            ).rowcount
            if not consumed:
                return False
            connection.execute("delete from trunks_staff.employee_sessions where employee_id = %s", (target[0],))
            connection.execute(
                """insert into trunks_staff.audit_events
                       (organization_id, actor_type, actor_employee_id, action, entity_type, entity_id)
                   values (%s, 'employee', %s, 'pin_setup_completed', 'employee', %s)""",
                (target[1], target[0], target[0]),
            )
            return True

    def _pin_lookup(self, pin: str) -> bytes:
        return hmac.digest(self._pin_lookup_key, b"trunks-staff-pin:" + pin.encode("ascii"), "sha256")

    def sign_in_with_pin(self, pin: str, *, client_address: str) -> str | None:
        if not re.fullmatch(r"[0-9]{6,12}", pin):
            return None
        lookup = self._pin_lookup(pin)
        client_key = hmac.digest(
            self._pin_lookup_key, b"trunks-pin-client:" + client_address.encode("ascii"), "sha256"
        )
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            # Serialize each client's check and failure count, even before a quota row exists.
            quota_lock = int.from_bytes(client_key[:8], "big", signed=True)
            connection.execute("select pg_advisory_xact_lock(%s::bigint)", (quota_lock,))
            throttled = connection.execute(
                """select exists (select 1 from trunks_staff.pin_attempt_windows
                   where client_key = %s and attempts >= 8
                     and window_started > statement_timestamp() - interval '1 minute')""", (client_key,),
            ).fetchone()[0]
            if throttled:
                return None
            employee = connection.execute(
                """select e.id from trunks_staff.employees e
                   join trunks_staff.employee_pin_credentials p on p.employee_id = e.id
                   where e.active and p.pin_lookup = %s for update of e""", (lookup,)
            ).fetchone()
            credential = None
            if employee is not None:
                credential = connection.execute(
                    """select pin_hash from trunks_staff.employee_pin_credentials
                       where employee_id = %s and pin_lookup = %s
                         and (locked_until is null or locked_until <= statement_timestamp())""",
                    (employee[0], lookup),
                ).fetchone()
            if not credential or not credential[0] or not check_password_hash(credential[0], pin):
                connection.execute(
                    """insert into trunks_staff.pin_attempt_windows as quota
                           (client_key, window_started, attempts)
                       values (%s, statement_timestamp(), 1)
                       on conflict (client_key) do update set
                           window_started = case when quota.window_started <= excluded.window_started - interval '1 minute'
                                                 then excluded.window_started else quota.window_started end,
                           attempts = case when quota.window_started <= excluded.window_started - interval '1 minute'
                                           then 1 else least(quota.attempts + 1, 8) end""", (client_key,),
                )
                return None
            token = secrets.token_urlsafe(32)
            connection.execute(
                """insert into trunks_staff.employee_sessions
                   (token_hash, employee_id, sign_in_source, expires_at)
                   values (%s, %s, 'PIN', now() + interval '30 minutes')""",
                (hashlib.sha256(token.encode("ascii")).digest(), employee[0]),
            )
            connection.execute(
                """insert into trunks_staff.audit_events (
                       organization_id, actor_type, actor_employee_id, action, entity_type, metadata
                   ) select organization_id, 'employee', id, 'employee_signed_in', 'employee_session',
                       jsonb_build_object('method', 'PIN') from trunks_staff.employees where id = %s""",
                (employee[0],),
            )
            return token

    def sign_in_with_demo_badge(self, kind: str, credential: str) -> str | None:
        source = "SIMULATED_" + kind
        digest = hmac.digest(
            self._pin_lookup_key, f"trunks-demo:{source}:{credential}".encode("ascii"), "sha256"
        ).hex()
        token = secrets.token_urlsafe(32)
        status = self._scalar(
            """with matched as (
                   select e.id, e.organization_id, c.id as credential_id, c.disabled_at
                   from trunks_staff.employee_credentials c
                   join trunks_staff.employees e on e.id = c.employee_id
                   where c.credential_type = %s and c.credential_token_hash = %s and e.active
                   for update of e, c
               ), issued as (
                   insert into trunks_staff.employee_sessions
                       (token_hash, employee_id, credential_id, sign_in_source, expires_at)
                   select %s, id, credential_id, %s, now() + interval '30 minutes'
                   from matched where disabled_at is null
                   returning employee_id, sign_in_source
               ), logged as (
                   insert into trunks_staff.audit_events (
                       organization_id, actor_type, actor_employee_id, action, entity_type, metadata
                   ) select m.organization_id, 'employee', i.employee_id, 'employee_signed_in',
                       'employee_session', jsonb_build_object('method', i.sign_in_source)
                   from issued i join matched m on m.id = i.employee_id
               )
               select case
                   when exists (select 1 from issued) then 'accepted'
                   when exists (select 1 from matched where disabled_at is not null) then 'disabled'
                   else 'unknown'
               end""",
            (source, digest, hashlib.sha256(token.encode("ascii")).digest(), source),
        )
        if status == "disabled":
            raise DemoBadgeDisabled
        return token if status == "accepted" else None

    def _nfc_lookup(self, credential: str) -> str:
        return hmac.digest(
            self._pin_lookup_key, b"trunks-physical-nfc:" + credential.encode("ascii"), "sha256"
        ).hex()

    def enroll_nfc_badge(self, owner_id: UUID, employee_id: UUID, kind: str, credential: str) -> str | None:
        """Replace one badge type atomically. A retired physical UID is never reassigned."""
        if kind not in ("NFC_CARD", "NFC_KEYFOB"):
            raise ValueError("Invalid NFC badge type")
        digest = self._nfc_lookup(credential)
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            employee = connection.execute(
                """select e.organization_id from trunks_staff.employees e
                   join trunks_staff.owner_users o on o.organization_id = e.organization_id
                   where o.id = %s and o.active and e.id = %s and e.active for update of e""",
                (owner_id, employee_id),
            ).fetchone()
            if employee is None:
                return None
            existing = connection.execute(
                """select employee_id, credential_type, disabled_at from trunks_staff.employee_credentials
                   where credential_token_hash = %s for update""", (digest,),
            ).fetchone()
            if existing is not None:
                if existing[0] != employee_id or existing[1] != kind or existing[2] is not None:
                    raise NfcBadgeAlreadyAssigned
                return "already_assigned"
            connection.execute(
                """update trunks_staff.employee_credentials set disabled_at = now()
                   where employee_id = %s and credential_type = %s and disabled_at is null""",
                (employee_id, kind),
            )
            connection.execute(
                """insert into trunks_staff.employee_credentials
                   (employee_id, credential_type, credential_token_hash) values (%s, %s, %s)""",
                (employee_id, kind, digest),
            )
            connection.execute(
                """insert into trunks_staff.audit_events
                   (organization_id, actor_type, actor_owner_id, action, entity_type, entity_id, metadata)
                   values (%s, 'owner', %s, 'nfc_badge_enrolled', 'employee', %s,
                           jsonb_build_object('kind', %s::text))""",
                (employee[0], owner_id, employee_id, kind),
            )
            return "enrolled"

    def disable_nfc_badge(self, owner_id: UUID, employee_id: UUID, kind: str) -> bool | None:
        if kind not in ("NFC_CARD", "NFC_KEYFOB"):
            raise ValueError("Invalid NFC badge type")
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            employee = connection.execute(
                """select e.organization_id from trunks_staff.employees e
                   join trunks_staff.owner_users o on o.organization_id = e.organization_id
                   where o.id = %s and o.active and e.id = %s for update of e""",
                (owner_id, employee_id),
            ).fetchone()
            if employee is None:
                return None
            changed = connection.execute(
                """update trunks_staff.employee_credentials set disabled_at = now()
                   where employee_id = %s and credential_type = %s and disabled_at is null""",
                (employee_id, kind),
            ).rowcount
            if changed:
                connection.execute(
                    """insert into trunks_staff.audit_events
                       (organization_id, actor_type, actor_owner_id, action, entity_type, entity_id, metadata)
                       values (%s, 'owner', %s, 'nfc_badge_disabled', 'employee', %s,
                               jsonb_build_object('kind', %s::text))""",
                    (employee[0], owner_id, employee_id, kind),
                )
            return bool(changed)

    def sign_in_with_nfc_badge(self, credential: str, *, client_address: str) -> str | None:
        digest = self._nfc_lookup(credential)
        client_key = hmac.digest(
            self._pin_lookup_key, b"trunks-nfc-client:" + client_address.encode("utf-8"), "sha256"
        )
        token = secrets.token_urlsafe(32)
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            connection.execute("select pg_advisory_xact_lock(%s::bigint)",
                               (int.from_bytes(client_key[:8], "big", signed=True),))
            attempts = connection.execute(
                """select attempts from trunks_staff.pin_attempt_windows
                   where client_key = %s and window_started > statement_timestamp() - interval '1 minute'""",
                (client_key,),
            ).fetchone()
            if attempts and attempts[0] >= 8:
                raise NfcBadgeRateLimited
            matched = connection.execute(
                """select e.id, e.organization_id, c.id, c.credential_type, c.disabled_at
                   from trunks_staff.employee_credentials c
                   join trunks_staff.employees e on e.id = c.employee_id
                   where c.credential_token_hash = %s and c.credential_type in ('NFC_CARD','NFC_KEYFOB')
                     and e.active for update of e, c""",
                (digest,),
            ).fetchone()
            if matched is None or matched[4] is not None:
                connection.execute(
                    """insert into trunks_staff.pin_attempt_windows as quota
                       (client_key, window_started, attempts) values (%s, statement_timestamp(), 1)
                       on conflict (client_key) do update set
                       window_started = case when quota.window_started <= excluded.window_started - interval '1 minute'
                                             then excluded.window_started else quota.window_started end,
                       attempts = case when quota.window_started <= excluded.window_started - interval '1 minute'
                                       then 1 else least(quota.attempts + 1, 8) end""", (client_key,),
                )
                if matched is not None:
                    # Raise after committing the failed-attempt counter.
                    disabled = True
                else:
                    disabled = False
            else:
                disabled = False
                connection.execute(
                    """insert into trunks_staff.employee_sessions
                       (token_hash, employee_id, credential_id, sign_in_source, expires_at)
                       values (%s, %s, %s, %s, now() + interval '30 minutes')""",
                    (hashlib.sha256(token.encode("ascii")).digest(), matched[0], matched[2], matched[3]),
                )
                connection.execute(
                    """insert into trunks_staff.audit_events
                       (organization_id, actor_type, actor_employee_id, action, entity_type, metadata)
                       values (%s, 'employee', %s, 'employee_signed_in', 'employee_session',
                               jsonb_build_object('method', %s::text))""",
                    (matched[1], matched[0], matched[3]),
                )
        if disabled:
            raise NfcBadgeDisabled
        return token if matched is not None else None

    def revoke_employee_session(self, token: str) -> None:
        token_hash = hashlib.sha256(token.encode("ascii")).digest()
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            connection.execute(
                "delete from trunks_staff.employee_sessions where token_hash = %s", (token_hash,)
            )

    def team_clock_status(self, token: str) -> dict | None:
        token_hash = hashlib.sha256(token.encode("ascii")).digest()
        with psycopg.connect(
            self._database_url, row_factory=dict_row, **self._connection_options
        ) as connection:
            return connection.execute(
                """select e.id as employee_id, e.full_name, e.employee_code, e.role, t.id as open_timecard_id,
                          t.clock_in_at, t.shift_role,
                          t.break_started_at, t.break_ended_at,
                          exists (
                              select 1 from trunks_staff.schedules shift
                              where shift.employee_id = e.id and shift.status = 'scheduled' and shift.role = e.role
                                and ((shift.starts_at <= now() and shift.ends_at > now())
                                  or (shift.starts_at at time zone 'America/Los_Angeles')::date =
                                     (now() at time zone 'America/Los_Angeles')::date)
                          ) as scheduled_for_punch,
                          (select jsonb_build_object('id', record.id, 'role', record.shift_role,
                                      'clock_in_at', record.clock_in_at, 'clock_out_at', record.clock_out_at)
                           from trunks_staff.timecards record
                           where record.employee_id = e.id and record.clock_out_at is not null
                             and record.shift_role in ('Bartender', 'Barback')
                             and not exists (select 1 from trunks_staff.tip_reports report
                                             where report.timecard_id = record.id)
                           order by record.clock_in_at, record.id limit 1) as pending_earnings,
                          array(
                              select jsonb_build_object('id', shift.id, 'role', shift.role,
                                  'starts_at', shift.starts_at, 'ends_at', shift.ends_at)
                              from trunks_staff.schedules shift
                              where shift.employee_id = e.id and shift.status = 'scheduled'
                                and shift.ends_at > now()
                              order by shift.starts_at, shift.id limit 30
                          ) as schedules,
                          array(
                              select jsonb_build_object('id', n.id, 'title', n.title,
                                  'message', n.message, 'created_at', n.created_at)
                              from trunks_staff.notifications n where n.employee_id = e.id
                                and n.dismissed_at is null
                              order by n.created_at desc, n.id limit 30
                          ) as notifications,
                          array(
                              select jsonb_build_object('id', c.id, 'status', c.status,
                                  'offered_by', sender.full_name, 'role', shift.role,
                                  'starts_at', shift.starts_at, 'ends_at', shift.ends_at)
                              from trunks_staff.coverage_requests c
                              join trunks_staff.schedules shift on shift.id = c.schedule_id
                              join trunks_staff.employees sender on sender.id = c.offered_by_employee_id
                              where c.offered_to_employee_id = e.id
                                and c.status in ('Offered', 'Accepted') and shift.status = 'scheduled'
                                and shift.starts_at > now()
                              order by shift.starts_at, c.id limit 30
                          ) as coverage,
                          array(
                              select jsonb_build_object('id', c.id, 'status', c.status,
                                  'offered_to', recipient.full_name, 'role', shift.role,
                                  'starts_at', shift.starts_at, 'ends_at', shift.ends_at,
                                  'expired', c.status in ('Offered','Accepted')
                                      and shift.starts_at <= clock_timestamp(),
                                  'withdrawn', c.response_note = 'withdrawn_by_sender',
                                  'can_withdraw', c.status in ('Offered','Accepted')
                                      and shift.status = 'scheduled' and shift.employee_id = e.id
                                      and shift.starts_at > now())
                              from trunks_staff.coverage_requests c
                              join trunks_staff.schedules shift
                                on shift.id = c.schedule_id and shift.organization_id = c.organization_id
                              join trunks_staff.employees recipient
                                on recipient.id = c.offered_to_employee_id and recipient.organization_id = c.organization_id
                              where c.offered_by_employee_id = e.id and c.organization_id = e.organization_id
                              order by c.offered_at desc, c.id limit 30
                          ) as outgoing_coverage,
                          array(
                              select jsonb_build_object('id', record.id, 'clock_in_at', record.clock_in_at,
                                  'clock_out_at', record.clock_out_at, 'role', record.shift_role,
                                  'break_started_at', record.break_started_at, 'break_ended_at', record.break_ended_at,
                                  'clocked_out_today', (record.clock_out_at at time zone 'America/Los_Angeles')::date =
                                                      (now() at time zone 'America/Los_Angeles')::date,
                                  'total_reported', report.total_reported::text)
                              from trunks_staff.timecards record
                              left join trunks_staff.tip_reports report on report.timecard_id = record.id
                              where record.employee_id = e.id
                              order by record.clock_in_at desc, record.id limit 15
                          ) as recent_timecards
                   from trunks_staff.employee_sessions s
                   join trunks_staff.employees e on e.id = s.employee_id
                   left join trunks_staff.timecards t
                       on t.employee_id = e.id and t.clock_out_at is null
                   where s.token_hash = %s and s.expires_at > clock_timestamp() and e.active""",
                (token_hash,),
            ).fetchone()

    def punch_with_session(self, token, *, timecard_id=None, pos_tips=None, cash_tips=None, barback_earnings=None,
                           break_action=None):
        token_hash = hashlib.sha256(token.encode("ascii")).digest()
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            employee = connection.execute(
                """select e.id, e.organization_id from trunks_staff.employees e
                   join trunks_staff.employee_sessions s on s.employee_id = e.id
                   where s.token_hash = %s and e.active for no key update of e""", (token_hash,)
            ).fetchone()
            if employee is None:
                return None
            session = connection.execute(
                """select sign_in_source, clock_in_receipt, created_at from trunks_staff.employee_sessions
                   where token_hash = %s and employee_id = %s and expires_at > clock_timestamp()
                   for update""",
                (token_hash, employee[0]),
            ).fetchone()
            if session is None:
                return None
            if break_action is not None:
                return self._record_break_punch(connection, employee, timecard_id, break_action)
            if timecard_id is None:
                if session[1] is not None:
                    return session[1]
                # Lock an open timecard against an owner correction before deciding whether
                # to reuse it or to start a new shift.
                open_timecard = connection.execute(
                    """select id from trunks_staff.timecards
                       where employee_id = %s and clock_out_at is null for update""", (employee[0],),
                ).fetchone()
                if open_timecard is not None:
                    receipt = open_timecard[0]
                else:
                    closed_since_sign_in = connection.execute(
                        """select exists (
                               select 1 from trunks_staff.timecards
                               where employee_id = %s and clock_out_at >= %s
                           ) or exists (
                               select 1 from trunks_staff.audit_events a join trunks_staff.timecards t
                                 on t.id = a.entity_id and t.organization_id = a.organization_id
                               where a.organization_id = %s and t.employee_id = %s
                                 and a.created_at >= %s and a.action = 'timecard_corrected'
                                 and a.entity_type = 'timecard' and a.metadata->'previous_out' = 'null'::jsonb
                           )""", (employee[0], session[2], employee[1], employee[0], session[2]),
                    ).fetchone()[0]
                    if closed_since_sign_in:
                        raise ClockInSessionStale
                    receipt = connection.execute(
                        "select trunks_staff.clock_in(%s, %s)", (employee[0], session[0]),
                    ).fetchone()[0]
                connection.execute(
                    "update trunks_staff.employee_sessions set clock_in_receipt = %s where token_hash = %s",
                    (receipt, token_hash),
                )
                return receipt
            active_break = connection.execute(
                """select 1 from trunks_staff.timecards where id = %s and employee_id = %s
                   and clock_out_at is null and break_started_at is not null and break_ended_at is null""",
                (timecard_id, employee[0]),
            ).fetchone()
            if active_break:
                raise BreakInProgress
            receipt = connection.execute(
                "select trunks_staff.clock_out(%s, %s, %s, %s, %s)",
                (employee[0], timecard_id, pos_tips, cash_tips, barback_earnings),
            ).fetchone()[0]
            if any(amount is not None for amount in (pos_tips, cash_tips, barback_earnings)):
                reported = connection.execute(
                    "select exists (select 1 from trunks_staff.tip_reports where timecard_id = %s)", (receipt,),
                ).fetchone()[0]
                if not reported:
                    raise EarningsReportUnconfirmed()
            return receipt

    @staticmethod
    def _record_break_punch(connection, employee, timecard_id, action):
        employee_id, organization = employee
        card = connection.execute(
            """select clock_out_at, break_started_at, break_ended_at from trunks_staff.timecards
               where id = %s and employee_id = %s and organization_id = %s for update""",
            (timecard_id, employee_id, organization),
        ).fetchone()
        if card is None:
            raise NoDataFound("timecard_unavailable")
        clock_out, started, ended = card
        if (started if action == "start" else ended) is not None:
            return timecard_id
        if clock_out is not None or (action == "end" and started is None):
            raise RaiseException("break_state_changed")
        if action == "start":
            connection.execute(
                """update trunks_staff.timecards set break_started_at = greatest(clock_timestamp(), clock_in_at)
                   where id = %s""", (timecard_id,),
            )
        else:
            connection.execute(
                """update trunks_staff.timecards set break_ended_at = greatest(clock_timestamp(),
                   break_started_at + interval '1 microsecond') where id = %s""", (timecard_id,),
            )
        connection.execute(
            """insert into trunks_staff.audit_events
                   (organization_id, actor_type, actor_employee_id, action, entity_type, entity_id)
               values (%s, 'employee', %s, %s, 'timecard', %s)""",
            (organization, employee_id, "break_started" if action == "start" else "break_ended", timecard_id),
        )
        return timecard_id

    def decide_coverage(self, owner_id: UUID, request_id: UUID, approve: bool) -> str:
        return self._scalar(
            "select trunks_staff.decide_coverage(%s, %s, %s)", (owner_id, request_id, approve)
        )

    def employee_coverage(self, token, request_id, *, shift_id=None, teammate_code=None, accept=None):
        token_hash = hashlib.sha256(token.encode("ascii")).digest()
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            employee = connection.execute(
                """select e.id from trunks_staff.employees e
                   join trunks_staff.employee_sessions s on s.employee_id = e.id
                   where s.token_hash = %s and e.active for no key update of e""",
                (token_hash,),
            ).fetchone()
            if employee is None or not connection.execute(
                """select 1 from trunks_staff.employee_sessions
                   where token_hash = %s and employee_id = %s and expires_at > clock_timestamp()
                   for share""", (token_hash, employee[0])
            ).fetchone():
                return None
            if shift_id is not None:
                receipt = connection.execute(
                    "select trunks_staff.offer_coverage(%s,%s,%s,%s)",
                    (employee[0], shift_id, teammate_code, request_id),
                ).fetchone()[0]
                current = connection.execute(
                    """select status from trunks_staff.coverage_requests
                       where id=%s and offered_by_employee_id=%s for update""",
                    (receipt, employee[0]),
                ).fetchone()
                if current is None or current[0] not in ("Offered", "Accepted"):
                    raise CoverageOfferChanged()
                return receipt
            return connection.execute(
                "select trunks_staff.respond_to_coverage(%s,%s,%s)", (employee[0], request_id, accept)
            ).fetchone()[0]

    def withdraw_coverage(self, token, request_id):
        token_hash=hashlib.sha256(token.encode("ascii")).digest()
        with psycopg.connect(self._database_url,row_factory=dict_row,**self._connection_options) as connection:
            identity=connection.execute(
                """select e.id,e.organization_id from trunks_staff.employees e
                   join trunks_staff.employee_sessions s on s.employee_id=e.id
                   where s.token_hash=%s and e.active and s.expires_at>clock_timestamp()""",
                (token_hash,),
            ).fetchone()
            if identity is None:
                return None
            # Owner operations lock their owner row before the schedule. Reserve
            # the notification FK key-share locks in that same order, before any
            # employee/schedule locks, so approval/reset cannot form a lock cycle.
            owners=connection.execute(
                """select id from trunks_staff.owner_users where organization_id=%s and active
                   order by id for key share""",(identity["organization_id"],),
            ).fetchall()
            employee=connection.execute(
                """select e.id,e.organization_id from trunks_staff.employees e
                   join trunks_staff.employee_sessions s on s.employee_id=e.id
                   where s.token_hash=%s and e.active for no key update of e""",(token_hash,),
            ).fetchone()
            if employee is None or employee!=identity:
                return None
            if not connection.execute(
                """select 1 from trunks_staff.employee_sessions where token_hash=%s and employee_id=%s
                   and expires_at>clock_timestamp() for share""",(token_hash,employee["id"]),
            ).fetchone():
                return None
            assignment=connection.execute(
                """select s.id from trunks_staff.schedules s
                   join trunks_staff.coverage_requests c
                     on c.schedule_id=s.id and c.organization_id=s.organization_id
                   where c.id=%s and c.offered_by_employee_id=%s and c.organization_id=%s
                   for update of s""",(request_id,employee["id"],employee["organization_id"]),
            ).fetchone()
            if assignment is None:
                raise CoverageOfferUnavailable()
            offer=connection.execute(
                """select status,response_note,offered_to_employee_id from trunks_staff.coverage_requests
                   where id=%s and offered_by_employee_id=%s and organization_id=%s for update""",
                (request_id,employee["id"],employee["organization_id"]),
            ).fetchone()
            if offer is None:
                raise CoverageOfferUnavailable()
            # A wait must not authorize a write after this session has expired.
            if not connection.execute(
                "select 1 from trunks_staff.employee_sessions where token_hash=%s and expires_at>clock_timestamp()",
                (token_hash,),
            ).fetchone():
                return None
            if offer["status"]=="Cancelled" and offer["response_note"]=="withdrawn_by_sender":
                return "Cancelled"
            if offer["status"] not in ("Offered","Accepted") or not connection.execute(
                """select 1 from trunks_staff.schedules where id=%s and organization_id=%s
                   and employee_id=%s and status='scheduled' and starts_at>clock_timestamp()""",
                (assignment["id"],employee["organization_id"],employee["id"]),
            ).fetchone():
                raise CoverageOfferChanged()
            connection.execute(
                """update trunks_staff.coverage_requests
                   set status='Cancelled',response_note='withdrawn_by_sender' where id=%s""",(request_id,),
            )
            connection.execute(
                """insert into trunks_staff.notifications
                   (organization_id,employee_id,type,title,message,related_schedule_id,related_coverage_request_id)
                   select %s,participant,'coverage_withdrawn','Coverage offer withdrawn',
                     'The offer was withdrawn. Open your schedule to check the current assignment.',%s,%s
                   from unnest(%s::uuid[]) as participant""",
                (employee["organization_id"],assignment["id"],request_id,
                 [employee["id"],offer["offered_to_employee_id"]]),
            )
            connection.execute(
                """insert into trunks_staff.notifications
                   (organization_id,recipient_owner_id,type,title,message,related_schedule_id,
                    related_coverage_request_id,is_recent_update)
                   select organization_id,id,'coverage_withdrawn','Coverage offer withdrawn',
                     'The employee withdrew a coverage offer. The shift assignment has not changed.',%s,%s,true
                   from trunks_staff.owner_users where organization_id=%s and active and id=any(%s::uuid[])""",
                (assignment["id"],request_id,employee["organization_id"],[owner["id"] for owner in owners]),
            )
            connection.execute(
                """insert into trunks_staff.audit_events
                   (organization_id,actor_type,actor_employee_id,action,entity_type,entity_id,metadata)
                   values (%s,'employee',%s,'coverage_withdrawn','coverage_request',%s,%s::jsonb)""",
                (employee["organization_id"],employee["id"],request_id,
                 json.dumps({"previous_status":offer["status"],"new_status":"Cancelled"})),
            )
            return "Cancelled"

    def owner_punch_status(self, owner_id: UUID, organization: UUID) -> dict | None:
        with psycopg.connect(
            self._database_url, row_factory=dict_row, **self._connection_options
        ) as connection:
            return connection.execute(
                """select statement_timestamp() as checked_at,
                          (select a.created_at from trunks_staff.audit_events a
                           where a.organization_id = o.organization_id and a.action = 'clock_in'
                             and a.actor_type = 'employee' and a.entity_type = 'timecard'
                           order by a.created_at desc, a.id limit 1) as last_clock_in,
                          (select a.created_at from trunks_staff.audit_events a
                           where a.organization_id = o.organization_id and a.action = 'clock_out'
                             and a.actor_type = 'employee' and a.entity_type = 'timecard'
                           order by a.created_at desc, a.id limit 1) as last_clock_out
                   from trunks_staff.owner_users o
                   where o.id = %s and o.organization_id = %s and o.active""",
                (owner_id, organization),
            ).fetchone()

    def owner_overview(self, owner_id: UUID) -> dict:
        with psycopg.connect(
            self._database_url, row_factory=dict_row, **self._connection_options
        ) as connection:
            employees = connection.execute(
                """select e.id, e.employee_code, e.full_name, e.role, e.active,
                          p.pin_hash, p.setup_code_hash, p.setup_expires_at
                   from trunks_staff.employees e
                   join trunks_staff.owner_users o using (organization_id)
                   left join trunks_staff.employee_pin_credentials p on p.employee_id = e.id
                   where o.id = %s and o.active
                   order by e.full_name, e.id""",
                (owner_id,),
            ).fetchall()
            for employee in employees:
                employee["access_version"] = self._access_version(
                    employee["id"], employee.pop("pin_hash"), employee.pop("setup_code_hash"), employee.pop("setup_expires_at"))
            updates = connection.execute(
                """select n.id, n.title, n.message, n.created_at
                   from trunks_staff.notifications n
                   join trunks_staff.owner_users o on o.id = n.recipient_owner_id
                     and o.organization_id = n.organization_id
                   where o.id = %s and o.active and n.is_recent_update
                     and n.dismissed_at is null
                   order by n.created_at desc, n.id limit 50""",
                (owner_id,),
            ).fetchall()
            coverage = connection.execute(
                """select c.id, c.status, s.role, s.starts_at <= clock_timestamp() as expired,
                          requester.full_name as offered_by, requester.employee_code as offered_by_code,
                          replacement.full_name as offered_to, replacement.employee_code as offered_to_code,
                          s.starts_at, s.ends_at
                   from trunks_staff.coverage_requests c
                   join trunks_staff.owner_users o using (organization_id)
                   join trunks_staff.schedules s on s.id = c.schedule_id
                   join trunks_staff.employees requester on requester.id = c.offered_by_employee_id
                   join trunks_staff.employees replacement on replacement.id = c.offered_to_employee_id
                   where o.id = %s and o.active and c.status in ('Offered', 'Accepted')
                   order by s.starts_at, c.id limit 50""",
                (owner_id,),
            ).fetchall()
            schedules = connection.execute(
                """select s.id, s.version, s.role, s.starts_at, s.ends_at, e.full_name
                   from trunks_staff.schedules s
                   join trunks_staff.owner_users o on o.organization_id = s.organization_id
                   join trunks_staff.employees e on e.id = s.employee_id
                   where o.id = %s and o.active and s.status = 'scheduled' and s.starts_at > now()
                   order by s.starts_at, s.id limit 100""", (owner_id,),
            ).fetchall()
            audit = connection.execute(
                """select a.id, a.actor_type, a.action, a.entity_type, a.created_at
                   from trunks_staff.audit_events a
                   join trunks_staff.owner_users o on o.organization_id = a.organization_id
                   where o.id = %s and o.active
                   order by a.created_at desc, a.id limit 50""", (owner_id,),
            ).fetchall()
        return {
            "employees": [employee for employee in employees if employee["active"]],
            "report_employees": employees,
            "updates": updates,
            "coverage": coverage,
            "schedules": schedules,
            "audit": audit,
        }

    @staticmethod
    def _validate_timecard(clock_in, clock_out, break_start, break_end):
        now = datetime.now(timezone.utc)
        if (clock_in > now or (clock_out is not None and not clock_in < clock_out <= now)
                or (break_start is not None and not clock_in <= break_start <= now)
                or (break_end is not None and (break_start is None or not break_start < break_end <= now))
                or (clock_out is not None and break_start is not None
                    and (break_end is None or break_end > clock_out))):
            raise InvalidParameterValue("invalid_shift_or_break")

    @staticmethod
    def _lock_owner(connection, owner_id):
        owner = connection.execute(
            "select organization_id from trunks_staff.owner_users where id = %s and active for no key update",
            (owner_id,),
        ).fetchone()
        if owner is None:
            raise NoDataFound("owner_unavailable")
        return owner[0]

    @staticmethod
    def _check_timecard_overlap(connection, employee, card_id, start, end):
        overlap = connection.execute(
            """select 1 from trunks_staff.timecards where employee_id = %s and id <> %s
               and (clock_out_at is null or clock_out_at > %s)
               and (%s::timestamptz is null or clock_in_at < %s) limit 1""",
            (employee, card_id, start, end, end),
        ).fetchone()
        if overlap:
            raise RaiseException("overlapping_timecard")

    @staticmethod
    def _audit_timecard_times(connection, organization, employee, owner, card, previous, revised, reason):
        labels = ("in", "out", "break_started_at", "break_ended_at")
        metadata = {"reason": reason}
        if previous is not None:
            metadata.update({f"previous_{key}": value.isoformat() if value is not None else None
                             for key, value in zip(labels, previous)})
        metadata.update({f"corrected_{key}": value.isoformat() if value is not None else None
                         for key, value in zip(labels, revised)})
        added = previous is None
        connection.execute(
            """insert into trunks_staff.notifications (organization_id, employee_id, type, title, message)
               values (%s, %s, 'timecard_corrected', %s, %s)""",
            (organization, employee, "Missed timecard added" if added else "Timecard corrected",
             "The owner added a timecard for a missed punch." if added
             else "The owner updated the punch or break times on your timecard."),
        )
        connection.execute(
            """insert into trunks_staff.audit_events
                   (organization_id, actor_type, actor_owner_id, action, entity_type, entity_id, metadata)
               values (%s, 'owner', %s, 'timecard_corrected', 'timecard', %s, %s::jsonb)""",
            (organization, owner, card, json.dumps(metadata)),
        )

    def add_missed_timecard(self, owner_id, employee_id, timecard_id, times, reason):
        self._validate_timecard(*times)
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            organization = self._lock_owner(connection, owner_id)
            employee = connection.execute(
                """select role, active from trunks_staff.employees where id = %s and organization_id = %s
                   for no key update""", (employee_id, organization),
            ).fetchone()
            if employee is None:
                raise NoDataFound("employee_unavailable")
            if times[1] is None and not employee[1]:
                raise InvalidParameterValue("inactive_employee_needs_closed_timecard")
            self._check_timecard_overlap(connection, employee_id, timecard_id, times[0], times[1])
            inserted = connection.execute(
                """insert into trunks_staff.timecards
                       (id, organization_id, employee_id, shift_role, source, clock_in_at, clock_out_at,
                        break_started_at, break_ended_at)
                   values (%s, %s, %s, %s, 'OWNER_CORRECTION', %s, %s, %s, %s)
                   on conflict (id) do nothing returning id""",
                (timecard_id, organization, employee_id, employee[0], *times),
            ).fetchone()
            if inserted:
                self._audit_timecard_times(connection, organization, employee_id, owner_id, timecard_id, None, times, reason)
            else:
                existing = connection.execute(
                    """select clock_in_at, clock_out_at, break_started_at, break_ended_at
                       from trunks_staff.timecards where id = %s and organization_id = %s and employee_id = %s
                         and source = 'OWNER_CORRECTION'""", (timecard_id, organization, employee_id),
                ).fetchone()
                if existing != times:
                    raise RaiseException("timecard_changed")
            return timecard_id

    def _correct_timecard_with_break(self, connection, owner_id, timecard_id, original, revised, reason):
        self._validate_timecard(*revised)
        organization = self._lock_owner(connection, owner_id)
        employee = connection.execute(
            """select e.id from trunks_staff.employees e join trunks_staff.timecards t
                 on t.employee_id = e.id and t.organization_id = e.organization_id
               where t.id = %s and t.organization_id = %s for no key update of e""",
            (timecard_id, organization),
        ).fetchone()
        if employee is None:
            raise NoDataFound("timecard_unavailable")
        current = connection.execute(
            """select clock_in_at, clock_out_at, break_started_at, break_ended_at
               from trunks_staff.timecards where id = %s and organization_id = %s for update""",
            (timecard_id, organization),
        ).fetchone()
        if current == revised:
            return False
        if current != original:
            raise RaiseException("timecard_changed")
        if current[1] is not None and revised[1] is None:
            raise InvalidParameterValue("cannot_reopen_timecard")
        if current[:2] != revised[:2]:
            self._check_timecard_overlap(connection, employee[0], timecard_id, revised[0], revised[1])
        connection.execute(
            """update trunks_staff.timecards set clock_in_at = %s, clock_out_at = %s, break_started_at = %s,
               break_ended_at = %s where id = %s and organization_id = %s""", (*revised, timecard_id, organization),
        )
        self._audit_timecard_times(connection, organization, employee[0], owner_id, timecard_id, current, revised, reason)
        return True

    def correct_timecard(self, owner_id, timecard_id, original_in, original_out, corrected_in, corrected_out, reason,
                         *, pos_tips=None, original_pos_tips=None, original_break=None, corrected_break=None):
        with psycopg.connect(self._database_url, **self._connection_options) as connection:
            if corrected_break is None:
                corrected = connection.execute(
                    "select trunks_staff.correct_timecard(%s,%s,%s,%s,%s,%s,%s)",
                    (owner_id, timecard_id, original_in, original_out, corrected_in, corrected_out, reason),
                ).fetchone()[0]
                times_changed = (original_in, original_out) != (corrected_in, corrected_out)
            else:
                corrected = timecard_id
                times_changed = self._correct_timecard_with_break(
                    connection, owner_id, timecard_id, (original_in, original_out, *original_break),
                    (corrected_in, corrected_out, *corrected_break), reason,
                )
            if pos_tips is None:
                return corrected
            card = connection.execute(
                """select t.organization_id, t.employee_id, t.shift_role, t.clock_in_at,
                          p.pos_tips, p.cash_tips, p.barback_earnings
                   from trunks_staff.timecards t
                   left join trunks_staff.tip_reports p on p.timecard_id = t.id
                   where t.id = %s""",
                (timecard_id,),
            ).fetchone()
            if card is None:
                return corrected
            org_id, employee_id, shift_role, clock_in_at, prev_pos, prev_cash, prev_barback = card
            if shift_role not in ("Bartender", "Barback"):
                raise ReportedTipsChanged
            previous = prev_barback if shift_role == "Barback" else prev_pos
            if previous == pos_tips:
                return corrected
            if previous != original_pos_tips:
                raise ReportedTipsChanged
            new_pos = pos_tips if shift_role == "Bartender" else 0
            new_barback = pos_tips if shift_role == "Barback" else None
            # Do not overwrite historical cash entries during a POS correction.
            new_cash = prev_cash or 0
            report_date = clock_in_at.astimezone(PACIFIC).date()
            connection.execute(
                """insert into trunks_staff.tip_reports
                       (organization_id, employee_id, timecard_id, report_date, pos_tips, cash_tips, barback_earnings)
                   values (%s, %s, %s, %s, %s, %s, %s)
                   on conflict (timecard_id) do update
                   set pos_tips = excluded.pos_tips,
                       barback_earnings = excluded.barback_earnings""",
                (org_id, employee_id, timecard_id, report_date, new_pos, new_cash, new_barback),
            )
            if not times_changed:
                connection.execute(
                    """insert into trunks_staff.notifications (organization_id, employee_id, type, title, message)
                       values (%s, %s, 'timecard_corrected', 'Timecard corrected',
                               'The owner updated the reported tips or earnings on your timecard.')""",
                    (org_id, employee_id),
                )
            connection.execute(
                """insert into trunks_staff.audit_events
                       (organization_id, actor_type, actor_owner_id, action, entity_type, entity_id, metadata)
                   values (%s, 'owner', %s, 'timecard_corrected', 'timecard', %s, %s::jsonb)""",
                (
                    org_id, owner_id, timecard_id,
                    json.dumps({
                        "previous_pos_tips": str(prev_pos) if prev_pos is not None else None,
                        "previous_cash_tips": str(prev_cash) if prev_cash is not None else None,
                        "previous_barback_earnings": str(prev_barback) if prev_barback is not None else None,
                        "corrected_pos_tips": str(new_pos),
                        "corrected_cash_tips": str(new_cash),
                        "corrected_barback_earnings": str(new_barback) if new_barback is not None else None,
                        "reason": reason.strip(),
                    }),
                ),
            )
        return corrected

    def owner_timecards(self, owner_id, starts_at, ends_at, employee_id=None, role=None, status=None,
                        *, expected_organization=None):
        with psycopg.connect(
            self._database_url, row_factory=dict_row, **self._connection_options
        ) as connection:
            if expected_organization is not None:
                # Keep the archive destination check and report query in the same snapshot.
                connection.execute("set transaction isolation level repeatable read read only")
                membership = connection.execute(
                    """select 1 from trunks_staff.owner_users
                       where id = %s and organization_id = %s and active""",
                    (owner_id, expected_organization),
                ).fetchone()
                if membership is None:
                    raise ValueError("The reporting owner no longer belongs to the archive organization.")
            return connection.execute(
                """select t.id, e.full_name, e.employee_code, t.shift_role, t.clock_in_at,
                          t.clock_out_at, t.scheduled_start_at, t.scheduled_end_at,
                          t.break_started_at, t.break_ended_at,
                          extract(epoch from t.break_ended_at - t.break_started_at)::bigint as break_seconds,
                          extract(epoch from t.clock_out_at - t.clock_in_at)::bigint as elapsed_seconds,
                          case when t.shift_role = 'Bartender' then p.pos_tips end as pos_tips,
                          case when t.shift_role = 'Bartender' then p.cash_tips end as cash_tips,
                          p.barback_earnings, p.total_reported,
                          exists (select 1 from trunks_staff.audit_events a
                                  where a.organization_id = t.organization_id and a.entity_id = t.id
                                    and a.entity_type = 'timecard' and a.action = 'timecard_corrected') as corrected
                   from trunks_staff.timecards t
                   join trunks_staff.owner_users o on o.organization_id = t.organization_id
                   join trunks_staff.employees e
                     on e.organization_id = t.organization_id and e.id = t.employee_id
                   left join trunks_staff.tip_reports p on p.timecard_id = t.id
                   where o.id = %s and o.active and t.clock_in_at >= %s and t.clock_in_at < %s
                     and (%s::uuid is null or e.id = %s)
                     and (%s::text is null or t.shift_role = %s)
                     and (%s::text is null or case
                           when exists (select 1 from trunks_staff.audit_events a
                                        where a.organization_id = t.organization_id and a.entity_id = t.id
                                          and a.entity_type = 'timecard' and a.action = 'timecard_corrected')
                               then 'corrected'
                           when t.clock_out_at is null then 'open'
                           else 'complete'
                         end = %s)
                   order by t.clock_in_at desc, t.id""",
                (owner_id, starts_at, ends_at, employee_id, employee_id, role, role, status, status),
            ).fetchall()

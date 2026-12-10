"""Real SQL and HTTP tests for pilot NFC enrollment and sign-in using fake UIDs."""

import secrets
from unittest.mock import Mock
from uuid import uuid4

import psycopg
from flask import Flask

from staff_api import staff_api
from staff_repository import StaffRepository


def check_live_nfc(dsn):
    key = secrets.token_bytes(32)
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False, pin_lookup_key=key)
    owner, other_owner = uuid4(), uuid4()
    with psycopg.connect(dsn) as connection:
        org = connection.execute("insert into trunks_staff.organizations(name) values ('NFC pilot') returning id").fetchone()[0]
        other_org = connection.execute("insert into trunks_staff.organizations(name) values ('Other pilot') returning id").fetchone()[0]
        connection.execute("insert into auth.users(id) values (%s), (%s)", (owner, other_owner))
        connection.execute(
            "insert into trunks_staff.owner_users(id, organization_id, display_name) values (%s,%s,'Pilot owner'),(%s,%s,'Other owner')",
            (owner, org, other_owner, other_org),
        )
    employee = repository.create_employee(owner, "TB-8101", "Synthetic card worker", "Security")
    another = repository.create_employee(other_owner, "TB-8102", "Other organization worker", "Security")
    auth = Mock()
    auth.resolve_owner.return_value = (owner, org)
    app = Flask(__name__)
    app.register_blueprint(staff_api(auth, repository))
    client = app.test_client()
    path = f"/api/staff/owner/technician/nfc/{employee}"
    owner_headers = {"Authorization": "Bearer own_" + "a" * 43}
    card = "ACR122U-04A1B2C3"
    replacement = "ACR122U-04A1B2C4"
    fob = "ACR122U-04A1B2C5"
    assert client.post(path, headers=owner_headers, json={"kind": "NFC_CARD", "credential": card}).status_code == 200
    assert client.post(path, headers=owner_headers, json={"kind": "NFC_CARD", "credential": card}).json["status"] == "already_assigned"
    assert client.post(path, json={"kind": "NFC_CARD", "credential": replacement}).status_code == 401
    assert client.post(f"/api/staff/owner/technician/nfc/{another}", headers=owner_headers,
                       json={"kind": "NFC_CARD", "credential": replacement}).status_code == 404
    assert client.post(path, headers=owner_headers, json={"kind": "NFC_KEYFOB", "credential": fob}).status_code == 200
    sign_in = "/api/staff/team/nfc-sign-in"
    card_token = client.post(sign_in, json={"credential": card}).json["token"]
    fob_token = client.post(sign_in, json={"credential": fob}).json["token"]
    assert repository.team_clock_status(card_token)["employee_code"] == "TB-8101"
    assert repository.team_clock_status(fob_token)["employee_code"] == "TB-8101"
    with psycopg.connect(dsn) as connection:
        rows = connection.execute(
            "select credential_type, credential_token_hash from trunks_staff.employee_credentials where employee_id=%s",
            (employee,),
        ).fetchall()
        assert len(rows) == 2 and all(card not in digest and fob not in digest for _, digest in rows)
    assert client.post(path, headers=owner_headers, json={"kind": "NFC_CARD", "credential": replacement}).json["status"] == "enrolled"
    assert repository.team_clock_status(card_token) is None
    assert repository.team_clock_status(fob_token) is not None
    assert client.post(sign_in, json={"credential": card}).status_code == 403
    assert client.post(sign_in, json={"credential": replacement}).status_code == 200
    assert client.post(path + "/disable", headers=owner_headers, json={"kind": "NFC_KEYFOB"}).json["status"] == "disabled"
    assert repository.team_clock_status(fob_token) is None
    assert client.post(sign_in, json={"credential": fob}).status_code == 403
    assert client.post(path + "/disable", headers=owner_headers, json={"kind": "NFC_KEYFOB"}).json["status"] == "already_disabled"
    assert client.post(path, headers=owner_headers, json={"kind": "NFC_KEYFOB", "credential": fob}).status_code == 409
    for index in range(8):
        result = client.post(sign_in, json={"credential": f"ACR122U-04B2C3{index:02X}"},
                             environ_overrides={"REMOTE_ADDR": "192.0.2.88"})
        assert result.status_code == 401, result.json
    assert client.post(sign_in, json={"credential": replacement},
                       environ_overrides={"REMOTE_ADDR": "192.0.2.88"}).status_code == 429
    assert client.post(sign_in, json={"credential": replacement},
                       environ_overrides={"REMOTE_ADDR": "192.0.2.89"}).status_code == 200
    with psycopg.connect(dsn) as connection:
        actions = connection.execute(
            "select action from trunks_staff.audit_events where actor_owner_id=%s and entity_id=%s",
            (owner, employee),
        ).fetchall()
        assert sum(action == "nfc_badge_enrolled" for (action,) in actions) == 3
        assert sum(action == "nfc_badge_disabled" for (action,) in actions) == 1
    print("Live NFC fixture: card, keyfob, replacement, revocation, isolation, throttle, audit passed.")

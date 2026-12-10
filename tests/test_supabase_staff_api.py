import unittest
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError
from uuid import uuid4

from flask import Flask
from psycopg.errors import ExclusionViolation, OperationalError, UniqueViolation, RaiseException

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import CoverageOfferChanged, CoverageOfferUnavailable, EmployeeAccessChanged
from staff_reports import run_scheduled_weekly_csv
from test_staff_reports import parse_csv, timecard


class SupabaseStaffApiTests(unittest.TestCase):
    def setUp(self):
        self.owner = uuid4()
        self.auth = Mock()
        self.auth.resolve_owner.return_value = (self.owner, uuid4())
        self.repository = Mock()
        app = Flask(__name__)
        app.register_blueprint(staff_api(self.auth, self.repository))
        self.client = app.test_client()
        self.token = "own_" + "a" * 43
        self.headers = {"Authorization": "Bearer " + self.token}

    def test_owner_sign_in_distinguishes_provider_rate_limit_from_an_outage(self):
        auth = SupabaseOwnerAuth("https://synthetic.example", "publishable", self.repository)
        auth._opener = Mock()
        auth._opener.open.side_effect = [
            HTTPError("https://synthetic.example", status, "provider details", {}, None)
            for status in (429, 503, 401)
        ]
        app = Flask(__name__)
        app.register_blueprint(staff_api(auth, self.repository))
        client = app.test_client()
        credentials = {"email": "owner@example.invalid", "password": "synthetic credentials"}
        route = "/api/staff/owner/sign-in"

        limited = client.post(route, json=credentials)
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.json, {"error": "Too many sign-in attempts. Wait a moment before trying again."})
        self.assertEqual(limited.headers["Cache-Control"], "private, no-store")
        self.assertEqual(client.post(route, json=credentials).status_code, 503)
        self.assertEqual(client.post(route, json=credentials).status_code, 401)
        self.repository.create_owner_session.assert_not_called()

    def test_missing_and_rejected_tokens_cannot_clear_updates(self):
        path = "/api/staff/owner/updates/clear"
        self.assertEqual(self.client.post(path).status_code, 401)
        self.auth.resolve_owner.return_value = None
        self.assertEqual(self.client.post(path, headers=self.headers).status_code, 401)
        self.repository.clear_owner_updates.assert_not_called()

    def test_coverage_response_requires_employee_session_and_boolean_choice(self):
        request_id = uuid4()
        route = f"/api/staff/team/coverage/{request_id}/response"
        for headers in ({}, self.headers):
            self.assertEqual(self.client.post(route, headers=headers, json={"accept": True}).status_code, 401)
        team_headers = {"Authorization": "Bearer " + "a" * 43}
        for value in (None, "true", 1, []):
            self.assertEqual(self.client.post(route, headers=team_headers, json={"accept": value}).status_code, 400)
        self.repository.employee_coverage.assert_not_called()
        self.repository.employee_coverage.return_value = None
        self.assertEqual(self.client.post(route, headers=team_headers, json={"accept": True}).status_code, 401)
        self.repository.employee_coverage.side_effect = RaiseException("private SQL detail")
        response = self.client.post(route, headers=team_headers, json={"accept": True})
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("private SQL detail", response.get_data(as_text=True))
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")

    def test_coverage_decision_rejects_employee_token_and_invalid_choices(self):
        route = f"/api/staff/owner/coverage/{uuid4()}/decision"
        self.assertEqual(self.client.post(route, headers={"Authorization": "Bearer " + "a" * 43},
                                          json={"approve": True}).status_code, 401)
        for value in (None, "true", 1, []):
            self.assertEqual(self.client.post(route, headers=self.headers, json={"approve": value}).status_code, 400)
        self.repository.decide_coverage.assert_not_called()
        self.repository.decide_coverage.side_effect = RaiseException("private SQL detail")
        response = self.client.post(route, headers=self.headers, json={"approve": True})
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("private SQL detail", response.get_data(as_text=True))
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")

    def test_employee_withdrawal_requires_session_and_explicit_confirmation(self):
        request_id=uuid4()
        route=f"/api/staff/team/coverage/{request_id}/withdraw"
        for headers in ({},self.headers):
            self.assertEqual(self.client.post(route,headers=headers,json={"withdraw":True}).status_code,401)
        headers={"Authorization":"Bearer "+"a"*43}
        for body in (None,{}, {"withdraw":False},{"withdraw":"true"},{"withdraw":1}):
            self.assertEqual(self.client.post(route,headers=headers,json=body).status_code,400)
        self.repository.withdraw_coverage.assert_not_called()
        self.repository.withdraw_coverage.return_value=None
        self.assertEqual(self.client.post(route,headers=headers,json={"withdraw":True}).status_code,401)
        self.repository.withdraw_coverage.return_value="Cancelled"
        response=self.client.post(route,headers=headers,json={"withdraw":True})
        self.assertEqual(response.json,{"request_id":str(request_id),"status":"Cancelled"})
        self.assertEqual(response.headers["Cache-Control"],"private, no-store")

    def test_employee_withdrawal_reports_unavailable_conflicting_and_unconfirmed_results_safely(self):
        route=f"/api/staff/team/coverage/{uuid4()}/withdraw"
        headers={"Authorization":"Bearer "+"a"*43}
        for failure,status in ((CoverageOfferUnavailable(),404),(CoverageOfferChanged(),409),
                               (OperationalError('private database details'),503)):
            self.repository.withdraw_coverage.side_effect=failure
            response=self.client.post(route,headers=headers,json={"withdraw":True})
            self.assertEqual(response.status_code,status)
            self.assertNotIn('private database details',response.get_data(as_text=True))
            self.assertEqual(response.headers['Cache-Control'],'private, no-store')
        self.repository.withdraw_coverage.side_effect=None
        self.repository.withdraw_coverage.return_value='Accepted'
        self.assertEqual(self.client.post(route,headers=headers,json={"withdraw":True}).status_code,503)
        self.repository.employee_coverage.side_effect=CoverageOfferChanged()
        response=self.client.post('/api/staff/team/coverage',headers=headers,
            json={'request_id':str(uuid4()),'shift_id':str(uuid4()),'teammate_code':'TB-9001'})
        self.assertEqual(response.status_code,409)
        self.assertEqual(response.json['code'],'coverage_offer_closed')

    def test_owner_report_ignores_non_owner_session_formats(self):
        route = "/api/staff/owner/timecards?include_csv=1"
        for wrong in ("a" * 43, "provider.access.token"):
            self.assertEqual(self.client.get(route, headers={"Authorization": "Bearer " + wrong}).status_code, 401)
        self.auth.resolve_owner.assert_not_called()
        self.repository.owner_timecards.assert_not_called()

    def test_owner_logout_uses_server_and_is_not_cached(self):
        route = "/api/staff/owner/sign-out"
        self.assertEqual(self.client.post(route).status_code, 401)
        self.auth.sign_out.assert_not_called()
        response = self.client.post(route, headers=self.headers)
        self.assertEqual(response.get_json(), {"signed_out": True})
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.auth.sign_out.assert_called_once_with(self.token)

    def test_weekly_archive_is_private_and_bound_to_the_signed_in_organization(self):
        organization, other_org = uuid4(), uuid4()
        self.auth.resolve_owner.return_value = (self.owner, organization)
        self.repository.active_owner_organization.return_value = organization
        self.repository.owner_timecards.return_value = [timecard(full_name="Archive test employee")]
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "reports"
            run_scheduled_weekly_csv(self.repository, self.owner, folder,
                                     now=datetime(2026, 11, 3, 16, tzinfo=timezone.utc))
            app = Flask(__name__)
            app.register_blueprint(staff_api(self.auth, self.repository, weekly_archive_dir=folder))
            client = app.test_client()
            path = "/api/staff/owner/weekly-csv"
            self.assertEqual(client.get(path, query_string={"organization": organization}).status_code, 401)
            response = client.get(path, headers=self.headers)
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")
            archive, = response.get_json()["archives"]
            self.assertEqual((archive["from"], archive["through"]), ("2026-10-26", "2026-11-01"))
            self.assertEqual(datetime.fromisoformat(archive["saved_at"]).tzinfo, timezone.utc)
            csv = client.get(path + "/2026-10-26", headers=self.headers).get_json()["csv"]
            self.assertEqual(parse_csv(csv)[0]["Employee"], "Archive test employee")
            self.assertEqual(client.get(path + "/2026-10-27", headers=self.headers).status_code, 404)
            self.auth.resolve_owner.return_value = (uuid4(), other_org)
            self.assertEqual(client.get(path, headers=self.headers).get_json(), {"archives": []})
            self.assertEqual(client.get(path + "/2026-10-26", headers=self.headers,
                                        query_string={"organization": organization}).status_code, 404)

    def test_support_status_is_private_and_reports_only_verified_organization_data(self):
        organization, other_org = uuid4(), uuid4()
        self.auth.resolve_owner.return_value = (self.owner, organization)
        self.repository.active_owner_organization.return_value = organization
        self.repository.owner_timecards.return_value = [timecard()]
        now = datetime(2026, 11, 3, 16, tzinfo=timezone.utc)
        self.repository.owner_punch_status.return_value = {
            "checked_at": now, "last_clock_in": now, "last_clock_out": None, "employee_id": uuid4(),
        }
        route = "/api/staff/owner/support-status"
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "reports"
            saved, _ = run_scheduled_weekly_csv(self.repository, self.owner, folder, now=now)
            app = Flask(__name__)
            app.register_blueprint(staff_api(self.auth, self.repository, weekly_archive_dir=folder))
            client = app.test_client()
            for headers in ({}, {"Authorization": "Bearer " + "a" * 43}):
                self.assertEqual(client.get(route, headers=headers).status_code, 401)
            self.repository.owner_punch_status.assert_not_called()
            result = client.get(route, headers=self.headers, query_string={"organization": other_org})
            self.assertEqual(result.headers["Cache-Control"], "private, no-store")
            self.assertEqual(result.get_json(), {
                "checked_at": now.isoformat(), "last_clock_in": now.isoformat(), "last_clock_out": None,
                "weekly_csv": {"state": "ready", "from": "2026-10-26", "through": "2026-11-01",
                               "saved_at": datetime.fromtimestamp(saved.stat().st_mtime, timezone.utc).isoformat()},
            })
            self.repository.owner_punch_status.assert_called_once_with(self.owner, organization)

            saved.chmod(0o644)
            partial = client.get(route, headers=self.headers)
            self.assertEqual(partial.get_json()["weekly_csv"], {"state": "unavailable"})
            self.assertEqual(partial.get_json()["last_clock_in"], now.isoformat())
            self.auth.resolve_owner.return_value = (self.owner, other_org)
            self.assertEqual(client.get(route, headers=self.headers).get_json()["weekly_csv"], {"state": "empty"})

    def test_support_status_failure_has_a_safe_log_reference(self):
        route = "/api/staff/owner/support-status"
        self.repository.owner_punch_status.side_effect = OperationalError("synthetic private diagnostic")
        with self.assertLogs(level="WARNING") as log:
            response = self.client.get(route, headers=self.headers)
        self.assertEqual(response.status_code, 503)
        reference = response.headers["X-Request-ID"]
        payload = json.loads(log.records[0].getMessage())
        self.assertEqual(payload, {
            "event": "staff_request_failed", "request_id": reference,
            "endpoint": "supabase_staff.owner_support_status", "status": 503,
        })
        self.assertEqual(response.get_json(), {"error": "The staff database could not be verified. Try again shortly."})
        self.repository.owner_punch_status.side_effect = None
        self.repository.owner_punch_status.return_value = None
        self.assertEqual(self.client.get(route, headers=self.headers).status_code, 401)

    def test_overview_uses_verified_owner_and_is_not_cached(self):
        self.repository.owner_overview.return_value = {"employees": [], "updates": []}
        response = self.client.get(
            "/api/staff/owner/overview", query_string={"owner_id": uuid4()},
            headers=self.headers,
        )
        self.assertEqual(response.get_json(), {"employees": [], "updates": [], "owner": {
            'id': str(self.owner), 'organization_id': str(self.auth.resolve_owner.return_value[1]),
        }})
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.repository.owner_overview.assert_called_once_with(self.owner)

    def test_report_and_csv_share_a_private_snapshot(self):
        path = "/api/staff/owner/timecards?include_csv=1&from=2026-11-01&through=2026-11-01&role=Bartender"
        self.repository.owner_timecards.return_value = [timecard()]
        self.assertEqual(self.client.get(path).status_code, 401)
        self.repository.owner_timecards.assert_not_called()
        response = self.client.get(path, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        data = response.get_json()
        row, = parse_csv(data["csv"])
        self.assertEqual(row["POS tips"], data["timecards"][0]["pos_tips"])
        self.assertEqual(data["filename"], "trunks-bar-team-record-2026-11-01-to-2026-11-01")
        self.assertEqual(self.repository.owner_timecards.call_args.args[0], self.owner)
        self.assertEqual(self.repository.owner_timecards.call_args.args[4], "Bartender")
        self.repository.owner_timecards.return_value = []
        self.assertIsNone(self.client.get(path, headers=self.headers).get_json()["csv"])

    def test_shift_validation_and_overlap(self):
        path = "/api/staff/owner/schedules"
        shift_id = uuid4()
        payload = {
            "employee_id": str(uuid4()),
            "shift_id": str(shift_id),
            "role": "Security",
            "starts_at": "2026-12-10T22:00:00-08:00",
            "ends_at": "2026-12-11T02:00:00-08:00",
        }
        invalid = dict(payload, ends_at="2026-12-11T02:00:00")
        self.assertEqual(self.client.post(path, headers=self.headers, json=invalid).status_code, 400)
        self.repository.assign_shift.assert_not_called()
        self.repository.assign_shift.return_value = shift_id
        response = self.client.post(path, headers=self.headers, json=payload)
        self.assertEqual(response.get_json(), {"shift_id": str(shift_id)})
        self.assertEqual(self.repository.assign_shift.call_args.args[0], self.owner)
        self.repository.assign_shift.side_effect = ExclusionViolation()
        self.assertEqual(self.client.post(path, headers=self.headers, json=payload).status_code, 409)

    def test_pin_reset_uses_owner_and_does_not_return_pin(self):
        employee = uuid4()
        version = "f" * 64
        payload = {"pin": "012345", "access_version": version}
        path = f"/api/staff/owner/employees/{employee}/pin"
        self.assertEqual(self.client.post(path, json={"pin": "012345"}).status_code, 401)
        self.assertEqual(
            self.client.post(path, headers=self.headers, json={"pin": 123456}).status_code, 400
        )
        self.repository.reset_employee_pin.assert_not_called()
        self.assertEqual(self.client.post(path, headers=self.headers, json={"pin": "012345"}).status_code, 400)
        self.repository.reset_employee_pin.return_value = True
        response = self.client.post(path, headers=self.headers, json=payload)
        self.assertEqual(response.get_json(), {"updated": True})
        self.repository.reset_employee_pin.assert_called_once_with(self.owner, employee, "012345", expected_version=version)
        self.repository.reset_employee_pin.return_value = False
        self.assertEqual(
            self.client.post(path, headers=self.headers, json=payload).status_code, 404
        )
        self.repository.reset_employee_pin.side_effect = UniqueViolation()
        self.assertEqual(self.client.post(path, headers=self.headers, json=payload).status_code, 409)
        self.repository.reset_employee_pin.side_effect = EmployeeAccessChanged()
        response = self.client.post(path, headers=self.headers, json=payload)
        self.assertEqual(response.status_code, 409)
        self.assertIn("Refresh overview", response.json["error"])

    def test_setup_code_is_private_and_redeeming_needs_confirmed_pin(self):
        employee = uuid4()
        issue = f"/api/staff/owner/employees/{employee}/setup-code"
        redeem = "/api/staff/team/setup"
        code = "ABCD-EFGH-JKLM-NPQR"
        version = "f" * 64
        self.assertEqual(self.client.post(issue).status_code, 401)
        self.repository.issue_employee_setup.assert_not_called()
        self.assertEqual(self.client.post(issue, headers=self.headers, json={}).status_code, 400)
        self.repository.issue_employee_setup.return_value = code
        response = self.client.post(issue, headers=self.headers, json={"access_version": version})
        self.assertEqual(response.json, {"setup_code": code})
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.repository.issue_employee_setup.assert_called_once_with(self.owner, employee, expected_version=version)
        self.repository.issue_employee_setup.side_effect = EmployeeAccessChanged()
        self.assertEqual(self.client.post(issue, headers=self.headers, json={"access_version": version}).status_code, 409)
        payload = {"setup_code": code.lower(), "pin": "012345", "confirm": "012345"}
        self.assertEqual(self.client.post(redeem, json={**payload, "confirm": "654321"}).status_code, 400)
        self.repository.redeem_employee_setup.assert_not_called()
        self.repository.redeem_employee_setup.return_value = True
        self.assertEqual(self.client.post(redeem, json=payload).json, {"updated": True})
        self.repository.redeem_employee_setup.assert_called_once_with(code.replace("-", ""), "012345")
        self.repository.redeem_employee_setup.return_value = False
        self.assertEqual(self.client.post(redeem, json=payload).status_code, 401)
        self.repository.redeem_employee_setup.side_effect = UniqueViolation()
        self.assertEqual(self.client.post(redeem, json=payload).status_code, 409)

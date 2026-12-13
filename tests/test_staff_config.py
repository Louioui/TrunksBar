import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from staff_config import PILOT_PROJECT_REF, validate_staff_configuration


PRODUCTION_REF = "abcdefghijabcdefghij"
ROOT = Path(__file__).resolve().parents[1]


def hosted_settings(project):
    return {
        "SUPABASE_URL": f"https://{project}.supabase.co",
        "TRUNKS_STAFF_DATABASE_URL": f"host=db.{project}.supabase.co dbname=postgres user=staff_backend",
    }


class StaffConfigurationTests(unittest.TestCase):
    def test_isolated_hosted_branch_requires_explicit_matching_loopback_test_target(self):
        settings = {**hosted_settings(PRODUCTION_REF), "TRUNKS_ENV": "test",
                    "TRUNKS_STAFF_PROJECT_REF": PRODUCTION_REF,
                    "TRUNKS_STAFF_TEST_BRANCH_REF": PRODUCTION_REF,
                    "TRUNKS_PUBLIC_URL": "https://127.0.0.1"}
        self.assertFalse(validate_staff_configuration(settings))
        self.assertTrue(validate_staff_configuration({**settings, "TRUNKS_ENABLE_SIMULATED_BADGES": "1"}))
        for change in ({"TRUNKS_STAFF_PROJECT_REF": ""},
                       {"TRUNKS_STAFF_TEST_BRANCH_REF": PILOT_PROJECT_REF},
                       {"TRUNKS_STAFF_TEST_BRANCH_REF": "not-a-project"},
                       {"SUPABASE_URL": hosted_settings(PILOT_PROJECT_REF)["SUPABASE_URL"]}):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                validate_staff_configuration({**settings, **change})

    def test_branch_opt_in_cannot_be_used_by_other_modes_or_public_hosts(self):
        settings = {**hosted_settings(PRODUCTION_REF), "TRUNKS_ENV": "test",
                    "TRUNKS_STAFF_PROJECT_REF": PRODUCTION_REF,
                    "TRUNKS_STAFF_TEST_BRANCH_REF": PRODUCTION_REF,
                    "TRUNKS_PUBLIC_URL": "https://localhost"}
        for mode in ("development", "production", "report-job"):
            with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, "isolated test branch"):
                validate_staff_configuration({**settings, "TRUNKS_ENV": mode})
        for host in ("trunksbar.dev", "trunks.dev", "unrelated.example.invalid"):
            with self.subTest(host=host), self.assertRaises(RuntimeError):
                validate_staff_configuration({**settings, "TRUNKS_PUBLIC_URL": "https://" + host})

    def test_matching_pilot_direct_and_shared_pooler_connections(self):
        settings = hosted_settings(PILOT_PROJECT_REF)
        self.assertFalse(validate_staff_configuration(settings))
        settings.update(TRUNKS_ENV="test", TRUNKS_ENABLE_SIMULATED_BADGES="1")
        self.assertTrue(validate_staff_configuration(settings))
        settings["TRUNKS_STAFF_DATABASE_URL"] = (
            "postgresql://staff_job." + PILOT_PROJECT_REF + "@aws-0-us-west-1.pooler.supabase.com:5432/postgres"
        )
        self.assertTrue(validate_staff_configuration(settings))

    def test_database_must_match_auth_for_direct_and_shared_pooler_connections(self):
        settings = hosted_settings(PILOT_PROJECT_REF)
        settings["SUPABASE_URL"] = hosted_settings(PRODUCTION_REF)["SUPABASE_URL"]
        with self.assertRaisesRegex(RuntimeError, "must use the same project"):
            validate_staff_configuration(settings)

        settings["TRUNKS_STAFF_DATABASE_URL"] = (
            "host=aws-0-us-west-1.pooler.supabase.com dbname=postgres user=staff_backend." + PILOT_PROJECT_REF
        )
        with self.assertRaisesRegex(RuntimeError, "must use the same project"):
            validate_staff_configuration(settings)

    def test_production_requires_an_explicit_non_pilot_project(self):
        settings = {**hosted_settings(PRODUCTION_REF), "TRUNKS_ENV": "production"}
        with self.assertRaisesRegex(RuntimeError, "Production requires"):
            validate_staff_configuration(settings)
        settings["TRUNKS_STAFF_PROJECT_REF"] = PRODUCTION_REF
        self.assertFalse(validate_staff_configuration(settings))
        settings.update(hosted_settings(PILOT_PROJECT_REF))
        settings["TRUNKS_STAFF_PROJECT_REF"] = PILOT_PROJECT_REF
        with self.assertRaisesRegex(RuntimeError, "Production requires"):
            validate_staff_configuration(settings)

    def test_fake_controls_and_the_public_domain_require_the_correct_stage(self):
        settings = {**hosted_settings(PRODUCTION_REF), "TRUNKS_ENV": "test", "TRUNKS_ENABLE_SIMULATED_BADGES": "1"}
        with self.assertRaisesRegex(RuntimeError, "Use Trunks Bar Pilot"):
            validate_staff_configuration(settings)
        settings.update(hosted_settings(PILOT_PROJECT_REF), TRUNKS_PUBLIC_URL="https://trunks.dev")
        with self.assertRaisesRegex(RuntimeError, "public Trunks domain"):
            validate_staff_configuration(settings)
        with self.assertRaisesRegex(RuntimeError, "require test mode"):
            validate_staff_configuration({**settings, "TRUNKS_ENV": "production"})

    def test_local_databases_remain_available_to_isolated_tests(self):
        settings = {"SUPABASE_URL": "https://synthetic.example.invalid",
                    "TRUNKS_STAFF_DATABASE_URL": "host=/tmp/scratch-pg dbname=postgres user=local_backend"}
        self.assertFalse(validate_staff_configuration(settings))
        settings.update(TRUNKS_ENV="test", TRUNKS_ENABLE_SIMULATED_BADGES="1")
        self.assertTrue(validate_staff_configuration(settings))
        settings["SUPABASE_URL"] = hosted_settings(PRODUCTION_REF)["SUPABASE_URL"]
        with self.assertRaisesRegex(RuntimeError, "local staff database"):
            validate_staff_configuration(settings)

    def test_alternative_connections_and_malformed_secrets_are_rejected(self):
        settings = hosted_settings(PILOT_PROJECT_REF)
        for key, value in (("PGHOSTADDR", "192.0.2.1"), ("PGSERVICE", "unreviewed")):
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "single explicit"):
                validate_staff_configuration({**settings, key: value})
        settings["TRUNKS_STAFF_DATABASE_URL"] = "host=localhost password='private fixture"
        with self.assertRaisesRegex(RuntimeError, "settings are invalid") as error:
            validate_staff_configuration(settings)
        self.assertNotIn("private fixture", str(error.exception))

    def test_flask_rejects_the_wrong_target_and_only_registers_pin_sign_in(self):
        with tempfile.TemporaryDirectory() as state:
            clean_environment = {
                key: value for key, value in os.environ.items()
                if not key.startswith(("TRUNKS_", "SUPABASE_", "PG"))
            }
            pilot = {
                **clean_environment, **hosted_settings(PILOT_PROJECT_REF),
                "TRUNKS_STATE": state, "TRUNKS_SUPABASE_API": "1", "SUPABASE_ANON_KEY": "synthetic-key",
                "TRUNKS_STAFF_PIN_LOOKUP_KEY": "synthetic-lookup-key-only-for-tests",
            }
            routes = "from server import app; print(*(rule.rule for rule in app.url_map.iter_rules()), sep='\\n')"
            wrong = {**pilot, "TRUNKS_ENV": "production", "TRUNKS_STAFF_PROJECT_REF": PILOT_PROJECT_REF}
            invalid = subprocess.run([sys.executable, "-c", routes], cwd=ROOT, env=wrong, capture_output=True, text=True)
            self.assertNotEqual(invalid.returncode, 0)
            self.assertIn("Production requires the reference of a separate Supabase project", invalid.stderr)
            self.assertFalse(invalid.stdout)

            for simulation in ("0", "1"):
                test = {**pilot, "TRUNKS_ENV": "test", "TRUNKS_ENABLE_SIMULATED_BADGES": simulation}
                started = subprocess.run([sys.executable, "-c", routes], cwd=ROOT, env=test,
                                         capture_output=True, check=True, text=True)
                self.assertIn("/api/staff/team/sign-in", started.stdout)
                self.assertNotIn("/api/staff/team/demo-sign-in", started.stdout)
                self.assertNotIn("/api/staff/team/nfc-sign-in", started.stdout)

            production = {
                **pilot, **hosted_settings(PRODUCTION_REF),
                "TRUNKS_ENV": "production", "TRUNKS_STAFF_PROJECT_REF": PRODUCTION_REF,
            }
            missing_owner = subprocess.run(
                [sys.executable, "-c", routes], cwd=ROOT, env=production, capture_output=True, text=True,
            )
            self.assertNotEqual(missing_owner.returncode, 0)
            self.assertIn("Owner PIN sign-in requires", missing_owner.stderr)
            report_job = subprocess.run(
                [sys.executable, "-c", routes + "\nprint('export-weekly-staff-csv' in app.cli.commands)"],
                cwd=ROOT, env={**production, "TRUNKS_STAFF_REPORT_JOB": "1"},
                capture_output=True, check=True, text=True,
            )
            self.assertNotIn("/api/staff/owner/sign-in", report_job.stdout)
            self.assertNotIn("/api/staff/team/sign-in", report_job.stdout)
            self.assertEqual(report_job.stdout.splitlines()[-1], "True")

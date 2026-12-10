import json
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.staff_csv_job import CONFIG_KEYS, main, prepare_launch_agent, read_config


class StaffCsvJobTests(unittest.TestCase):
    def test_launch_agent_persists_the_schedule_without_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            configuration = root / "settings.json"
            settings = {key: "synthetic.test.config" for key in CONFIG_KEYS}
            settings["TRUNKS_STATE"] = str(root)
            settings["TRUNKS_STAFF_REPORT_DIR"] = str(root / "reports")
            configuration.touch(mode=0o600)
            configuration.write_text(json.dumps(settings))
            path = prepare_launch_agent(configuration, root / "job", "dev.trunks.weekly-csv.test")
            written = path.read_bytes()
            agent = plistlib.loads(written)
            self.assertEqual(agent["StartInterval"], 3600)
            self.assertTrue(agent["RunAtLoad"])
            self.assertEqual(agent["ProgramArguments"][-3:], ["run", "--config", str(configuration)])
            self.assertNotIn(b"synthetic.test.config", written)
            self.assertEqual(Path(agent["StandardOutPath"]).stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                prepare_launch_agent(configuration, root / "job", "dev.trunks.weekly-csv.test")

            configuration.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "private file"):
                read_config(configuration)
            configuration.chmod(0o600)
            shortcut = root / "link.json"
            shortcut.symlink_to(configuration)
            with self.assertRaises(OSError):
                read_config(shortcut)

    def test_production_archive_job_passes_the_stage_and_project_without_simulation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            configuration = root / "settings.json"
            settings = {key: "synthetic.test.config" for key in CONFIG_KEYS}
            settings.update(TRUNKS_STATE=str(root), TRUNKS_STAFF_REPORT_DIR=str(root / "reports"),
                            TRUNKS_ENV="production", TRUNKS_STAFF_PROJECT_REF="abcdefghijabcdefghij")
            configuration.touch(mode=0o600)
            configuration.write_text(json.dumps(settings))
            with patch.object(sys, "argv", ["staff_csv_job", "run", "--config", str(configuration)]), \
                    patch.dict(os.environ, {"TRUNKS_ENABLE_SIMULATED_BADGES": "1"}), \
                    patch("scripts.staff_csv_job.subprocess.run") as worker:
                worker.return_value.returncode = 0
                self.assertEqual(main(), 0)
            environment = worker.call_args.kwargs["env"]
            self.assertEqual(environment["TRUNKS_ENV"], "production")
            self.assertEqual(environment["TRUNKS_STAFF_PROJECT_REF"], settings["TRUNKS_STAFF_PROJECT_REF"])
            self.assertNotIn("TRUNKS_ENABLE_SIMULATED_BADGES", environment)

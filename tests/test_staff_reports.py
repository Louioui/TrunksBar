import csv
import fcntl
import io
import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from staff_reports import (
    _write_private_text, previous_week, read_weekly_archive, retry_weekly_csv, run_scheduled_weekly_csv, timecards_csv, write_weekly_csv,
)


def parse_csv(output):
    return list(csv.DictReader(io.StringIO(output.removeprefix("\ufeff"))))


def timecard(**changes):
    return {
        "id": uuid4(), "full_name": 'Zoë "Demo", Bartender', "employee_code": "TB-0001",
        "shift_role": "Bartender", "clock_in_at": datetime(2026, 11, 1, 8, 30, tzinfo=timezone.utc),
        "clock_out_at": datetime(2026, 11, 1, 9, 30, tzinfo=timezone.utc),
        "elapsed_seconds": 3600, "pos_tips": Decimal("123.45"), "cash_tips": Decimal("67.89"),
        "barback_earnings": None, "total_reported": Decimal("191.34"), "corrected": False,
        "scheduled_start_at": None, "scheduled_end_at": None, **changes,
    }


class StaffReportsTests(unittest.TestCase):
    def test_second_bearing_durations_can_be_summed_without_losing_precision(self):
        source=[timecard(elapsed_seconds=seconds) for seconds in (59,59,7199,3601)]
        rows=parse_csv(timecards_csv(source))
        self.assertEqual([row['Duration'] for row in rows],['0h 00m 59s','0h 00m 59s','1h 59m 59s','1h 00m 01s'])
        self.assertEqual(sum(int(row['Elapsed seconds']) for row in rows),10918)

    def test_legacy_archive_without_elapsed_seconds_is_preserved_on_retry(self):
        owner,organization=uuid4(),uuid4()
        repository=Mock()
        repository.active_owner_organization.return_value=organization
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)/'reports';root.mkdir(mode=0o700)
            folder=root/str(organization);folder.mkdir(mode=0o700)
            filename='trunks-bar-team-record-2026-10-26-to-2026-11-01.csv'
            path=folder/filename
            # Historical completed output, deliberately without the new column.
            old='\ufeffEmployee,Employee ID,Role,Clock in (Pacific),Clock out (Pacific),Duration,Duration hours,Duration minutes,POS tips,Cash tips,Barback earnings,Total reported,Tip entry type,Record status,Corrected\r\nSynthetic old record,TB-9998,Security,,,1h 00m,1,0,,,,,,Complete,No\r\n'
            path.write_bytes(old.encode());path.chmod(0o600)
            before=path.read_bytes()
            _write_private_text(folder/'.next-week','2026-10-26\n')
            run_scheduled_weekly_csv(repository,owner,root,now=datetime(2026,11,2,16,tzinfo=timezone.utc))
            retry_weekly_csv(repository,owner,root,'2026-10-26')
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(read_weekly_archive(root,organization,'2026-10-26')[1].encode(),before)
            repository.owner_timecards.assert_not_called()

    def test_pacific_dst_numeric_columns_and_exact_amounts(self):
        row, = parse_csv(timecards_csv([timecard()]))
        self.assertEqual(row["Employee"], 'Zoë "Demo", Bartender')
        self.assertEqual(row["Clock in (Pacific)"], "Nov 1, 2026, 1:30 AM PDT")
        self.assertEqual(row["Clock out (Pacific)"], "Nov 1, 2026, 1:30 AM PST")
        self.assertEqual((row["Duration"], row["Duration hours"], row["Duration minutes"]), ("1h 00m", "1", "0"))
        self.assertEqual(row["POS tips"], "123.45")
        self.assertNotIn("Cash tips", row)
        self.assertNotIn("Barback earnings", row)

    def test_report_roles_states_and_csv_literal_text(self):
        rows = parse_csv(timecards_csv([
            timecard(full_name="   + Demo\nemployee", shift_role="Barback", pos_tips=None, cash_tips=None,
                     barback_earnings=Decimal("24.50"), total_reported=Decimal("24.50"), corrected=True),
            timecard(shift_role="Security", pos_tips=None, cash_tips=None, total_reported=None),
            timecard(clock_out_at=None, elapsed_seconds=None, pos_tips=None, cash_tips=None,
                     total_reported=None, pin_hash="private", credential="private"),
            timecard(pos_tips=Decimal(0), cash_tips=Decimal(0), total_reported=Decimal(0)),
        ]))
        self.assertEqual(rows[0]["Employee"], "'   + Demo\nemployee")
        self.assertEqual(rows[0]["Tip entry type"], "POS tips")
        self.assertEqual(rows[0]["POS tips"], "24.50")
        self.assertEqual(rows[0]["Corrected"], "Yes")
        self.assertEqual(rows[1]["Tip entry type"], "")
        self.assertEqual(rows[2]["Record status"], "Open")
        self.assertEqual(rows[2]["Clock out (Pacific)"], "")
        self.assertEqual(rows[2]["Duration hours"], "")
        self.assertNotIn("pin_hash", rows[2])
        self.assertNotIn("credential", rows[2])
        self.assertEqual(rows[3]["POS tips"], "0.00")

    def test_large_export_keeps_one_record_per_timecard(self):
        sample = timecard()
        rows = parse_csv(timecards_csv([sample] * 10_000))
        self.assertEqual(len(rows), 10_000)
        self.assertEqual(sum(Decimal(row["POS tips"]) for row in rows), Decimal("1234500.00"))

    def test_weekly_job_uses_private_atomic_output_and_pacific_boundaries(self):
        owner, organization = uuid4(), uuid4()
        repository = Mock()
        repository.active_owner_organization.return_value = organization
        repository.owner_timecards.return_value = [timecard()]
        today = date(2026, 11, 2)
        self.assertEqual(previous_week(today), (date(2026, 10, 26), date(2026, 11, 1)))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            path, count = write_weekly_csv(repository, owner, output, today=today)
            self.assertEqual(count, 1)
            self.assertEqual(path.name, "trunks-bar-team-record-2026-10-26-to-2026-11-01.csv")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.read_bytes(), timecards_csv([repository.owner_timecards.return_value[0]]).encode())
            requested_owner, start, end = repository.owner_timecards.call_args.args
            self.assertEqual(requested_owner, owner)
            self.assertEqual(repository.owner_timecards.call_args.kwargs, {"expected_organization": organization})
            self.assertEqual(start.astimezone(timezone.utc).hour, 7)
            self.assertEqual(end.astimezone(timezone.utc).hour, 8)
            repository.owner_timecards.side_effect = RuntimeError("Disposition unknown")
            with self.assertRaises(RuntimeError):
                write_weekly_csv(repository, owner, output, today=today)
            self.assertEqual(len(parse_csv(path.read_text())), 1)
            self.assertEqual(list(output.iterdir()), [path])
            os.chmod(output, 0o755)
            with self.assertRaisesRegex(ValueError, "private"):
                write_weekly_csv(repository, owner, output, today=today)

    def test_scheduled_run_waits_for_pacific_cutoff_and_saves_once_per_week(self):
        owner, organization = uuid4(), uuid4()
        repository = Mock()
        repository.active_owner_organization.return_value = organization
        repository.owner_timecards.return_value = [timecard()]
        with tempfile.TemporaryDirectory() as directory:
            # First Monday after the fall clock change. Pacific is UTC-8 that morning.
            before = datetime(2026, 11, 2, 13, 59, tzinfo=timezone.utc)
            cutoff = datetime(2026, 11, 2, 14, 0, tzinfo=timezone.utc)
            self.assertIsNone(run_scheduled_weekly_csv(repository, owner, directory, now=before))
            repository.active_owner_organization.assert_not_called()
            path, count = run_scheduled_weekly_csv(repository, owner, directory, now=cutoff)
            self.assertEqual(count, 1)
            self.assertEqual(path.parent, Path(directory) / str(organization))
            self.assertEqual(path.name, "trunks-bar-team-record-2026-10-26-to-2026-11-01.csv")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIsNone(run_scheduled_weekly_csv(repository, owner, directory, now=cutoff))
            repository.owner_timecards.assert_called_once()
            following_week = datetime(2026, 11, 9, 15, tzinfo=timezone.utc)
            later, _ = run_scheduled_weekly_csv(repository, owner, directory, now=following_week)
            self.assertNotEqual(later, path)
            self.assertTrue(path.is_file())

    def test_scheduled_retry_does_not_write_during_overlap_or_database_failure(self):
        owner, organization = uuid4(), uuid4()
        repository = Mock()
        repository.active_owner_organization.return_value = organization
        repository.owner_timecards.side_effect = [RuntimeError("Synthetic outage"), [timecard()]]
        now = datetime(2026, 11, 3, 14, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "Synthetic outage"):
                run_scheduled_weekly_csv(repository, owner, directory, now=now)
            folder = Path(directory) / str(organization)
            self.assertEqual(list(folder.glob("*.csv")), [])
            with (folder / ".weekly-export.lock").open("r+") as locked:
                fcntl.flock(locked.fileno(), fcntl.LOCK_EX)
                self.assertIsNone(run_scheduled_weekly_csv(repository, owner, directory, now=now))
                repository.owner_timecards.assert_called_once()
            path, _ = run_scheduled_weekly_csv(repository, owner, directory, now=now)
            self.assertEqual(len(parse_csv(path.read_text())), 1)

    def test_scheduled_job_catches_up_from_a_failed_first_week(self):
        owner, organization = uuid4(), uuid4()
        repository = Mock()
        repository.active_owner_organization.return_value = organization
        repository.owner_timecards.return_value = [timecard()]
        outage = datetime(2026, 11, 2, 14, tzinfo=timezone.utc)
        restored = datetime(2026, 11, 23, 14, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(repository, "owner_timecards", side_effect=RuntimeError("Synthetic outage")):
                with self.assertRaisesRegex(RuntimeError, "Synthetic outage"):
                    run_scheduled_weekly_csv(repository, owner, directory, now=outage)
            checkpoint = Path(directory) / str(organization) / ".next-week"
            self.assertEqual(checkpoint.read_text(), "2026-10-26\n")
            self.assertEqual(checkpoint.stat().st_mode & 0o777, 0o600)

            for first in ("2026-10-26", "2026-11-02", "2026-11-09", "2026-11-16"):
                path, count = run_scheduled_weekly_csv(repository, owner, directory, now=restored)
                self.assertIn(f"record-{first}-to-", path.name)
                self.assertEqual(count, 1)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIsNone(run_scheduled_weekly_csv(repository, owner, directory, now=restored))
            first_query = repository.owner_timecards.call_args_list[0]
            self.assertEqual(first_query.kwargs, {"expected_organization": organization})
            self.assertEqual(first_query.args[1].astimezone(timezone.utc).hour, 7)
            self.assertEqual(first_query.args[2].astimezone(timezone.utc).hour, 8)

    def test_saved_report_survives_a_failed_checkpoint_update(self):
        owner, organization = uuid4(), uuid4()
        repository = Mock()
        repository.active_owner_organization.return_value = organization
        repository.owner_timecards.return_value = [timecard()]
        cutoff = datetime(2026, 11, 2, 14, tzinfo=timezone.utc)

        def fail_advancing_checkpoint(path, content):
            if path.name == ".next-week" and path.exists():
                raise OSError("Synthetic disconnect after publishing the CSV")
            _write_private_text(path, content)

        with tempfile.TemporaryDirectory() as directory:
            with patch("staff_reports._write_private_text", side_effect=fail_advancing_checkpoint):
                with self.assertRaisesRegex(OSError, "after publishing"):
                    run_scheduled_weekly_csv(repository, owner, directory, now=cutoff)
            archive = Path(directory) / str(organization)
            path, = archive.glob("*.csv")
            original = path.stat()
            self.assertIsNone(run_scheduled_weekly_csv(repository, owner, directory, now=cutoff))
            self.assertEqual((path.stat().st_ino, path.stat().st_mtime_ns), (original.st_ino, original.st_mtime_ns))
            self.assertEqual((archive / ".next-week").read_text(), "2026-11-02\n")
            repository.owner_timecards.assert_called_once()

    def test_scheduled_job_upgrades_an_existing_archive_without_replacing_it(self):
        owner, organization = uuid4(), uuid4()
        repository = Mock()
        repository.active_owner_organization.return_value = organization
        repository.owner_timecards.return_value = [timecard()]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / str(organization)
            existing, _ = write_weekly_csv(repository, owner, output, today=date(2026, 11, 2))
            original = existing.stat().st_ino
            next_path, _ = run_scheduled_weekly_csv(
                repository, owner, directory, now=datetime(2026, 11, 19, 14, tzinfo=timezone.utc),
            )
            self.assertEqual(next_path.name, "trunks-bar-team-record-2026-11-02-to-2026-11-08.csv")
            self.assertEqual(existing.stat().st_ino, original)

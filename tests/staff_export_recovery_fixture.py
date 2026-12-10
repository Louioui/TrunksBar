"""Terminate real disposable CSV workers at publication boundaries, then retry."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import select
import secrets
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg
import staff_reports
from staff_repository import StaffRepository


def child(socket, owner, directory, fault):
    from uuid import UUID
    repository = StaffRepository(f"host={socket} dbname=postgres user=trunks_staff_test_login", require_tls=False,
                                 pin_lookup_key=b"synthetic-unused-report-key-00000")
    if fault == 'manual_retry':
        try:
            job = staff_reports.retry_weekly_csv(repository, UUID(owner), directory, '2026-11-30')
            print(json.dumps({'completed':job['status']=='completed'}), flush=True)
        except staff_reports.WeeklyExportBusy:
            print(json.dumps({'busy':True}), flush=True)
        return

    def stop_here():
        print(json.dumps({"paused": fault}), flush=True)
        sys.stdin.readline()

    if fault in ("before_write", "after_publish"):
        original = staff_reports._write_private_text

        def write(path, content):
            if path.suffix == ".csv" and fault == "before_write":
                stop_here()
            original(path, content)
            if path.suffix == ".csv" and fault == "after_publish":
                stop_here()
        staff_reports._write_private_text = write
    elif fault == "before_publish":
        original_replace = staff_reports.os.replace

        def replace(source, destination):
            if Path(destination).suffix == ".csv":
                stop_here()
            return original_replace(source, destination)
        staff_reports.os.replace = replace
    result = staff_reports.run_scheduled_weekly_csv(
        repository, UUID(owner), directory,
        now=datetime(2026, 12, 7, 14 if fault != "none" else 15, tzinfo=timezone.utc),
    )
    print(json.dumps({"saved": result is not None}), flush=True)


def check_export_crash_recovery(socket):
    evidence = Path(mkdtemp(prefix="trunks-export-crash-"))
    print(f"Export crash evidence: {evidence}", flush=True)
    dsn = f"host={socket} dbname=postgres"
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owner, organization, card = uuid4(), uuid4(), uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute("insert into auth.users values (%s)", (owner,))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic export recovery')", (organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",
                           (owner, organization))
    employee = repository.create_employee(owner, "TB-9901", "Export recovery worker", "Bartender")
    with psycopg.connect(dsn) as connection:
        connection.execute("""insert into trunks_staff.timecards(id,organization_id,employee_id,shift_role,clock_in_at,clock_out_at,source)
            values (%s,%s,%s,'Bartender','2026-12-02T20:00:00Z','2026-12-03T00:00:00Z','PIN')""", (card, organization, employee))
        connection.execute("""insert into trunks_staff.tip_reports(organization_id,employee_id,timecard_id,report_date,pos_tips,cash_tips)
            values (%s,%s,%s,'2026-12-02',12,3)""", (organization, employee, card))

    def command(directory, fault="none"):
        return [sys.executable, str(Path(__file__).resolve()), "child", socket, str(owner), str(directory), fault]

    def invoke(directory, fault='none'):
        result = subprocess.run(command(directory, fault), capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    filename = "trunks-bar-team-record-2026-11-30-to-2026-12-06.csv"
    scenarios = []
    for fault in ("before_write", "before_publish", "after_publish"):
        directory = evidence / fault
        with subprocess.Popen(command(directory, fault), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as process:
            try:
                readable, _, _ = select.select([process.stdout], [], [], 15)
                assert readable, "Export worker never reached the intended interruption"
                assert json.loads(process.stdout.readline()) == {"paused": fault}
                target = directory / str(organization) / filename
                checkpoint = target.parent / ".next-week"
                assert checkpoint.read_text() == "2026-11-30\n"
                assert target.is_file() == (fault == "after_publish")
                initial = target.read_bytes() if target.exists() else None
                process.terminate()
                process.wait(timeout=5)
                assert process.returncode != 0
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
        result = invoke(directory)
        assert result["saved"] == (fault != "after_publish")
        saved = target.read_bytes()
        if initial is not None:
            assert saved == initial
        assert b"Export recovery worker" in saved and b"12.00" in saved
        assert checkpoint.read_text() == "2026-12-07\n"
        for entry in target.parent.glob(".report-*"):
            assert entry.stat().st_mode & 0o777 == 0o600
        assert invoke(directory) == {"saved": False}
        assert target.read_bytes() == saved
        scenarios.append({"fault": fault, "retry_saved": result["saved"], "archive_sha256": sha256(saved).hexdigest(),
                          "completed_archive_preserved": True})
        print(f"Interrupted {fault}: retry recovered and preserved the completed CSV.", flush=True)

    # Change the current report, then prove rechecking the completed archive
    # does not rewrite history to the changed amount.
    with psycopg.connect(dsn) as connection:
        connection.execute("update trunks_staff.tip_reports set pos_tips=99 where timecard_id=%s", (card,))
    for scenario in scenarios:
        directory = evidence / scenario["fault"]
        assert invoke(directory) == {"saved": False}
        assert sha256((directory / str(organization) / filename).read_bytes()).hexdigest() == scenario["archive_sha256"]

    concurrent = evidence / "concurrent"
    with ThreadPoolExecutor(max_workers=10) as workers:
        outcomes = list(workers.map(lambda _: invoke(concurrent), range(100)))
    assert sum(result["saved"] for result in outcomes) == 1
    target = concurrent / str(organization) / filename
    assert b"99.00" in target.read_bytes()
    assert list(target.parent.glob("*.csv")) == [target]
    for iteration in range(100):
        directory = evidence/f'manual-scheduled-{iteration}'
        with patch.object(repository, 'owner_timecards', side_effect=psycopg.OperationalError('Synthetic query outage')):
            try:
                staff_reports.run_scheduled_weekly_csv(repository, owner, directory,
                    now=datetime(2026,12,7,14,tzinfo=timezone.utc))
            except psycopg.OperationalError:
                pass
            else:
                raise AssertionError('Initial failed export was unexpectedly complete')
        ready = Barrier(2, timeout=5)
        def contender(mode):
            ready.wait()
            return invoke(directory, mode)
        with ThreadPoolExecutor(max_workers=2) as workers:
            attempts = [workers.submit(contender, mode) for mode in ('manual_retry','none')]
            responses = [future.result(timeout=25) for future in attempts]
        saved = directory/str(organization)/filename
        original = saved.read_bytes()
        job, = staff_reports.list_weekly_export_jobs(directory,organization)
        assert (job['status'],job['attempts'],job['row_count']) == ('completed',2,1), responses
        assert job['sha256'] == sha256(original).hexdigest()
        # A manual winner leaves the scheduler checkpoint for the next check.
        assert invoke(directory) == {'saved':False}
        assert (saved.parent/'.next-week').read_text() == '2026-12-07\n'
        assert saved.read_bytes() == original
        assert list(saved.parent.glob('*.csv')) == [saved]
        if (iteration+1)%10 == 0:
            print(f'Manual/scheduled export races: {iteration+1}/100 passed.',flush=True)

    # The private volume contains both immutable bytes and their journal and
    # scheduler checkpoint. Restore it twice to distinct locations; neither
    # restored job may rewrite the source snapshot or restart an archived week.
    def volume_hashes(directory):
        return {str(path.relative_to(directory)):sha256(path.read_bytes()).hexdigest()
                for path in directory.rglob('*') if path.is_file() and path.name != '.weekly-export.lock'}
    original_hashes=volume_hashes(concurrent)
    backup=evidence/'private-volume-backup'
    shutil.copytree(concurrent,backup)
    for iteration in range(2):
        restored=evidence/f'restored-volume-{iteration}'
        shutil.copytree(backup,restored)
        assert volume_hashes(restored)==original_hashes
        restored_csv=staff_reports.read_weekly_archive(restored,organization,'2026-11-30')[1].encode()
        assert restored_csv==target.read_bytes()
        assert invoke(restored)=={'saved':False}
        assert invoke(restored,'manual_retry')=={'completed':True}
        assert volume_hashes(restored)==original_hashes
        assert volume_hashes(concurrent)==original_hashes
    print('Private CSV, journal and checkpoint restored twice without changing source archives.',flush=True)
    result = {"result": "passed", "interruption_scenarios": scenarios, "concurrent_process_checks": 100,
              "parallel_processes": 10, "archives_created_under_contention": 1,
              'manual_scheduled_race_pairs':100, 'private_volume_restores':2,
              'restored_csv_metadata_checkpoint_equal':True,
              "later_data_change_preserved_completed_archives": True}
    (evidence / "result.json").write_text(json.dumps(result, indent=2))
    print(f"100 scheduled process checks created exactly one archive. Evidence: {evidence}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "child":
        child(*sys.argv[2:])
    else:
        raise SystemExit("Run through scripts/check_staff_schema.sh --export-crash-recovery")

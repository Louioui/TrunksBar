"""Timed, local HTTP/browser workload against the disposable staff database.

Browser plugin not available; uses the installed Playwright/Chrome fallback.
Auth provider sign-in alone is stubbed in the browser. All subsequent owner
requests validate a real database-backed Trunks owner session.
"""

import csv
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from resource import getrusage, RUSAGE_SELF
import secrets
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from threading import Thread
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch
from uuid import uuid4

from flask import Flask, send_from_directory
import psycopg
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
from werkzeug.serving import make_server, WSGIRequestHandler

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_reports import PACIFIC, list_weekly_export_jobs, run_scheduled_weekly_csv, timecards_csv, write_weekly_csv
from staff_repository import StaffRepository
from staff_restore_fixture import initialize_target, staff_rows, SESSION_TABLES

ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def check_staff_soak(socket, *, seconds=14400, interval=30, owner_refresh_seconds=1200):
    if not 1 <= seconds <= 28800 or not 1 <= interval <= 60:
        raise ValueError("Use 1–28800 seconds and a 1–60 second cycle interval.")
    if not 1 <= owner_refresh_seconds <= 1200:
        raise ValueError("Refresh the test owner session within 1–1200 seconds.")
    evidence = Path(mkdtemp(prefix="trunks-soak-evidence-"))
    print(f"Evidence directory: {evidence}", flush=True)
    (evidence/'process.json').write_text(json.dumps({'pid':os.getpid(),'scope':'Disposable endurance fixture process; observation only'}))
    # Flask caches compiled templates while send_from_directory normally reads
    # current files. Freeze both so edits elsewhere cannot create a mixed build
    # halfway through the four-hour workload.
    served_root = evidence / 'served-build'
    served_root.mkdir()
    for directory in ('templates', 'public-site', 'assets'):
        shutil.copytree(ROOT / directory, served_root / directory)
    for filename in ('style.css', 'supabase-owner.css', 'supabase-owner.js', 'team-clock.css', 'supabase-clock.js'):
        shutil.copyfile(ROOT / filename, served_root / filename)
    image = next(iter(sorted((served_root / 'assets' / 'photography').glob('*-small.webp'))))
    image_path = '/' + str(image.relative_to(served_root))
    image_digest = sha256(image.read_bytes()).hexdigest()
    dsn = f"host={socket} dbname=postgres"
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owner, organization, auth_session = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    with psycopg.connect(dsn) as connection:
        connection.execute("insert into auth.users values (%s)", (owner,))
        connection.execute("insert into auth.sessions values (%s,%s)", (auth_session, owner))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic endurance')", (organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Endurance owner')",
                           (owner, organization))
    owner_token = "own_" + secrets.token_urlsafe(32)
    assert repository.create_owner_session(owner, auth_session, owner_token, now + timedelta(seconds=seconds + 1800))
    staff = []
    for index, role in enumerate(("Bartender", "Barback", "Security", "Security")):
        employee = repository.create_employee(owner, f"TB-{8900+index}", f"Endurance {role} {index}", role)
        pin = str(789000 + index)
        assert repository.reset_employee_pin(owner, employee, pin)
        staff.append((employee, role, pin))
    app = Flask(__name__, template_folder=str(served_root / "templates"))
    auth = SupabaseOwnerAuth("https://synthetic-soak.example.invalid", "synthetic-key", repository)
    app.register_blueprint(staff_api(auth, repository, weekly_archive_dir=evidence / "archives"))

    @app.get("/<path:path>")
    @app.get("/", defaults={"path": "index.html"})
    def assets(path):
        if path in {"style.css", "supabase-owner.css", "supabase-owner.js", "team-clock.css", "supabase-clock.js"}:
            return send_from_directory(served_root, path)
        if path.startswith("assets/"):
            return send_from_directory(served_root / "assets", path[7:])
        return send_from_directory(served_root / "public-site", path)

    server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    counts, latencies = {}, []
    errors = []

    def request(path, body=None, token=None, expected=200):
        headers = {"Authorization": "Bearer " + token} if token else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        tick = monotonic()
        req = Request(origin + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        try:
            with urlopen(req, timeout=15) as response:
                status, content = response.status, response.read()
        except HTTPError as error:
            with error:
                status, content = error.code, error.read()
        latencies.append(monotonic() - tick)
        counts[str(status)] = counts.get(str(status), 0) + 1
        assert status == expected, (path, status, content[:200])
        return json.loads(content) if path.startswith("/api/") else content

    started = monotonic()
    cycle = 0
    owner_issued_at = monotonic()
    owner_reauthentications = 0
    initial_rss = None
    archive_digest = None
    archive = None
    failed_export_recoveries = 0
    offline_recoveries = []
    expected_offline_console_errors = []
    offline_active = False
    manifest = {"started_at_utc": now.isoformat(), "requested_seconds": seconds, "interval_seconds": interval,
                "owner_refresh_seconds": owner_refresh_seconds,
                "browser": "installed Chrome via Playwright; Browser plugin not available",
                "provider_login": "stubbed only for browser sign-in; database-backed owner session",
                "served_build": "frozen private copy of templates, client files, public snapshot and assets at startup",
                "expanded_workload": "scheduled export write failure/retry, browser offline/reconnect, approved photo loads, page/context and log-volume observations",
                "approved_image": {"path": image_path, "sha256": image_digest},
                "source_sha256": {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in (
                    "staff_api.py", "staff_repository.py", "staff_reports.py", "supabase-owner.js", "supabase-clock.js",
                    "templates/supabase_owner.html", "templates/supabase_clock.html",
                    "supabase/staff-foundation.sql", "tests/staff_soak_fixture.py", "scripts/check_staff_schema.sh")}}
    (evidence / "manifest.json").write_text(json.dumps(manifest, indent=2))
    owner_report = "/api/staff/owner/timecards?include_csv=1"
    try:
        with sync_playwright() as playwright, ThreadPoolExecutor(max_workers=1) as backup_worker:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1180, "height": 860})
            page.on("pageerror", lambda error: errors.append(str(error)))
            def console_message(message):
                if message.type != 'error':
                    return
                # Only the specific browser-generated resource error from our
                # deliberate offline report request is expected. JS page errors
                # and all other console errors remain failures in every phase.
                if (offline_active and 'net::ERR_INTERNET_DISCONNECTED' in message.text
                        and message.location.get('url', '').startswith(origin + '/api/staff/owner/timecards')):
                    expected_offline_console_errors.append(message.text)
                else:
                    errors.append(message.text)
            page.on("console", console_message)
            page.route("**/api/staff/owner/sign-in", lambda route: route.fulfill(json={"token": owner_token}))
            page.route("**/favicon.ico", lambda route: route.fulfill(status=204))
            while True:
                cycle += 1
                if monotonic() - owner_issued_at >= owner_refresh_seconds:
                    previous_owner_token = owner_token
                    request("/api/staff/owner/sign-out", {}, previous_owner_token)
                    request("/api/staff/owner/timecards", token=previous_owner_token, expected=401)
                    owner_token = "own_" + secrets.token_urlsafe(32)
                    assert repository.create_owner_session(owner, auth_session, owner_token,
                        datetime.now(timezone.utc) + timedelta(minutes=30))
                    owner_issued_at = monotonic()
                    owner_reauthentications += 1
                backup = None
                if cycle == 1 or cycle % 10 == 0:
                    dump = evidence / "latest-private-backup.dump"
                    dump.touch(mode=0o600)
                    backup = backup_worker.submit(subprocess.run, [
                        "pg_dump", "-h", socket, "-d", "postgres", "--schema=trunks_staff", "--format=custom",
                        "--exclude-table-data=trunks_staff.employee_sessions",
                        "--exclude-table-data=trunks_staff.owner_sessions", "-f", str(dump),
                    ], check=True, capture_output=True)
                cards = []
                for employee, role, pin in staff[:3]:
                    token = request("/api/staff/team/sign-in", {"pin": pin})["token"]
                    card = request("/api/staff/team/clock-in", {}, token)["timecard_id"]
                    assert request("/api/staff/team/clock-in", {}, token)["timecard_id"] == card
                    if role != "Security":
                        request(f"/api/staff/team/clock-out/{card}", {"pos_tips": ""}, token, expected=400)
                    amount = "0.00" if cycle % 2 == 0 else "12.50"
                    tips = {"pos_tips": amount, "cash_tips": "0.00"} if role == "Bartender" else (
                        {"barback_earnings": amount} if role == "Barback" else {})
                    request(f"/api/staff/team/clock-out/{card}", tips, token)
                    request(f"/api/staff/team/clock-out/{card}", tips, token)
                    request("/api/staff/owner/overview", token=token, expected=401)
                    request("/api/staff/team/sign-out", {}, token)
                    request("/api/staff/team/status", token=token, expected=401)
                    cards.append(card)

                records = request(owner_report, token=owner_token)
                card = next(row for row in records["timecards"] if row["id"] == cards[0])
                corrected = datetime.fromisoformat(card["clock_in_at"]) - timedelta(minutes=5)
                request(f"/api/staff/owner/timecards/{cards[0]}/correction", {
                    "original_in": card["clock_in_at"], "original_out": card["clock_out_at"],
                    "corrected_in": corrected.isoformat(), "corrected_out": card["clock_out_at"],
                    "reason": "Synthetic endurance correction",
                }, owner_token)
                begins = now + timedelta(days=10, hours=cycle * 2)
                shift, offer = uuid4(), uuid4()
                repository.assign_shift(owner, staff[2][0], shift, "Security", begins, begins + timedelta(hours=1))
                repository._scalar("select trunks_staff.offer_coverage(%s,%s,%s,%s)",
                                   (staff[2][0], shift, "TB-8903", offer))
                repository._scalar("select trunks_staff.respond_to_coverage(%s,%s,true)", (staff[3][0], offer))
                assert repository.decide_coverage(owner, offer, cycle % 2 == 1) in ("Approved", "Denied")

                # A current report reflects corrections; an archived snapshot stays immutable.
                snapshot = request(owner_report, token=owner_token)
                csv_rows = list(csv.DictReader(StringIO(snapshot["csv"].lstrip("\ufeff"))))
                assert len(csv_rows) == cycle * 3
                assert sum(row["Corrected"] == "Yes" for row in csv_rows) == cycle
                scheduled_time = (now + timedelta(days=7)).astimezone(PACIFIC).replace(hour=12)
                exported = run_scheduled_weekly_csv(repository, owner, evidence / "archives", now=scheduled_time)
                if archive_digest is None:
                    assert exported is not None
                    archive, _ = exported
                    archive_digest = sha256(archive.read_bytes()).hexdigest()
                else:
                    assert exported is None
                assert sha256(archive.read_bytes()).hexdigest() == archive_digest
                write_weekly_csv(repository, owner, evidence / "fresh-reports",
                                 today=now.astimezone(PACIFIC).date() + timedelta(days=7))
                if cycle == 1 or cycle % 10 == 0:
                    retry_directory = evidence / 'retry-archives' / str(cycle)
                    with patch('staff_reports._write_report', side_effect=OSError('Synthetic endurance write outage')):
                        try:
                            run_scheduled_weekly_csv(repository, owner, retry_directory, now=scheduled_time)
                        except OSError:
                            pass
                        else:
                            raise AssertionError('The injected scheduled write failure was not exercised')
                    jobs = list_weekly_export_jobs(retry_directory, organization)
                    assert len(jobs) == 1 and jobs[0]['status'] == 'failed' and jobs[0]['retryable']
                    assert not list(retry_directory.rglob('*.csv')), 'Failed export published a CSV'
                    # A new scheduled invocation must recover the unfinished
                    # checkpoint; no manual shortcut creates the archive.
                    recovered_archive, recovered_rows = run_scheduled_weekly_csv(
                        repository, owner, retry_directory, now=scheduled_time)
                    assert recovered_rows == cycle * 3
                    recovered_digest = sha256(recovered_archive.read_bytes()).hexdigest()
                    jobs = list_weekly_export_jobs(retry_directory, organization)
                    assert len(jobs) == 1 and jobs[0]['status'] == 'completed' and jobs[0]['attempts'] == 2
                    assert jobs[0]['sha256'] == recovered_digest
                    assert run_scheduled_weekly_csv(repository, owner, retry_directory, now=scheduled_time) is None
                    assert sha256(recovered_archive.read_bytes()).hexdigest() == recovered_digest
                    assert sha256(archive.read_bytes()).hexdigest() == archive_digest
                    failed_export_recoveries += 1

                page.goto(origin + "/api/staff/owner/console")
                assert page.title() == "Owner Console pilot | Trunks Bar"
                page.locator('[name="email"]').fill("soak@example.invalid")
                page.locator('[name="password"]').fill("synthetic-browser-login")
                page.locator("#owner-login button").click()
                page.wait_for_selector("#owner-dashboard:not([hidden])")
                page.wait_for_function("n => document.querySelectorAll('#owner-timecards tr').length === n", arg=cycle * 3)
                page.emulate_media(media="print")
                page.evaluate("window.dispatchEvent(new Event('beforeprint'))")
                document = page.pdf(format="Letter", landscape=True, print_background=True)
                reader = PdfReader(BytesIO(document))
                text = "\n".join(p.extract_text() for p in reader.pages)
                assert "Endurance Bartender" in text and "Endurance Barback" in text
                assert "Corrected" in text and all(p.extract_text().strip() for p in reader.pages)
                for name in ("Endurance Bartender 0", "Endurance Barback 1", "Endurance Security 2"):
                    assert text.count(name) == cycle, f"PDF missing or repeating rows for {name}"
                (evidence / "latest-ledger.pdf").write_bytes(document)
                page.emulate_media(media="screen")
                if cycle == 1 or cycle % 10 == 0:
                    offline_active = True
                    recovery_started = monotonic()
                    try:
                        page.context.set_offline(True)
                        page.locator('#owner-timecard-filter button[type=submit]').click()
                        page.wait_for_function("!document.querySelector('#owner-timecard-filter button[type=submit]').disabled")
                        assert 'connection' in page.locator('#owner-report-status').inner_text().lower()
                        assert page.locator('#owner-report-actions').is_hidden()
                        assert page.locator('#owner-timecards tr').count() == 0
                    finally:
                        page.context.set_offline(False)
                        offline_active = False
                    page.locator('#owner-timecard-filter button[type=submit]').click()
                    page.wait_for_function("n => document.querySelectorAll('#owner-timecards tr').length === n", arg=cycle * 3)
                    assert page.locator('#owner-report-actions').is_visible()
                    offline_recoveries.append(monotonic() - recovery_started)
                if cycle == 1:
                    page.screenshot(path=str(evidence / "owner-first-cycle.png"), full_page=False)
                assert not errors, errors[:3]

                request("/")
                assert sha256(request(image_path)).hexdigest() == image_digest
                request("/api/staff/owner/timecards", expected=401)
                request("/staff.dump", expected=404)
                if cycle == 1 or cycle % 10 == 0:
                    # Point only this disposable repository at an unavailable socket,
                    # then verify the same running server recovers after reconnection.
                    original_dsn = repository._database_url
                    try:
                        repository._database_url = "host=/tmp/trunks-soak-unavailable-socket dbname=postgres"
                        request("/api/staff/owner/overview", token=owner_token, expected=503)
                    finally:
                        repository._database_url = original_dsn
                    request("/api/staff/owner/overview", token=owner_token)
                if backup is not None:
                    backup.result(timeout=30)
                with psycopg.connect(dsn) as connection:
                    total, open_count, invalid = connection.execute(
                        "select count(*),count(*) filter(where clock_out_at is null),"
                        "count(*) filter(where clock_out_at<clock_in_at) from trunks_staff.timecards where organization_id=%s",
                        (organization,),
                    ).fetchone()
                    tips = connection.execute("select count(*) from trunks_staff.tip_reports where organization_id=%s",
                                              (organization,)).fetchone()[0]
                    connections, idle = connection.execute(
                        "select count(*),count(*) filter(where state='idle in transaction') from pg_stat_activity where datname='postgres'",
                    ).fetchone()
                    db_size = connection.execute("select pg_database_size('postgres')").fetchone()[0]
                assert (total, open_count, invalid, tips) == (cycle * 3, 0, 0, cycle * 2)
                assert idle == 0
                assert connections <= 8, "Unexpected accumulating database connections"
                usage = getrusage(RUSAGE_SELF)
                rss = usage.ru_maxrss / (2**20 if sys.platform == "darwin" else 1024)
                initial_rss = initial_rss or rss
                assert rss < 512, "Python process exceeded the 512 MiB endurance budget"
                sample = {"cycle": cycle, "elapsed_seconds": round(monotonic() - started, 2),
                          "timecards": total, "earnings_reports": tips, "peak_python_rss_mib": round(rss, 1),
                          "python_cpu_seconds": round(usage.ru_utime + usage.ru_stime, 2),
                          "db_connections": connections, "idle_transactions": idle, "database_bytes": db_size,
                          "http_statuses": counts, "p95_http_seconds": sorted(latencies)[int(.95*(len(latencies)-1))],
                          "p50_http_seconds": sorted(latencies)[int(.50*(len(latencies)-1))],
                          "p99_http_seconds": sorted(latencies)[int(.99*(len(latencies)-1))],
                          "max_http_seconds": max(latencies), "archive_sha256": archive_digest,
                          "owner_reauthentications": owner_reauthentications,
                          "pdf_pages": len(reader.pages), "browser_errors": len(errors),
                          "scheduled_write_failure_recoveries": failed_export_recoveries,
                          "browser_offline_recoveries": len(offline_recoveries),
                          "max_browser_offline_recovery_seconds": max(offline_recoveries, default=0),
                          "approved_image_loads": cycle,
                          "browser_contexts": len(browser.contexts),
                          "browser_pages": sum(len(context.pages) for context in browser.contexts),
                          "sample_log_bytes_before_append": (evidence/'samples.jsonl').stat().st_size
                              if (evidence/'samples.jsonl').exists() else 0}
                assert sample['browser_contexts'] == 1 and sample['browser_pages'] == 1
                with (evidence / "samples.jsonl").open("a") as output:
                    output.write(json.dumps(sample) + "\n")
                print(json.dumps(sample), flush=True)
                assert sample["p95_http_seconds"] < 2 and sample["max_http_seconds"] < 5
                if monotonic() - started >= seconds:
                    break
                sleep(min(interval, max(0, seconds - (monotonic() - started))))
            browser.close()
        # Restore the complete endurance dataset into another database. Compare
        # all persisted rows; sessions intentionally cannot survive the restore.
        with psycopg.connect(dsn) as connection:
            before_restore = staff_rows(connection)
            auth_users = connection.execute("select id from auth.users").fetchall()
        dump = evidence / "final-private-backup.dump"
        dump.touch(mode=0o600)
        subprocess.run(["pg_dump", "-h", socket, "-d", "postgres", "--schema=trunks_staff", "--format=custom",
                        *(f"--exclude-table-data=trunks_staff.{table}" for table in SESSION_TABLES),
                        "-f", str(dump)], check=True, capture_output=True)
        target = f"host={socket} dbname=staff_restore"
        initialize_target(socket, target, auth_users)
        subprocess.run(["pg_restore", "-h", socket, "-d", "staff_restore", "--exit-on-error", str(dump)],
                       check=True, capture_output=True)
        with psycopg.connect(target) as connection:
            recovered = staff_rows(connection)
        assert recovered.keys() == before_restore.keys()
        for table, values in before_restore.items():
            assert recovered[table] == ([] if table in SESSION_TABLES else values), f"Restore mismatch in {table}"
        restored = StaffRepository(target + " user=trunks_staff_test_login", require_tls=False,
                                   pin_lookup_key=repository._pin_lookup_key)
        first, last = now - timedelta(days=1), datetime.now(timezone.utc) + timedelta(days=1)
        assert timecards_csv(restored.owner_timecards(owner, first, last)) == timecards_csv(
            repository.owner_timecards(owner, first, last))
        assert restored.resolve_owner_session(owner_token) is None
        assert restored.sign_in_with_pin(staff[0][2], client_address="192.0.2.90")
        summary = {"result": "passed", "elapsed_seconds": monotonic() - started, "cycles": cycle,
                   "initial_peak_python_rss_mib": initial_rss, "last_sample": sample,
                   "restored_tables": len(recovered), "restore_equal": True, "restored_csv_equal": True,
                   "scheduled_write_failure_recoveries": failed_export_recoveries,
                   "browser_offline_recoveries": len(offline_recoveries),
                   "expected_offline_console_errors": len(expected_offline_console_errors),
                   "approved_image_loads": cycle,
                   "scope": "Local HTTP, Chromium Owner Console/PDF, real PostgreSQL; provider sign-in stubbed"}
        (evidence / "result.json").write_text(json.dumps(summary, indent=2))
        print(f"Endurance workload passed. Evidence: {evidence}", flush=True)
    except BaseException as error:
        try:
            page.screenshot(path=str(evidence / 'failed-browser.png'))
            (evidence / 'browser-failure.json').write_text(json.dumps({
                'page_errors': errors, 'message': page.locator('#owner-message').inner_text(),
                'login_visible': page.locator('#owner-login').is_visible(),
            }, indent=2))
        except Exception:
            pass
        (evidence / "result.json").write_text(json.dumps({"result": "failed", "cycle": cycle,
            "error_type": type(error).__name__, "elapsed_seconds": monotonic() - started}))
        raise
    finally:
        server.shutdown()
        thread.join(timeout=5)

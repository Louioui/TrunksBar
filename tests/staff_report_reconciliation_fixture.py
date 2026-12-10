"""Golden PostgreSQL -> API -> CSV -> Owner Console -> PDF comparisons.

Browser plugin not available; uses installed Playwright/Chrome. Only browser
provider sign-in is stubbed; the resulting Trunks session is checked by the DB.
"""

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO, StringIO
import json
from pathlib import Path
import secrets
import subprocess
from hashlib import sha256
from tempfile import mkdtemp
from threading import Barrier, Thread
from time import perf_counter
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from flask import Flask, send_from_directory
import psycopg
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
from werkzeug.serving import make_server

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_reports import PACIFIC, write_weekly_csv
from staff_repository import StaffRepository
from staff_soak_fixture import QuietHandler
from staff_restore_fixture import initialize_target, staff_rows, SESSION_TABLES

ROOT = Path(__file__).resolve().parents[1]


def check_report_reconciliation(socket, pdf_count=100):
    assert 1 <= pdf_count <= 100
    evidence = Path(mkdtemp(prefix="trunks-golden-reports-"))
    print(f"Golden report evidence: {evidence}", flush=True)
    dsn = f"host={socket} dbname=postgres"
    repository = StaffRepository(dsn + " user=trunks_staff_test_login", require_tls=False,
                                 pin_lookup_key=secrets.token_bytes(32))
    owner, organization, auth_session = uuid4(), uuid4(), uuid4()
    expected = {}
    with psycopg.connect(dsn) as connection:
        connection.execute("insert into auth.users values (%s)", (owner,))
        connection.execute("insert into auth.sessions values (%s,%s)", (auth_session, owner))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Golden ledger QA')", (organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Golden owner')",
                           (owner, organization))
    staff = []
    for index in range(50):
        role = ("Bartender", "Barback", "Security")[index % 3]
        employee = repository.create_employee(owner, f"TB-{9100+index}", f"QA Ledger {index:03d}", role)
        staff.append((employee, role))
        for shift_number in range(10):
            base = datetime(2026, 11, 30, 9 if shift_number % 2 == 0 else 22,
                            index, tzinfo=PACIFIC) + timedelta(days=shift_number // 2)
            shift_id, card = uuid4(), uuid4()
            repository.assign_shift(owner, employee, shift_id, role, base, base + timedelta(hours=4))
            start = base + timedelta(minutes=10 if shift_number == 2 else 0)
            end = base + timedelta(hours=4, minutes=-15 if shift_number == 3 else 0)
            has_report = role != "Security" and shift_number != 0
            pos = Decimal("0.00") if shift_number % 3 == 0 else Decimal("19.25")
            cash = Decimal("0.00") if shift_number % 3 == 0 else Decimal("2.75")
            barback = Decimal("0.00") if shift_number % 3 == 0 else Decimal("6.50")
            with psycopg.connect(dsn) as connection:
                connection.execute(
                    """insert into trunks_staff.timecards(id,organization_id,employee_id,schedule_id,shift_role,
                       clock_in_at,clock_out_at,scheduled_start_at,scheduled_end_at,source)
                       values (%s,%s,%s,%s,%s,%s,%s,%s,%s,'PIN')""",
                    (card, organization, employee, shift_id, role, start, end, base, base + timedelta(hours=4)),
                )
                if has_report:
                    connection.execute(
                        """insert into trunks_staff.tip_reports(organization_id,employee_id,timecard_id,report_date,
                           pos_tips,cash_tips,barback_earnings) values (%s,%s,%s,%s,%s,%s,%s)""",
                        (organization, employee, card, start.date(), pos if role == "Bartender" else Decimal(0),
                         cash if role == "Bartender" else Decimal(0), barback if role == "Barback" else None),
                    )
            corrected = len(expected) < 200
            if corrected:
                adjusted = start - timedelta(minutes=5)
                assert repository.correct_timecard(owner, card, start, end, adjusted, end, "Golden correction")
                start = adjusted
            expected[str(card)] = {
                "full_name": f"QA Ledger {index:03d}", "employee_code": f"TB-{9100+index}", "shift_role": role,
                "clock_in_at": start, "clock_out_at": end, "elapsed_seconds": int((end - start).total_seconds()),
                "pos_tips": pos if has_report and role == "Bartender" else None,
                "cash_tips": cash if has_report and role == "Bartender" else None,
                "barback_earnings": barback if has_report and role == "Barback" else None,
                "total_reported": pos + cash if has_report and role == "Bartender" else barback if has_report else None,
                "corrected": corrected,
            }
    with psycopg.connect(dsn) as connection:
        assert connection.execute("select count(*) from trunks_staff.schedules where organization_id=%s", (organization,)).fetchone() == (500,)
        assert connection.execute("select count(*) from trunks_staff.audit_events where organization_id=%s and action='timecard_corrected'",
                                  (organization,)).fetchone() == (200,)
        audits = connection.execute("select entity_id,metadata from trunks_staff.audit_events where organization_id=%s and action='timecard_corrected'",
                                    (organization,)).fetchall()
        for card, audit in audits:
            known = expected[str(card)]
            assert datetime.fromisoformat(audit["corrected_in"]) == known["clock_in_at"]
            assert datetime.fromisoformat(audit["previous_in"]) == known["clock_in_at"] + timedelta(minutes=5)
            assert datetime.fromisoformat(audit["previous_out"]) == known["clock_out_at"]
            assert audit["reason"] == "Golden correction"
    token = "own_" + secrets.token_urlsafe(32)
    assert repository.create_owner_session(owner, auth_session, token, datetime.now(timezone.utc) + timedelta(hours=2))
    app = Flask(__name__, template_folder=str(ROOT / "templates"))
    app.register_blueprint(staff_api(SupabaseOwnerAuth("https://golden.example.invalid", "synthetic", repository), repository))

    @app.get("/<path:path>")
    def asset(path):
        if path in ("style.css", "supabase-owner.css", "supabase-owner.js"):
            return send_from_directory(ROOT, path)
        if path.startswith("assets/"):
            return send_from_directory(ROOT / "assets", path[7:])
        return "", 404

    server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    route = "/api/staff/owner/timecards?from=2026-11-30&through=2026-12-06&include_csv=1"
    report_timings = []

    def report(_=None):
        started = perf_counter()
        with urlopen(Request(origin + route, headers={"Authorization": "Bearer " + token}), timeout=20) as response:
            assert response.status == 200 and response.headers["Cache-Control"] == "private, no-store"
            result = json.load(response)
        report_timings.append(perf_counter() - started)
        return result

    def normalize(text):
        return " ".join(text.split())

    try:
        snapshot = report()
        assert len(snapshot["timecards"]) == len(expected)
        for actual in snapshot["timecards"]:
            known = expected[actual["id"]]
            for key, value in known.items():
                observed = actual[key]
                if isinstance(value, datetime):
                    observed = datetime.fromisoformat(observed)
                elif isinstance(value, Decimal):
                    observed = Decimal(observed)
                assert observed == value, (actual["id"], key, observed, value)
        employee_rows = 0
        for index, (employee, role) in enumerate(staff):
            pin = str(790000 + index)
            assert repository.reset_employee_pin(owner, employee, pin)
            with urlopen(Request(origin + "/api/staff/team/sign-in", data=json.dumps({"pin": pin}).encode(),
                                 headers={"Content-Type": "application/json"}), timeout=10) as response:
                employee_token = json.load(response)["token"]
            with urlopen(Request(origin + "/api/staff/team/status", headers={"Authorization": "Bearer " + employee_token}),
                         timeout=10) as response:
                history = json.load(response)["recent_timecards"]
            assert len(history) == 10
            for item in history:
                known = expected[item["id"]]
                assert known["employee_code"] == f"TB-{9100+index}" and item["role"] == role
                assert datetime.fromisoformat(item["clock_in_at"]) == known["clock_in_at"]
                assert datetime.fromisoformat(item["clock_out_at"]) == known["clock_out_at"]
                total = None if item["total_reported"] is None else Decimal(item["total_reported"])
                assert total == known["total_reported"]
                employee_rows += 1
        assert employee_rows == 500
        csv_rows = list(csv.DictReader(StringIO(snapshot["csv"].lstrip("\ufeff"))))
        known_csv = {}
        for actual, exported in zip(snapshot["timecards"], csv_rows):
            known = expected[actual["id"]]
            assert exported["Employee"] == known["full_name"]
            assert exported["Employee ID"] == known["employee_code"]
            assert exported["Corrected"] == ("Yes" if known["corrected"] else "No")
            assert int(exported["Duration hours"]) * 3600 + int(exported["Duration minutes"]) * 60 == known["elapsed_seconds"]
            for key, column in (("pos_tips", "POS tips"), ("cash_tips", "Cash tips"), ("barback_earnings", "Barback earnings"),
                                ("total_reported", "Total reported")):
                assert exported[column] == ("" if known[key] is None else f"{known[key]:.2f}")
            known_csv[actual["id"]] = exported
        print("500 golden timecards and 200 corrections matched API and CSV values.", flush=True)

        tick = perf_counter()
        report_timings.clear()
        with ThreadPoolExecutor(max_workers=10) as workers:
            for response in workers.map(report, range(100)):
                assert response["csv"] == snapshot["csv"]
        timings = sorted(report_timings)
        assert len(timings) == 100
        latency = {"p50_seconds": timings[49], "p95_seconds": timings[94], "p99_seconds": timings[98], "max_seconds": timings[-1]}
        assert latency["p95_seconds"] < 2 and latency["max_seconds"] < 5
        print(f"100 HTTP owner reports/CSV responses at concurrency 10 passed in {perf_counter()-tick:.2f}s. "
              f"Latency {json.dumps(latency)} (executor queue excluded).", flush=True)

        def weekly(index):
            path, count = write_weekly_csv(repository, owner, evidence / f"weekly-{index}", today=date(2026, 12, 7))
            assert count == 500 and path.read_bytes() == snapshot["csv"].encode()
        with ThreadPoolExecutor(max_workers=10) as workers:
            list(workers.map(weekly, range(100)))
        print("100 weekly CSV files matched the Owner Console snapshot byte for byte.", flush=True)

        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1180, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/api/staff/owner/sign-in", lambda request: request.fulfill(json={"token": token}))
            page.goto(origin + "/api/staff/owner/console")
            assert page.title() == "Owner Console pilot | Trunks Bar"
            page.locator('[name="email"]').fill("golden@example.invalid")
            page.locator('[name="password"]').fill("synthetic-provider-login")
            page.locator("#owner-login button").click()
            page.wait_for_selector("#owner-dashboard:not([hidden])")
            form = page.locator("#owner-timecard-filter")
            form.locator('[name="from"]').fill("2026-11-30")
            form.locator('[name="through"]').fill("2026-12-06")
            form.locator('button[type="submit"]').click()
            page.wait_for_function("document.querySelectorAll('#owner-timecards tr').length === 500")
            expected_minutes = sum(row["elapsed_seconds"] for row in expected.values()) // 60
            summary = {"shifts": "500", "open": "0", "corrected": "200",
                       "hours": f"{expected_minutes // 60}h {expected_minutes % 60:02d}m"}
            for key in ("pos", "cash", "barback"):
                source_key = {"pos": "pos_tips", "cash": "cash_tips", "barback": "barback_earnings"}[key]
                total = sum((row[source_key] or Decimal(0) for row in expected.values()), Decimal(0))
                summary[key] = f"${total:,.2f}"
            for key, value in summary.items():
                assert page.locator(f"#owner-summary-{key}").inner_text() == value, (key, value)
            screen_rows = page.locator("#owner-timecards tr").evaluate_all(
                "rows => rows.map(row => [...row.cells].slice(0,-1).map(cell => cell.innerText))")
            for actual, rendered in zip(snapshot["timecards"], screen_rows):
                exported = known_csv[actual["id"]]
                amounts = ["—" if actual[key] is None else f"${Decimal(actual[key]):,.2f}"
                           for key in ("pos_tips", "cash_tips", "barback_earnings", "total_reported")]
                expected_cells = [exported["Employee"] + "\n" + exported["Employee ID"], exported["Role"],
                                  exported["Clock in (Pacific)"], exported["Clock out (Pacific)"],
                                  exported["Duration"], *amounts, exported["Record status"]]
                assert list(map(normalize, rendered)) == list(map(normalize, expected_cells)), (actual["id"], rendered, expected_cells)
            page.locator("#owner-report").scroll_into_view_if_needed()
            page.screenshot(path=str(evidence / "owner-golden-report.png"))
            page.emulate_media(media="print")
            page.evaluate("dispatchEvent(new Event('beforeprint'))")
            geometry = page.locator('.owner-print-page').evaluate_all("""pages => pages.map(page => {
                const bounds = page.getBoundingClientRect();
                const footer = page.querySelector('.owner-ledger-footer').getBoundingClientRect();
                const label = page.querySelector('.owner-ledger-page-number').getBoundingClientRect();
                return {footerInside: footer.left >= bounds.left-1 && footer.right <= bounds.right+1,
                    numberInside: label.left >= bounds.left-1 && label.right <= bounds.right+1,
                    rowsInside: [...page.querySelectorAll('tbody tr')].every(row => row.getBoundingClientRect().bottom <= footer.top)};
            })""")
            assert all(all(item.values()) for item in geometry), geometry
            pdf = page.pdf(format="Letter", landscape=True, print_background=True)
            reader = PdfReader(BytesIO(pdf))
            text = normalize(" ".join(part.extract_text() for part in reader.pages))
            assert all(part.extract_text().strip() for part in reader.pages)
            for row in screen_rows:
                assert normalize(" ".join(row)) in text, row
            (evidence / "golden-full-ledger.pdf").write_bytes(pdf)
            print(f"500 screen rows matched CSV cells and rendered PDF text across {len(reader.pages)} pages.", flush=True)
            page.emulate_media(media="screen")
            # Repeated generation uses an explicitly filtered 10-row report.
            form.locator('[name="employee_id"]').select_option(str(staff[0][0]))
            form.locator('button[type="submit"]').click()
            page.wait_for_function("document.querySelectorAll('#owner-timecards tr').length === 10")
            parallel_reports=[]
            with ThreadPoolExecutor(max_workers=1) as simultaneous_csv:
                for index in range(pdf_count):
                    page.emulate_media(media="print")
                    page.evaluate("dispatchEvent(new Event('beforeprint'))")
                    gate=Barrier(2,timeout=10)
                    def csv_during_pdf():
                        gate.wait()
                        started=perf_counter()
                        response=report()
                        assert response['csv']==snapshot['csv']
                        return (started,perf_counter())
                    pending_csv=simultaneous_csv.submit(csv_during_pdf)
                    pdf_started=perf_counter()
                    gate.wait()
                    data = page.pdf(format="Letter", landscape=True, print_background=True)
                    pdf_finished=perf_counter()
                    csv_started,csv_finished=pending_csv.result(timeout=20)
                    assert csv_started<pdf_finished and csv_finished>pdf_started,'CSV and PDF jobs did not overlap'
                    parallel_reports.append({'pair':index+1,'csv_seconds':csv_finished-csv_started,
                        'pdf_seconds':pdf_finished-pdf_started,'overlap_seconds':min(pdf_finished,csv_finished)-max(pdf_started,csv_started)})
                    document = PdfReader(BytesIO(data))
                    flattened = normalize(" ".join(part.extract_text() for part in document.pages))
                    # The selected employee's name also appears in the report scope.
                    # Count the name+ID row identity, not that legitimate heading.
                    assert flattened.count("QA Ledger 000 TB-9100") == 10 and "QA Ledger 001" not in flattened
                    assert all(part.extract_text().strip() for part in document.pages)
                    page.emulate_media(media="screen")
                    if (index + 1) % 10 == 0:
                        print(f"Concurrent CSV/filtered PDF generations: {index+1}/{pdf_count} passed.", flush=True)
            (evidence/'csv-pdf-overlap.json').write_text(json.dumps(parallel_reports,indent=2))
            assert not errors, errors
            browser.close()
        with psycopg.connect(dsn) as connection:
            before_restore = staff_rows(connection)
            auth_users = connection.execute("select id from auth.users").fetchall()
        dump = evidence / "golden-private-backup.dump"
        dump.touch(mode=0o600)
        subprocess.run(["pg_dump", "-h", socket, "-d", "postgres", "--schema=trunks_staff", "--format=custom",
                        *(f"--exclude-table-data=trunks_staff.{table}" for table in SESSION_TABLES),
                        "-f", str(dump)], check=True, capture_output=True)
        target = f"host={socket} dbname=staff_restore"
        initialize_target(socket, target, auth_users)
        subprocess.run(["pg_restore", "-h", socket, "-d", "staff_restore", "--exit-on-error", str(dump)],
                       check=True, capture_output=True)
        with psycopg.connect(target) as connection:
            restored_rows = staff_rows(connection)
        assert restored_rows.keys() == before_restore.keys()
        for table, values in before_restore.items():
            assert restored_rows[table] == ([] if table in SESSION_TABLES else values), table
        restored = StaffRepository(target + " user=trunks_staff_test_login", require_tls=False,
                                   pin_lookup_key=repository._pin_lookup_key)
        restored_path, restored_count = write_weekly_csv(restored, owner, evidence / "restored-weekly", today=date(2026, 12, 7))
        assert restored_count == 500 and restored_path.read_bytes() == snapshot["csv"].encode()
        assert restored.resolve_owner_session(token) is None
        assert restored.team_clock_status(employee_token) is None
        fresh_employee = restored.sign_in_with_pin("790049", client_address="192.0.2.99")
        assert fresh_employee and len(restored.team_clock_status(fresh_employee)["recent_timecards"]) == 10
        print("Restored all persisted tables, corrections and audit rows; the 500-row weekly CSV matched.", flush=True)
        (evidence / "result.json").write_text(json.dumps({"result": "passed", "golden_timecards": 500,
            "scheduled_shifts": 500, "corrections": 200, "http_csv_reports": 100, "owner_concurrency": 10,
            "weekly_csv_files": 100, "full_ledger_rows": 500, "filtered_pdf_generations": pdf_count,
            "full_ledger_pages": len(reader.pages), "restored_tables": len(restored_rows),
            "employee_summary_rows": employee_rows,
            "csv_pdf_overlapping_pairs": len(parallel_reports),
            "owner_http_latency": latency,
            "restored_csv_sha256": sha256(restored_path.read_bytes()).hexdigest(), "restore_equal": True}, indent=2))
        print(f"Golden report reconciliation passed. Evidence: {evidence}", flush=True)
    finally:
        server.shutdown()
        thread.join(timeout=5)

"""Independently reconcile second-bearing shifts, visible totals and PDF/CSV."""
import csv
from datetime import datetime,timedelta,timezone
from io import BytesIO,StringIO
import json
from pathlib import Path
import re
import secrets
from tempfile import mkdtemp
from threading import Thread
from uuid import uuid4

from flask import Flask,send_from_directory
import psycopg
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
from werkzeug.serving import make_server

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository
from staff_soak_fixture import QuietHandler

ROOT=Path(__file__).resolve().parents[1]

def seconds_in_label(value):
    match=re.fullmatch(r'(\d+)h (\d+)m(?: (\d+)s)?',value)
    assert match,('Unrecognized duration',value)
    return int(match[1])*3600+int(match[2])*60+int(match[3] or 0)

def check_report_precision(dsn):
    evidence=Path(mkdtemp(prefix='trunks-report-precision-'))
    print(f'Report precision evidence: {evidence}',flush=True)
    repo=StaffRepository(dsn+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=secrets.token_bytes(32))
    owner,organization,provider=uuid4(),uuid4(),uuid4()
    with psycopg.connect(dsn) as db:
        db.execute('insert into auth.users values (%s)',(owner,))
        db.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic report precision')",(organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",(owner,organization))
    token='own_'+secrets.token_urlsafe(32)
    assert repo.create_owner_session(owner,provider,token,datetime.now(timezone.utc)+timedelta(minutes=20))
    employee=repo.create_employee(owner,'TB-9849','Synthetic precise worker','Security')
    lengths=[59,59,7199,3601]
    with psycopg.connect(dsn) as db:
        for index,seconds in enumerate(lengths):
            start=datetime(2026,11,30,22,0,tzinfo=timezone.utc)+timedelta(days=index)
            db.execute("insert into trunks_staff.timecards(id,organization_id,employee_id,shift_role,clock_in_at,clock_out_at,source) values (%s,%s,%s,'Security',%s,%s,'PIN')",
                       (uuid4(),organization,employee,start,start+timedelta(seconds=seconds)))
    app=Flask(__name__,template_folder=str(ROOT/'templates'))
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://synthetic.example.invalid','synthetic',repo),repo))
    @app.get('/<path:name>')
    def asset(name):
        if name in ('style.css','supabase-owner.css','supabase-owner.js'):return send_from_directory(ROOT,name)
        if name.startswith('assets/'):return send_from_directory(ROOT/'assets',name[7:])
        return '',404
    server=make_server('127.0.0.1',0,app,threaded=True,request_handler=QuietHandler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        report=app.test_client().get('/api/staff/owner/timecards?from=2026-11-30&through=2026-12-06&include_csv=1',
            headers={'Authorization':'Bearer '+token}).json
        assert sorted(row['elapsed_seconds'] for row in report['timecards'])==sorted(lengths)
        csv_rows=list(csv.DictReader(StringIO(report['csv'].lstrip('\ufeff'))))
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            page=browser.new_page(viewport={'width':1180,'height':900})
            page.route('**/api/staff/owner/sign-in',lambda route:route.fulfill(json={'token':token}))
            page.goto(f'http://127.0.0.1:{server.server_port}/api/staff/owner/console')
            page.locator('#owner-login [name=email]').fill('synthetic@example.invalid')
            page.locator('#owner-login [name=password]').fill('synthetic-provider-exchange')
            page.locator('#owner-login button').click()
            page.locator('#owner-dashboard').wait_for(state='visible')
            form=page.locator('#owner-timecard-filter')
            form.locator('[name=from]').fill('2026-11-30');form.locator('[name=through]').fill('2026-12-06')
            form.locator('button[type=submit]').click()
            page.wait_for_function("document.querySelectorAll('#owner-timecards tr').length===4")
            summary=page.locator('#owner-summary-hours').inner_text()
            visible=[row[4] for row in page.locator('#owner-timecards tr').evaluate_all('rows=>rows.map(row=>[...row.cells].map(cell=>cell.innerText))')]
            observed={'expected_total_seconds':sum(lengths),'screen_summary':summary,'screen_rows':visible,'csv_rows':[row['Duration'] for row in csv_rows]}
            (evidence/'observed.json').write_text(json.dumps(observed,indent=2))
            page.screenshot(path=str(evidence/'precision-owner.png'))
            assert seconds_in_label(summary)==sum(seconds_in_label(value) for value in visible),('Visible report total differs from the sum of its visible rows',observed)
            assert seconds_in_label(summary)==sum(lengths),('Duration display loses recorded seconds',observed)
            assert sum(seconds_in_label(row['Duration']) for row in csv_rows)==sum(lengths)
            assert sum(int(row['Elapsed seconds']) for row in csv_rows)==sum(lengths)
            page.emulate_media(media='print');page.evaluate("dispatchEvent(new Event('beforeprint'))")
            pdf=page.pdf(format='Letter',landscape=True,print_background=True)
            (evidence/'precision-ledger.pdf').write_bytes(pdf)
            text=' '.join(' '.join(item.extract_text().split()) for item in PdfReader(BytesIO(pdf)).pages)
            assert summary in text
            for value in visible:assert value in text
            browser.close()
        (evidence/'result.json').write_text(json.dumps({'result':'passed',**observed},indent=2))
        print('Exact second-bearing durations match database, screen rows/summary, CSV and PDF.',flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','error':str(error)},indent=2))
        raise
    finally:server.shutdown();thread.join(timeout=5)

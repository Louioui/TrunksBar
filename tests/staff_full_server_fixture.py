"""Exercise the actual server middleware, HTTPS pages and disposable staff DB.

Only the external identity-provider password exchange is substituted. Owner PIN
validation, stored sessions, authorization, punches, rendering and reports remain
real. The self-signed certificate is accepted only by this local browser context.
"""
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import mkdtemp
from threading import Thread
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
from werkzeug.serving import make_server

from staff_soak_fixture import QuietHandler


def check_full_server(dsn):
    evidence=Path(mkdtemp(prefix='trunks-full-server-'))
    print(f'Full HTTPS server evidence: {evidence}',flush=True)
    state=evidence/'private-state';state.mkdir(mode=0o700)
    environment={key:value for key,value in os.environ.items()
                 if not key.startswith(('TRUNKS_','SUPABASE_','PG'))}
    environment.update(TRUNKS_STATE=str(state),TRUNKS_ENV='test',TRUNKS_SUPABASE_API='1',TRUNKS_STAFF_ONLY='1',
        SUPABASE_URL='https://synthetic-auth.example.invalid',SUPABASE_ANON_KEY='synthetic-public-key',
        TRUNKS_PUBLIC_URL='https://synthetic.example.invalid',TRUNKS_STAFF_DATABASE_URL=dsn+' user=trunks_staff_test_login',
        TRUNKS_STAFF_PIN_LOOKUP_KEY=secrets.token_hex(32),TRUNKS_TRUST_LOOPBACK_PROXY='1',
        TRUNKS_STAFF_REPORT_DIR=str(evidence/'private-archives'))
    owner,organization=uuid4(),uuid4()
    owner_pin='7953216840'
    environment.update(TRUNKS_STAFF_OWNER_ID=str(owner),TRUNKS_STAFF_OWNER_EMAIL='synthetic@example.invalid',
                       TRUNKS_STAFF_OWNER_AUTH_PASSWORD=secrets.token_urlsafe(32))
    with patch.dict(os.environ,environment,clear=True):
        import server
    app=server.app;repo=server.repository
    with psycopg.connect(dsn) as db:
        db.execute('insert into auth.users values (%s)',(owner,))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic HTTPS business')",(organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic HTTPS owner')",(owner,organization))
    from staff_repository import StaffRepository
    admin=StaffRepository(dsn,require_tls=False,pin_lookup_key=environment['TRUNKS_STAFF_PIN_LOOKUP_KEY'].encode())
    assert admin.reset_owner_pin(owner,owner_pin)
    employee=repo.create_employee(owner,'TB-9891','Synthetic HTTPS bartender','Bartender')
    employee_pin='798911';assert repo.reset_employee_pin(owner,employee,employee_pin)
    now=datetime.now(timezone.utc)
    repo.assign_shift(owner,employee,uuid4(),'Bartender',now-timedelta(hours=1),now+timedelta(hours=3))
    checks=[];tokens=[]
    def provider_exchange(email,password,*,pin_version=None):
        # This stands in for the external Auth response; it does not bypass the
        # real owner PIN comparison, rate limiter or subsequent stored session.
        assert email==environment['TRUNKS_STAFF_OWNER_EMAIL']
        assert password==environment['TRUNKS_STAFF_OWNER_AUTH_PASSWORD']
        provider=uuid4()
        with psycopg.connect(dsn) as db:
            db.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
        token='own_'+secrets.token_urlsafe(32)
        assert repo.create_owner_session(owner,provider,token,datetime.now(timezone.utc)+timedelta(minutes=20),pin_version=pin_version)
        tokens.append(token);return token
    client=app.test_client()
    for remote,forwarded,secure_expected in [('192.0.2.20',True,False),('127.0.0.1',False,False),('127.0.0.1',True,True)]:
        response=client.get('/api/staff/owner/console',base_url='http://localhost',
            headers={'X-Forwarded-Proto':'https'} if forwarded else {},environ_overrides={'REMOTE_ADDR':remote})
        assert response.status_code==(200 if secure_expected else 403)
        checks.append({'insecure_staff_request':'accepted only behind opted-in loopback HTTPS proxy' if secure_expected else 'denied',
                       'peer':'loopback' if remote=='127.0.0.1' else 'non-loopback','forwarded_https':forwarded})
    for path in ('/api/staff/owner/overview','/api/staff/owner/timecards','/api/staff/owner/weekly-csv','/api/staff/team/status'):
        response=client.get(path,base_url='https://localhost',headers={'Cookie':'owner=synthetic; staff=true'})
        assert response.status_code==401
        assert response.headers['Cache-Control']=='private, no-store'
        assert 'Synthetic HTTPS' not in response.get_data(as_text=True)
        checks.append({'resource':path,'cookie_only_authorization':'denied'})
    for path in ('/backup.sql','/private-archives/weekly.csv','/.env','/staff_repository.py'):
        response=client.get(path,base_url='https://localhost')
        assert response.status_code==404
    response=client.options('/api/staff/owner/overview',base_url='https://localhost',headers={'Origin':'https://unrelated.example.invalid'})
    assert 'Access-Control-Allow-Origin' not in response.headers
    checks.append({'cross_origin_read':'no CORS grant','private_files_denied':4})
    certificate=evidence/'localhost.crt';key=evidence/'localhost.key'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),
        '-out',str(certificate),'-days','1','-subj','/CN=localhost'],check=True,capture_output=True)
    key.chmod(0o600)
    httpd=make_server('127.0.0.1',0,app,threaded=True,request_handler=QuietHandler,ssl_context=(str(certificate),str(key)))
    thread=Thread(target=httpd.serve_forever,daemon=True);thread.start()
    origin=f'https://127.0.0.1:{httpd.server_port}'
    unexpected=[];expected_console=[];logs=StringIO();handler=logging.StreamHandler(logs);app.logger.addHandler(handler)
    try:
        with patch.object(server.owner_auth,'_sign_in',provider_exchange),sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            context=browser.new_context(ignore_https_errors=True,viewport={'width':1180,'height':900},timezone_id='Asia/Tokyo')
            context.add_init_script("""(() => {
              const OriginalDate = Date;
              class SkewedDate extends OriginalDate {
                constructor(...values) { super(...(values.length ? values : [OriginalDate.now() + 172800000])); }
                static now() { return OriginalDate.now() + 172800000; }
              }
              window.Date = SkewedDate;
            })();""")
            context.on('page',lambda page:page.on('pageerror',lambda error:unexpected.append(str(error))))
            page=context.new_page()
            def console_message(entry):
                if entry.type!='error':return
                if '400 (BAD REQUEST)' in entry.text and entry.location.get('url','').endswith('/api/staff/owner/schedules'):
                    expected_console.append(entry.text)
                else:unexpected.append(entry.text)
            page.on('console',console_message)
            response=page.goto(origin+'/api/staff/owner/console')
            assert response.status==200
            headers=response.all_headers()
            assert headers['x-frame-options']=='DENY' and headers['x-content-type-options']=='nosniff'
            assert "frame-ancestors 'none'" in headers['content-security-policy']
            assert "script-src 'self' 'nonce-" in headers['content-security-policy']
            assert "style-src 'self'" in headers['content-security-policy']
            assert 'no-store' in headers['cache-control']
            page.locator('#owner-login [name=pin]').fill(owner_pin)
            page.locator('#owner-login button').click()
            page.locator('#owner-dashboard').wait_for(state='visible')
            assert 'Synthetic HTTPS bartender' in page.locator('#owner-employees').inner_text()
            worker=context.new_page()
            worker_response=worker.goto(origin+'/api/staff/team/clock')
            assert worker_response.status==200
            worker.locator('#pin-form [name=pin]').fill(employee_pin)
            worker.locator('#pin-form button').click()
            worker.locator('#clock-session').wait_for(state='visible')
            worker.wait_for_function("()=>document.querySelector('#employee-name').textContent==='Synthetic HTTPS bartender · TB-9891'")
            assert worker.locator('#punch-action').inner_text()=='Clock in'
            worker.locator('#punch-action').click()
            worker.wait_for_function("()=>document.querySelector('#clock-message').textContent.includes('Clock-in saved')")
            worker.locator('#pin-form [name=pin]').fill(employee_pin)
            worker.locator('#pin-form button').click()
            worker.wait_for_function("()=>document.querySelector('#punch-action').textContent==='Clock out'")
            worker.locator('[name=pos_tips]').fill('12.25')
            worker.locator('[name=cash_tips]').fill('3.50')
            worker.locator('#punch-action').click()
            worker.wait_for_function("()=>document.querySelector('#clock-message').textContent.includes('Clock-out saved')")
            page.reload();page.locator('#owner-login [name=pin]').fill(owner_pin)
            page.locator('#owner-login button').click()
            page.wait_for_function("()=>document.querySelectorAll('#owner-timecards tr').length===1")
            assert '$12.25' in page.locator('#owner-timecards').inner_text()
            assert '$3.50' in page.locator('#owner-timecards').inner_text()
            page.emulate_media(media='print');page.evaluate("dispatchEvent(new Event('beforeprint'))")
            pdf=page.pdf(format='Letter',landscape=True,print_background=True)
            (evidence/'https-pride-ledger.pdf').write_bytes(pdf)
            text=' '.join(' '.join(item.extract_text().split()) for item in PdfReader(BytesIO(pdf)).pages)
            assert all(value in text for value in ('Synthetic HTTPS bartender','12.25','3.50','15.75'))
            page.emulate_media(media='screen')
            check_calendar_ui(page,repo,owner,dsn,checks)
            assert len(expected_console)==2,expected_console
            assert not unexpected,unexpected
            browser.close()
        with psycopg.connect(dsn) as db:
            assert db.execute('select count(*) from trunks_staff.timecards where employee_id=%s and clock_out_at is not null',(employee,)).fetchone()[0]==1
            clock_in,clock_out=db.execute('select clock_in_at,clock_out_at from trunks_staff.timecards where employee_id=%s',(employee,)).fetchone()
            assert now<=clock_in<=clock_out<=datetime.now(timezone.utc)
            assert db.execute('select pos_tips,cash_tips from trunks_staff.tip_reports where employee_id=%s',(employee,)).fetchone()==(12.25,3.5)
        assert not any(value in logs.getvalue() for value in (owner_pin,employee_pin,*tokens,environment['TRUNKS_STAFF_OWNER_AUTH_PASSWORD']))
        checks.append({'actual_https_owner_and_employee_browser':'passed','database_timecards':1,
                       'pos_tips':'12.25','cash_tips':'3.50','pdf_total':'15.75','unexpected_browser_errors':unexpected,
                       'browser_time_zone':'Asia/Tokyo','browser_clock_skew_hours':48,'punch_instants':'within actual server request interval'})
        (evidence/'result.json').write_text(json.dumps({'result':'passed','checks':checks,
            'expected_invalid_calendar_responses':len(expected_console),
            'scope':'Actual server.py middleware and local self-signed HTTPS; external provider exchange only substituted; not production ingress validation'},indent=2))
        print('Full HTTPS middleware, owner PIN, employee punches and Pride Ledger passed.',flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','checks':checks,'error':str(error),'browser_errors':unexpected},indent=2))
        raise
    finally:
        app.logger.removeHandler(handler);httpd.shutdown();thread.join(timeout=5)


def check_calendar_ui(page,repo,owner,dsn,checks):
    """Pacific wall-time forms remain independent of Tokyo/skewed client time."""
    pacific=ZoneInfo('America/Los_Angeles')
    cases=[('month end overnight','2027-01-31T22:00','2027-02-01T02:00',4),
           ('year end overnight','2027-12-31T22:00','2028-01-01T02:00',4),
           ('leap day','2028-02-29T18:00','2028-02-29T22:00',4),
           ('spring DST jump','2027-03-14T01:30','2027-03-14T03:30',1),
           ('fall DST repeat boundary','2027-11-07T00:30','2027-11-07T02:30',3),
           ('nonexistent spring time','2027-03-14T02:30','2027-03-14T03:30',None),
           ('ambiguous fall time','2027-11-07T01:30','2027-11-07T02:30',None)]
    for index,(label,start,end,hours) in enumerate(cases):
        employee=repo.create_employee(owner,f'TB-{9850+index}',f'Synthetic calendar {index}','Security')
        page.locator('#owner-refresh').click()
        form=page.locator('#owner-schedule')
        form.locator('[name=employee_id]').select_option(str(employee))
        form.locator('[name=role]').select_option('Security')
        form.locator('[name=starts_at]').fill(start)
        form.locator('[name=ends_at]').fill(end)
        with page.expect_response('**/api/staff/owner/schedules') as pending:
            form.locator('button').click()
        response=pending.value
        assert response.status==(400 if hours is None else 200),(label,response.status)
        with psycopg.connect(dsn) as db:
            # Report adaptation must not depend on the connection's display zone.
            db.execute("set time zone 'Asia/Tokyo'")
            rows=db.execute('select starts_at,ends_at from trunks_staff.schedules where employee_id=%s',(employee,)).fetchall()
        if hours is None:
            assert rows==[]
            assert form.locator('[name=starts_at]').input_value()==start
            assert form.locator('[name=ends_at]').input_value()==end
        else:
            assert len(rows)==1
            expected_start=datetime.fromisoformat(start).replace(tzinfo=pacific).astimezone(timezone.utc)
            expected_end=datetime.fromisoformat(end).replace(tzinfo=pacific).astimezone(timezone.utc)
            assert rows[0]==(expected_start,expected_end)
            assert (rows[0][1]-rows[0][0]).total_seconds()==hours*3600
        checks.append({'calendar_case':label,'result':'rejected without write; draft preserved' if hours is None else 'exact stored instants',
                       'real_elapsed_hours':hours,'browser_zone':'Asia/Tokyo','database_session_zone':'Asia/Tokyo'})

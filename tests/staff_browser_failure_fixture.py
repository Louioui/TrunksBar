"""Browser failure injection against real disposable staff HTTP routes/database."""

import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from threading import Thread
from uuid import uuid4

from flask import Flask, send_from_directory
from playwright.async_api import async_playwright
import psycopg
from werkzeug.serving import make_server

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository
from staff_soak_fixture import QuietHandler

ROOT=Path(__file__).resolve().parents[1]


def check_browser_failures(dsn, viewport_width=390):
    assert viewport_width in (390, 768, 1024, 1180), viewport_width
    evidence=Path(mkdtemp(prefix='trunks-browser-failures-'))
    print(f'Browser failure evidence: {evidence}',flush=True)
    repository=StaffRepository(dsn+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=secrets.token_bytes(32))
    owner,organization=uuid4(),uuid4()
    other_owner,other_organization=uuid4(),uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute('insert into auth.users values (%s)',(owner,))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic browser failures')",(organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",(owner,organization))
        connection.execute('insert into auth.users values (%s)',(other_owner,))
        connection.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic other browser business')",(other_organization,))
        connection.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic other owner')",(other_owner,other_organization))
    bartender=repository.create_employee(owner,'TB-8801','Synthetic browser bartender','Bartender')
    assert repository.reset_employee_pin(owner,bartender,'788001')
    app=Flask(__name__,template_folder=str(ROOT/'templates'))
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://browser-failures.example.invalid','synthetic',repository),
                                     repository,owner_pin_only=True))
    @app.get('/<path:path>')
    def asset(path):
        if path in ('style.css','supabase-owner.css','supabase-owner.js','supabase-clock.js'):
            return send_from_directory(ROOT,path)
        if path.startswith('assets/'):
            return send_from_directory(ROOT/'assets',path[7:])
        if path=='favicon.ico':
            return '',204
        return '',404
    server=make_server('127.0.0.1',0,app,threaded=True,request_handler=QuietHandler)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    errors=[]
    owner_tokens=[]
    login_subject=[owner]
    console_errors=[]
    cases=[]

    async def run():
        async with async_playwright() as p:
            browser=await p.chromium.launch(channel='chrome',headless=True)
            page=await browser.new_page(viewport={'width':viewport_width,'height':850})
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.on('console',lambda entry:console_errors.append(entry.text) if entry.type=='error' else None)
            async def owner_login(route):
                provider_session=uuid4()
                with psycopg.connect(dsn) as connection:
                    connection.execute('insert into auth.sessions values (%s,%s)',(provider_session,login_subject[0]))
                token='own_'+secrets.token_urlsafe(32)
                assert repository.create_owner_session(login_subject[0],provider_session,token,datetime.now(timezone.utc)+timedelta(minutes=20))
                owner_tokens.append(token)
                await route.fulfill(json={'token':token})
            await page.route('**/api/staff/owner/sign-in',owner_login)
            await page.goto(f'http://127.0.0.1:{server.server_port}/api/staff/owner/console')
            assert await page.title()=='Owner Console pilot | Trunks Bar'
            for key in ('employees','report_employees','updates','schedules','coverage','audit'):
                def incomplete_overview(field):
                    async def handle(route):
                        response=await route.fetch()
                        payload=await response.json()
                        payload[field]=[{}]
                        await route.fulfill(status=200,json=payload)
                    return handle
                await page.route('**/api/staff/owner/overview',incomplete_overview(key),times=1)
                await page.locator('#owner-login [name=pin]').fill('7943216851')
                await page.locator('#owner-login button').click()
                await page.wait_for_function("!document.querySelector('#owner-login button').disabled")
                assert await page.locator('#owner-login').is_visible(),('Structurally incomplete overview was accepted as a signed-in dashboard',key)
                assert 'could not confirm' in (await page.locator('#owner-message').inner_text()).lower()
                assert 'undefined' not in await page.locator('#owner-employees').inner_text()
            cases.append('structurally incomplete owner overview cannot open a misleading dashboard')
            await page.locator('#owner-login [name=pin]').fill('7943216851')
            await page.locator('#owner-login button').click()
            await page.wait_for_selector('#owner-dashboard:not([hidden])')
            # Discoverability/readability smoke checks on the authenticated view.
            cdp=await page.context.new_cdp_session(page)
            for width in (320,768,1180):
                await page.set_viewport_size({'width':width,'height':900})
                await page.evaluate("document.documentElement.style.fontSize='200%'")
                assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),('Owner view overflows with larger text',width)
                tree=(await cdp.send('Accessibility.getFullAXTree'))['nodes']
                unnamed=[node.get('role',{}).get('value') for node in tree if not node.get('ignored')
                    and node.get('role',{}).get('value') in ('link','button','textbox','searchbox','combobox')
                    and not node.get('name',{}).get('value','').strip()]
                assert not unnamed,('Owner controls missing accessible names',unnamed)
                await page.screenshot(path=str(evidence/f'owner-large-text-{width}.png'))
            await page.evaluate("document.documentElement.style.fontSize=''")
            await page.set_viewport_size({'width':viewport_width,'height':850})
            assert page.viewport_size['width'] == viewport_width
            cases.append('authenticated owner controls have accessible names and no document overflow at 200% text across 320/768/1180px')
            access=page.locator('#owner-reset-pin')
            await access.locator('[name=employee_id]').select_option(str(bartender))
            await access.locator('summary').click()
            await access.locator('[name=pin]').fill('789901')
            def pin_state():
                with psycopg.connect(dsn) as connection:
                    return connection.execute('select pin_hash from trunks_staff.employee_pin_credentials where employee_id=%s',(bartender,)).fetchone()
            before_pin=pin_state()
            cancelled_dialogs=[]
            async def cancel_pin_reset(dialog):
                cancelled_dialogs.append(dialog.message)
                await dialog.dismiss()
            page.on('dialog',cancel_pin_reset)
            await access.locator('[name=pin]').press('Enter')
            await page.wait_for_function("!document.querySelector('#owner-reset-pin button[type=submit]').disabled")
            assert pin_state()==before_pin,'Pressing Enter reset a PIN without a separate confirmation'
            assert len(cancelled_dialogs)==1 and 'PIN' in cancelled_dialogs[0]
            page.remove_listener('dialog',cancel_pin_reset)
            await access.locator('[name=pin]').fill('789901')
            async def accept_pin_reset(dialog):
                assert 'Synthetic browser bartender' in dialog.message and 'sessions' in dialog.message
                await dialog.accept()
            page.once('dialog',accept_pin_reset)
            await access.locator('button[type=submit]').click()
            await page.locator('#owner-access-message').get_by_text('New PIN saved.',exact=False).wait_for()
            assert pin_state()!=before_pin
            assert repository.sign_in_with_pin('789901',client_address='192.0.2.93')
            assert repository.reset_employee_pin(owner,bartender,'788001')
            await page.locator('#owner-refresh').click()
            cases.append('Enter only opens a PIN-reset confirmation; cancellation preserves access and explicit confirmation changes it')
            form=page.locator('#owner-add-employee')
            async def fill(code):
                await form.locator('[name=full_name]').fill('Synthetic pending employee')
                await form.locator('[name=employee_code]').fill(code)
                await form.locator('[name=role]').select_option('Security')
            def employee_count(code):
                with psycopg.connect(dsn) as connection:
                    return connection.execute('select count(*) from trunks_staff.employees where organization_id=%s and employee_code=%s',(organization,code)).fetchone()[0]
            async def malformed(route):
                response=await route.fetch()
                assert response.status==201
                await route.fulfill(status=201,content_type='application/json',body='{broken')
            await page.route('**/api/staff/owner/employees',malformed,times=1)
            await fill('TB-8802')
            await form.locator('button').click()
            await page.wait_for_function("!document.querySelector('#owner-add-employee button').disabled")
            feedback=await page.locator('#owner-message').inner_text()
            assert 'confirm' in feedback.lower() and 'refresh' in feedback.lower(),('Malformed reply exposed an unclear parser error',feedback)
            assert await form.locator('[name=employee_code]').input_value()=='TB-8802'
            assert employee_count('TB-8802')==1
            await page.locator('#owner-refresh').click()
            await page.locator('#owner-employees').get_by_text('Synthetic pending employee',exact=False).wait_for()
            assert employee_count('TB-8802')==1
            cases.append('malformed successful owner reply: saved record discovered once after refresh')
            await page.locator('#owner-message').scroll_into_view_if_needed()
            await page.screenshot(path=str(evidence/'owner-malformed-recovered.png'))

            for index,payload in enumerate((None,[],{},True),10):
                def invalid_receipt(value):
                    async def handle(route):
                        response=await route.fetch()
                        assert response.status==201
                        await route.fulfill(status=201,content_type='application/json',body=json.dumps(value))
                    return handle
                code=f'TB-{8800+index}'
                await page.route('**/api/staff/owner/employees',invalid_receipt(payload),times=1)
                await fill(code)
                await form.locator('button').click()
                await page.wait_for_function("!document.querySelector('#owner-add-employee button').disabled")
                feedback=await page.locator('#owner-message').inner_text()
                assert 'could not confirm' in feedback.lower(),feedback
                assert await form.locator('[name=employee_code]').input_value()==code
                assert employee_count(code)==1
            cases.append('null/array/empty-object/boolean successful replies cannot falsely confirm or clear the employee form')

            for delay,code in ((5,'TB-8803'),(30,'TB-8804')):
                started=asyncio.Event()
                def delayed_response(seconds):
                    async def delayed(route):
                        response=await route.fetch()
                        assert response.status==201
                        started.set()
                        await asyncio.sleep(seconds)
                        try:
                            await route.fulfill(response=response)
                        except Exception:
                            # The deliberate 30s response arrives after the 12s
                            # browser timeout. Its committed record remains real.
                            if seconds!=30:
                                raise
                    return delayed
                await page.route('**/api/staff/owner/employees',delayed_response(delay),times=1)
                await fill(code)
                await form.locator('button').click()
                await started.wait()
                assert await form.locator('button').is_disabled()
                await page.wait_for_function("!document.querySelector('#owner-add-employee button').disabled",timeout=18000)
                assert employee_count(code)==1
                if delay==30:
                    assert 'No confirmation' in await page.locator('#owner-message').inner_text()
                    assert await form.locator('[name=employee_code]').input_value()==code
                    await page.locator('#owner-refresh').click()
                cases.append(f'{delay}s successful owner response: exactly one record and safe waiting/timeout state')

            await fill('TB-8895')
            await page.context.set_offline(True)
            await form.locator('button').click()
            await page.wait_for_function("!document.querySelector('#owner-add-employee button').disabled")
            assert 'connection' in (await page.locator('#owner-message').inner_text()).lower()
            assert await form.locator('[name=employee_code]').input_value()=='TB-8895'
            assert employee_count('TB-8895')==0
            await page.context.set_offline(False)
            await form.locator('button').click()
            await page.wait_for_function("!document.querySelector('#owner-add-employee button').disabled")
            assert employee_count('TB-8895')==1
            cases.append('offline owner save retains the form and reconnect saves exactly one employee')

            refresh_committed=asyncio.Event()
            async def save_before_refresh(route):
                response=await route.fetch()
                assert response.status==201
                refresh_committed.set()
                await asyncio.sleep(3)
                try:
                    await route.fulfill(response=response)
                except Exception:
                    pass  # Deliberate navigation cancels this original response.
            await page.route('**/api/staff/owner/employees',save_before_refresh,times=1)
            await fill('TB-8894')
            await form.locator('button').click()
            await refresh_committed.wait()
            await page.reload()
            await page.locator('#owner-login [name=pin]').fill('7943216851')
            await page.locator('#owner-login button').click()
            await page.wait_for_selector('#owner-dashboard:not([hidden])')
            assert employee_count('TB-8894')==1
            assert await form.locator('[name=employee_code]').input_value()==''
            await page.locator('#owner-employees li').filter(has_text='TB-8894').wait_for()
            assert await page.locator('#owner-employees li').filter(has_text='TB-8894').count()==1
            cases.append('refresh after committed owner save reveals the single saved record after fresh sign-in')

            await fill('TB-8899')
            with psycopg.connect(dsn) as connection:
                connection.execute("update trunks_staff.owner_sessions set expires_at=clock_timestamp()-interval '1 second' where token_hash=%s",(sha256(owner_tokens[-1].encode()).digest(),))
            await form.locator('button').click()
            await page.wait_for_selector('#owner-login:not([hidden])')
            assert employee_count('TB-8899')==0
            assert await page.locator('#owner-employees').inner_text()==''
            await page.locator('#owner-login [name=pin]').fill('7943216851')
            await page.locator('#owner-login button').click()
            await page.wait_for_selector('#owner-dashboard:not([hidden])')
            assert await form.locator('[name=employee_code]').input_value()=='TB-8899','Session expiry discarded the unsaved employee form'
            assert employee_count('TB-8899')==0,'Reauthentication must not submit a draft automatically'
            assert await page.locator('#owner-recovered-work').is_visible()
            assert '7943216851' not in await page.locator('#owner-recovered-work').inner_text()
            assert await page.evaluate('Object.keys(localStorage).length + Object.keys(sessionStorage).length')==0
            cases.append('expired owner form remains private and is restored only after reauthentication without autosaving')
            await page.locator('#owner-recovered-work').scroll_into_view_if_needed()
            await page.screenshot(path=str(evidence/'owner-expired-form-recovered.png'))

            async def expire_owner():
                with psycopg.connect(dsn) as connection:
                    connection.execute("update trunks_staff.owner_sessions set expires_at=clock_timestamp()-interval '1 second' where token_hash=%s",(sha256(owner_tokens[-1].encode()).digest(),))
                await page.locator('#owner-refresh').click()
                await page.wait_for_selector('#owner-login:not([hidden])')
            async def sign_back_in():
                await page.locator('#owner-login [name=pin]').fill('7943216851')
                await page.locator('#owner-login button').click()
            recovery_employee=repository.create_employee(owner,'TB-8890','Synthetic recovery security','Security')
            card,shift=uuid4(),uuid4()
            now=datetime.now(timezone.utc)
            begins,ends=now-timedelta(hours=2),now-timedelta(hours=1)
            shift_start=now+timedelta(days=2)
            with psycopg.connect(dsn) as connection:
                connection.execute("insert into trunks_staff.timecards(id,organization_id,employee_id,shift_role,clock_in_at,clock_out_at,source) values (%s,%s,%s,'Security',%s,%s,'PIN')",(card,organization,recovery_employee,begins,ends))
            repository.assign_shift(owner,recovery_employee,shift,'Security',shift_start,shift_start+timedelta(hours=2))
            await page.locator('#owner-refresh').click()
            await page.locator('#owner-timecard-filter button[type=submit]').click()
            await page.get_by_role('button',name='Correct timecard for Synthetic recovery security',exact=True).click()
            await page.locator('#owner-correction [name=reason]').fill('Synthetic unsaved correction')
            await page.locator('#owner-assigned-shifts').get_by_role('button',name='Edit or cancel').click()
            original_shift=await page.locator('#owner-change-shift [name=starts_at]').input_value()
            await page.locator('#owner-change-shift [name=starts_at]').fill(original_shift[:-2]+'00')
            await expire_owner()
            await sign_back_in()
            await page.wait_for_selector('#owner-dashboard:not([hidden])')
            assert await page.locator('#owner-correction [name=reason]').input_value()=='Synthetic unsaved correction'
            assert await page.locator('#owner-change-shift [name=starts_at]').input_value()==original_shift[:-2]+'00'
            with psycopg.connect(dsn) as connection:
                assert connection.execute('select count(*) from trunks_staff.audit_events where entity_id=%s and action=\'timecard_corrected\'',(card,)).fetchone()==(0,)
            cases.append('unchanged timecard and schedule edit drafts recover together without automatic writes')
            await expire_owner()
            assert repository.correct_timecard(owner,card,begins,ends,begins-timedelta(minutes=5),ends,'Synthetic competing correction')
            assert repository.change_shift(owner,shift,1,False,shift_start+timedelta(minutes=15),shift_start+timedelta(hours=2))==2
            await sign_back_in()
            await page.wait_for_selector('#owner-dashboard:not([hidden])')
            assert not await page.locator('#owner-correction').is_visible()
            assert not await page.locator('#owner-change-shift').is_visible()
            await page.locator('#owner-recovered-work summary').click()
            recovery=await page.locator('#owner-recovered-work').inner_text()
            assert 'timecard changed' in recovery and 'assigned shift changed' in recovery.lower()
            assert 'Synthetic unsaved correction' in recovery
            cases.append('changed timecard and schedule versions retain a read-only recovery copy instead of overwriting newer records')
            await fill('TB-8898')
            await expire_owner()
            async def unavailable_overview(route):
                await route.fulfill(status=503,json={'error':'Staff overview is temporarily unavailable.'})
            await page.route('**/api/staff/owner/overview',unavailable_overview,times=1)
            await sign_back_in()
            await page.locator('#owner-message').get_by_text('temporarily unavailable',exact=False).wait_for()
            assert await page.locator('#owner-login').is_visible()
            assert not await page.locator('#owner-recovered-work').is_visible()
            await sign_back_in()
            await page.wait_for_selector('#owner-dashboard:not([hidden])')
            assert await form.locator('[name=employee_code]').input_value()=='TB-8898'
            assert employee_count('TB-8898')==0
            cases.append('reauthentication overview outage preserves the private draft for another same-owner sign-in')

            await expire_owner()
            login_subject[0]=other_owner
            await sign_back_in()
            await page.wait_for_selector('#owner-dashboard:not([hidden])')
            assert await form.locator('[name=employee_code]').input_value()==''
            assert await form.locator('[name=full_name]').input_value()==''
            assert not await page.locator('#owner-recovered-work').is_visible()
            assert 'Synthetic pending employee' not in await page.locator('#owner-dashboard').inner_text()
            cases.append('another owner/business cannot see or restore the previous owner draft')

            await fill('TB-8897')
            await expire_owner()
            await page.evaluate('''() => {const previous = Date.now.bind(Date); Date.now = () => previous() + 16 * 60_000;}''')
            await sign_back_in()
            await page.wait_for_selector('#owner-dashboard:not([hidden])')
            assert await form.locator('[name=employee_code]').input_value()==''
            assert not await page.locator('#owner-recovered-work').is_visible()
            cases.append('fifteen-minute recovery copy expires without writing browser storage or submitting records')

            clock=await browser.new_page(viewport={'width':768,'height':900})
            clock.on('pageerror',lambda error:errors.append(str(error)))
            await clock.goto(f'http://127.0.0.1:{server.server_port}/api/staff/team/clock')
            assert await clock.title()=='Team Clock pilot | Trunks Bar'
            async def worker_login():
                await clock.locator('#pin-form [name=pin]').fill('788001')
                await clock.locator('#pin-form button').click()
                await clock.wait_for_selector('#clock-session:not([hidden])')
            await worker_login()
            await clock.locator('#punch-action').click()
            await clock.locator('#clock-message').get_by_text('Clock-in saved.',exact=False).wait_for()
            await worker_login()
            await clock.locator('#punch-form [name=pos_tips]').fill('23.45')
            await clock.locator('#punch-form [name=cash_tips]').fill('6.55')
            async def lost_checkout(route):
                response=await route.fetch()
                assert response.status==200
                await route.fulfill(status=200,content_type='application/json',body='not-json')
            await clock.route('**/api/staff/team/clock-out/*',lost_checkout,times=1)
            await clock.locator('#punch-action').click()
            await clock.locator('#clock-message').get_by_text('Clock-out unconfirmed.',exact=False).wait_for()
            assert await clock.locator('#punch-action').inner_text()=='Retry clock-out'
            assert await clock.locator('#punch-form [name=pos_tips]').get_attribute('readonly') is not None
            await clock.locator('#punch-action').click()
            await clock.locator('#clock-message').get_by_text('Clock-out saved.',exact=False).wait_for()
            with psycopg.connect(dsn) as connection:
                assert connection.execute('select count(*) from trunks_staff.timecards where employee_id=%s and clock_out_at is not null',(bartender,)).fetchone()==(1,)
                assert connection.execute('select total_reported from trunks_staff.tip_reports where employee_id=%s',(bartender,)).fetchone()==(30,)
            cases.append('malformed committed checkout reply: retry preserved one timecard and exact earnings')
            await worker_login()
            await clock.locator('#punch-action').click()
            await clock.locator('#clock-message').get_by_text('Clock-in saved.',exact=False).wait_for()
            await worker_login()
            await clock.locator('#punch-form [name=pos_tips]').fill('0')
            await clock.locator('#punch-form [name=cash_tips]').fill('0')
            checkout_committed=asyncio.Event()
            async def checkout_before_close(route):
                response=await route.fetch()
                assert response.status==200
                checkout_committed.set()
                await asyncio.sleep(3)
                try:
                    await route.fulfill(response=response)
                except Exception:
                    pass  # Original tab is intentionally closed after commit.
            await clock.route('**/api/staff/team/clock-out/*',checkout_before_close,times=1)
            await clock.locator('#punch-action').click()
            await checkout_committed.wait()
            await clock.close()
            clock=await browser.new_page(viewport={'width':768,'height':900})
            clock.on('pageerror',lambda error:errors.append(str(error)))
            await clock.goto(f'http://127.0.0.1:{server.server_port}/api/staff/team/clock')
            await worker_login()
            assert (await clock.locator('#punch-action').inner_text()).startswith('Clock in')
            with psycopg.connect(dsn) as connection:
                assert connection.execute('select count(*),count(*) filter(where clock_out_at is null) from trunks_staff.timecards where employee_id=%s',(bartender,)).fetchone()==(2,0)
                assert connection.execute('select count(*),sum(total_reported) from trunks_staff.tip_reports where employee_id=%s',(bartender,)).fetchone()==(2,30)
            cases.append('closing a tab after committed zero-tip checkout preserves the receipt and fresh sign-in shows clock in')
            await clock.locator('#punch-action').click()
            await clock.locator('#clock-message').get_by_text('Clock-in saved.',exact=False).wait_for()
            await worker_login()
            await clock.locator('#punch-form [name=pos_tips]').fill('9')
            await clock.locator('#punch-form [name=cash_tips]').fill('1')
            with psycopg.connect(dsn) as connection:
                connection.execute("update trunks_staff.employee_sessions set created_at=clock_timestamp()-interval '2 hours',expires_at=clock_timestamp()-interval '1 hour' where employee_id=%s",(bartender,))
            await clock.locator('#punch-action').click()
            await clock.locator('#pin-form').wait_for(state='visible')
            assert 'session has ended' in await clock.locator('#clock-message').inner_text()
            with psycopg.connect(dsn) as connection:
                assert connection.execute('select count(*) from trunks_staff.tip_reports where employee_id=%s',(bartender,)).fetchone()==(2,)
            await worker_login()
            await clock.locator('#clock-recovery').wait_for(state='visible')
            assert 'could not be confirmed' in await clock.locator('#clock-recovery-message').inner_text()
            await clock.locator('#clock-recovery-continue').click()
            await clock.locator('#punch-form [name=pos_tips]').fill('9')
            await clock.locator('#punch-form [name=cash_tips]').fill('1')
            await clock.locator('#punch-action').click()
            await clock.locator('#clock-message').get_by_text('Clock-out saved.',exact=False).wait_for()
            with psycopg.connect(dsn) as connection:
                assert connection.execute('select count(*),count(*) filter(where clock_out_at is null) from trunks_staff.timecards where employee_id=%s',(bartender,)).fetchone()==(3,0)
                assert connection.execute('select count(*),sum(total_reported) from trunks_staff.tip_reports where employee_id=%s',(bartender,)).fetchone()==(3,40)
            cases.append('expired employee checkout is denied, reauthentication checks the original card, and deliberate re-entry saves one exact report')
            assert not errors,errors
            unexpected=[line for line in console_errors if '503 (service unavailable)' not in line.lower()
                and '401 (unauthorized)' not in line.lower() and 'net::ERR_INTERNET_DISCONNECTED' not in line]
            (evidence/'console-health.json').write_text(json.dumps({'page_errors':errors,'console_errors':console_errors,'unexpected':unexpected},indent=2))
            assert not unexpected,unexpected
            await browser.close()
    try:
        asyncio.run(run())
        (evidence/'result.json').write_text(json.dumps({'result':'passed','viewport':{'width':viewport_width,'height':850},'cases':cases,
            'scope':'local real HTTP/database with controlled browser response faults; owner provider sign-in only stubbed'},indent=2))
        print(json.dumps({'result':'passed','cases':cases}),flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','viewport':{'width':viewport_width,'height':850},'completed_cases':cases,'error_type':type(error).__name__}))
        raise
    finally:
        server.shutdown()
        thread.join(timeout=5)

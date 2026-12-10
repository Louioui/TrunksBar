"""Real browser coverage actions, notifications and schedule ownership."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from threading import Thread
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import Flask,send_from_directory
import psycopg
from playwright.sync_api import sync_playwright,expect
from werkzeug.serving import make_server

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository
from staff_soak_fixture import QuietHandler
from accessibility_support import audit_page

ROOT=Path(__file__).resolve().parents[1]

def check_coverage_browser(dsn):
    evidence=Path(mkdtemp(prefix='trunks-coverage-browser-'))
    print(f'Coverage browser evidence: {evidence}',flush=True)
    repo=StaffRepository(dsn+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=secrets.token_bytes(32))
    owner,organization=uuid4(),uuid4()
    with psycopg.connect(dsn) as db:
        db.execute('insert into auth.users values (%s)',(owner,))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic browser coverage')",(organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic coverage owner')",(owner,organization))
    workers=[]
    for index in range(2):
        employee=repo.create_employee(owner,f'TB-{9900+index}',f'Synthetic coverage worker {index}','Security')
        pin=str(799000+index);assert repo.reset_employee_pin(owner,employee,pin)
        workers.append((employee,pin))
    duplicate_name=repo.create_employee(owner,'TB-9902','Synthetic coverage worker 0','Security')
    app=Flask(__name__,template_folder=str(ROOT/'templates'))
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://synthetic.example.invalid','synthetic',repo),repo,owner_pin_only=True))
    @app.get('/<path:name>')
    def asset(name):
        if name in ('style.css','supabase-owner.css','supabase-owner.js','supabase-clock.js'):return send_from_directory(ROOT,name)
        if name.startswith('assets/'):return send_from_directory(ROOT/'assets',name[7:])
        return '',404
    server=make_server('127.0.0.1',0,app,threaded=True,request_handler=QuietHandler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    checks=[];errors=[];accessibility=[];expected_console_errors=[];expected_http_errors={}
    def refresh_clock(page):
        button=page.locator('#clock-refresh')
        button.click()
        expect(button).to_be_enabled()
        expect(page.locator('#clock-message')).to_contain_text('Schedule and updates refreshed.')
    def check_owner_shift_dates(row,starts_at,ends_at,sender_code='TB-9900'):
        expect(row).to_contain_text('Shift:')
        expect(row).to_contain_text(sender_code)
        expect(row).to_contain_text('TB-9901')
        expect(row).to_contain_text('Security')
        for instant in (starts_at,ends_at):
            local=instant.astimezone(ZoneInfo('America/Los_Angeles'))
            expect(row).to_contain_text(local.strftime('%b %d, %Y').replace(' 0',' '))
            expect(row).to_contain_text(local.strftime('%I:%M %p').lstrip('0'))
            expect(row).to_contain_text(local.tzname())
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            for width_index,width in enumerate((320,390,768,1180)):
                contexts=[browser.new_context(viewport={'width':width,'height':850},timezone_id=zone)
                          for zone in ('America/Los_Angeles','Asia/Tokyo','Europe/London')]
                pages=[context.new_page() for context in contexts]
                original,replacement,console=pages
                def console_error(entry):
                    if entry.type!='error':return
                    expected_status=expected_http_errors.get(entry.location.get('url'))
                    if expected_status and str(expected_status) in entry.text:
                        expected_console_errors.append({'resource':'coverage recovery','status':expected_status})
                    else:errors.append(entry.text)
                for page in pages:
                    page.on('pageerror',lambda error:errors.append(str(error)))
                    page.on('console',console_error)
                def provider_login(route):
                    provider=uuid4()
                    with psycopg.connect(dsn) as db:db.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
                    token='own_'+secrets.token_urlsafe(32)
                    assert repo.create_owner_session(owner,provider,token,datetime.now(timezone.utc)+timedelta(minutes=20))
                    route.fulfill(json={'token':token})
                console.route('**/api/staff/owner/sign-in',provider_login)
                console.goto(origin+'/api/staff/owner/console')
                scan=audit_page(console,f'owner-signin-{width}',evidence)
                if scan:accessibility.append(scan)
                console.locator('#owner-login [name=pin]').fill('7943216851')
                console.locator('#owner-login button').click()
                console.locator('#owner-dashboard').wait_for(state='visible')
                for page,(_,pin) in zip((original,replacement),workers):
                    page.goto(origin+'/api/staff/team/clock')
                    page.locator('#pin-form [name=pin]').fill(pin);page.locator('#pin-form button').click()
                    expect(page.locator('#employee-name')).to_contain_text('Synthetic coverage worker')
                for page,label in ((console,'owner-console'),(original,'team-clock')):
                    scan=audit_page(page,f'{label}-{width}',evidence)
                    if scan:accessibility.append(scan)
                for index,outcome in enumerate(('approved','declined','denied','ignored','cancelled',
                                               'withdrawn','withdrawn_after_accept',
                                               'withdrawal_unconfirmed_receipt','withdrawal_conflict',
                                               'withdrawal_reoffer_after_unconfirmed_create',
                                               'expired_offered','expired_accepted')):
                    shift=uuid4()
                    start=datetime.now(timezone.utc)+timedelta(days=4,hours=index*4+width_index*64)
                    repo.assign_shift(owner,workers[0][0],shift,'Security',start,start+timedelta(hours=2))
                    refresh_clock(original)
                    original.locator('#coverage-offer [name=shift_id]').select_option(str(shift))
                    original.locator('#coverage-offer [name=teammate_code]').fill('TB-9901')
                    create_url=origin+'/api/staff/team/coverage'
                    if outcome=='withdrawal_reoffer_after_unconfirmed_create':
                        def corrupt_creation(route):
                            response=route.fetch();assert response.status==200
                            route.fulfill(status=200,json={'request_id':str(uuid4()),'status':'Offered'})
                        original.route(create_url,corrupt_creation)
                    original.locator('#coverage-offer button').click()
                    if outcome=='withdrawal_reoffer_after_unconfirmed_create':
                        expect(original.locator('#clock-message')).to_contain_text('could not confirm the server response')
                        original.unroute(create_url)
                        refresh_clock(original)
                    else:expect(original.locator('#clock-message')).to_contain_text('Coverage')
                    expect(original.locator('#clock-outgoing-coverage')).to_contain_text('Waiting for teammate')
                    refresh_clock(replacement)
                    offer=replacement.locator('#clock-coverage li').filter(has_text='Synthetic coverage worker 0').last
                    expect(offer.get_by_role('button',name='Accept',exact=True)).to_be_visible()
                    assert 'Pacific' in offer.inner_text()
                    console.locator('#owner-refresh').click()
                    request=console.locator('#owner-coverage section').last
                    expect(request).to_contain_text('Offered')
                    check_owner_shift_dates(request,start,start+timedelta(hours=2))
                    with psycopg.connect(dsn) as db:
                        request_id=db.execute('select id from trunks_staff.coverage_requests where schedule_id=%s',(shift,)).fetchone()[0]
                    if outcome=='approved':
                        offer.get_by_role('button',name='Accept',exact=True).click()
                        expect(offer).to_contain_text('Waiting for owner approval')
                        refresh_clock(original)
                        expect(original.locator('#clock-outgoing-coverage li').first).to_contain_text('Teammate accepted')
                        console.locator('#owner-refresh').click()
                        expect(request).to_contain_text('Accepted')
                        request.get_by_role('button',name='Approve',exact=True).click()
                        expect(console.locator('#owner-message')).to_contain_text('Coverage approved.')
                        refresh_clock(replacement)
                        expect(replacement.locator('#clock-updates')).to_contain_text('approved')
                    elif outcome=='declined':
                        offer.get_by_role('button',name='Decline',exact=True).click()
                        expect(replacement.locator('#clock-message')).to_contain_text('Coverage offer declined.')
                        console.locator('#owner-refresh').click()
                        expect(console.locator('#owner-updates')).to_contain_text('declined')
                    elif outcome=='denied':
                        request.get_by_role('button',name='Deny',exact=True).click()
                        expect(console.locator('#owner-message')).to_contain_text('Coverage denied.')
                        refresh_clock(replacement)
                        expect(replacement.locator('#clock-updates')).to_contain_text('denied')
                    elif outcome=='cancelled':
                        row=console.locator('#owner-assigned-shifts p').filter(has_text='Synthetic coverage worker 0').last
                        row.get_by_role('button',name='Edit or cancel',exact=True).click()
                        console.once('dialog',lambda dialog:dialog.accept())
                        console.locator('#owner-cancel-shift').click()
                        expect(console.locator('#owner-message')).to_contain_text('cancelled')
                        refresh_clock(replacement)
                    elif outcome.startswith('expired'):
                        if outcome=='expired_accepted':
                            offer.get_by_role('button',name='Accept',exact=True).click()
                            expect(offer).to_contain_text('Waiting for owner approval')
                        elapsed_start,elapsed_end=('-6 hours','-5 hours') if outcome=='expired_accepted' else ('-2 hours','1 hour')
                        with psycopg.connect(dsn) as db:
                            db.execute("update trunks_staff.schedules set starts_at=clock_timestamp()+%s::interval,ends_at=clock_timestamp()+%s::interval where id=%s",(elapsed_start,elapsed_end,shift))
                            expired_times=db.execute('select starts_at,ends_at from trunks_staff.schedules where id=%s',(shift,)).fetchone()
                        refresh_clock(original);refresh_clock(replacement)
                        console.locator('#owner-refresh').click()
                        expect(console.locator('#owner-refresh')).to_be_enabled()
                        sent=original.locator(f'#clock-outgoing-coverage li[data-coverage-request-id="{request_id}"]')
                        expect(sent).to_contain_text('Offer expired')
                        expect(sent.get_by_role('button',name='Withdraw offer',exact=True)).to_have_count(0)
                        expect(replacement.locator(f'#clock-coverage li[data-coverage-request-id="{request_id}"]')).to_have_count(0)
                        expect(request).to_contain_text('Expired')
                        check_owner_shift_dates(request,*expired_times)
                        expect(request.get_by_role('button',name='Approve',exact=True)).to_have_count(0)
                        expect(request.get_by_role('button',name='Close expired offer',exact=True)).to_be_visible()
                        request.screenshot(path=str(evidence/f'{outcome}-{width}.png'))
                    elif outcome.startswith('withdraw'):
                        if outcome=='withdrawn_after_accept':
                            offer.get_by_role('button',name='Accept',exact=True).click()
                            expect(offer).to_contain_text('Waiting for owner approval')
                            refresh_clock(original)
                        sent=original.locator(f'#clock-outgoing-coverage li[data-coverage-request-id="{request_id}"]')
                        sent.get_by_role('button',name='Withdraw offer',exact=True).click()
                        assert original.evaluate('document.activeElement.textContent')=='Keep offer'
                        if outcome=='withdrawn':
                            scan=audit_page(original,f'withdrawal-confirmation-{width}',evidence)
                            if scan:accessibility.append(scan)
                            original.locator('#clock-outgoing-coverage').screenshot(path=str(evidence/f'withdrawal-confirmation-{width}.png'))
                            original.keyboard.press('Enter')
                            expect(sent.get_by_role('button',name='Withdraw offer',exact=True)).to_be_visible()
                            with psycopg.connect(dsn) as db:
                                assert db.execute('select status from trunks_staff.coverage_requests where id=%s',(request_id,)).fetchone()==('Offered',)
                            sent.get_by_role('button',name='Withdraw offer',exact=True).click()
                        withdrawal_url=origin+f'/api/staff/team/coverage/{request_id}/withdraw'
                        held_withdrawal=[]
                        if outcome=='withdrawn_after_accept':
                            def hold_withdrawal(route):
                                response=route.fetch();assert response.status==200
                                held_withdrawal.append((route,response))
                            original.route(withdrawal_url,hold_withdrawal)
                        if outcome=='withdrawal_unconfirmed_receipt':
                            def corrupt_receipt(route):
                                response=route.fetch()
                                assert response.status==200
                                route.fulfill(status=200,json={'request_id':str(uuid4()),'status':'Cancelled'})
                            original.route(withdrawal_url,corrupt_receipt)
                        if outcome=='withdrawal_conflict':
                            request.get_by_role('button',name='Approve',exact=True).click()
                            expect(console.locator('#owner-message')).to_contain_text('Coverage approved.')
                            expected_http_errors[withdrawal_url]=409
                        confirmation=sent.get_by_role('button',name='Confirm withdrawal',exact=True)
                        old_confirmation=confirmation.element_handle() if outcome=='withdrawn_after_accept' else None
                        confirmation.click()
                        if outcome=='withdrawn_after_accept':
                            # A previous employee's late reply must not write
                            # confirmation/status into the next employee's UI.
                            original.locator('#clock-signout').click()
                            expect(original.locator('#pin-form')).to_be_visible()
                            original.locator('#pin-form [name=pin]').fill(workers[1][1])
                            original.locator('#pin-form button').click()
                            expect(original.locator('#employee-name')).to_contain_text('Synthetic coverage worker 1')
                            assert len(held_withdrawal)==1
                            with original.expect_response(lambda response:response.url==withdrawal_url):
                                held_withdrawal[0][0].fulfill(response=held_withdrawal[0][1])
                            # The document may already be network-idle before
                            # this old handler resumes. Wait on its finally block.
                            original.wait_for_function('button => !button.disabled',arg=old_confirmation)
                            (evidence/f'handoff-{width}.json').write_text(json.dumps({
                                'employee_name':original.locator('#employee-name').inner_text(),
                                'message':original.locator('#clock-message').inner_text()},indent=2))
                            expect(original.locator('#employee-name')).to_contain_text('Synthetic coverage worker 1')
                            expect(original.locator('#clock-message')).not_to_contain_text('Offer withdrawn.')
                            original.unroute(withdrawal_url)
                            original.locator('#clock-signout').click()
                            expect(original.locator('#pin-form')).to_be_visible()
                            original.locator('#pin-form [name=pin]').fill(workers[0][1])
                            original.locator('#pin-form button').click()
                            expect(original.locator('#employee-name')).to_contain_text('Synthetic coverage worker 0')
                        if outcome=='withdrawal_unconfirmed_receipt':
                            expect(original.locator('#clock-message')).to_contain_text('could not confirm the server response')
                            original.unroute(withdrawal_url)
                            sent.get_by_role('button',name='Confirm withdrawal',exact=True).click()
                        if outcome=='withdrawal_conflict':
                            expect(original.locator('#clock-message')).to_contain_text('already closed or the shift changed')
                        elif outcome!='withdrawn_after_accept':
                            expect(original.locator('#clock-message')).to_contain_text('Offer withdrawn.')
                        expect(sent.get_by_role('button',name='Withdraw offer',exact=True)).to_have_count(0)
                        refresh_clock(replacement)
                        expect(replacement.locator(f'#clock-coverage li[data-coverage-request-id="{request_id}"]')).to_have_count(0)
                        console.locator('#owner-refresh').click()
                        if outcome!='withdrawal_conflict':
                            expect(console.locator('#owner-updates')).to_contain_text('Coverage offer withdrawn')
                        with psycopg.connect(dsn) as db:
                            assert db.execute("select count(*) from trunks_staff.audit_events where entity_id=%s and action='coverage_withdrawn'",(request_id,)).fetchone()==(0 if outcome=='withdrawal_conflict' else 1,)
                        if outcome=='withdrawal_reoffer_after_unconfirmed_create':
                            original.locator('#coverage-offer [name=shift_id]').select_option(str(shift))
                            original.locator('#coverage-offer [name=teammate_code]').fill('TB-9901')
                            original.locator('#coverage-offer button').click()
                            expect(original.locator('#clock-message')).to_contain_text('Coverage offered.')
                            with psycopg.connect(dsn) as db:
                                rows=db.execute('select id,status from trunks_staff.coverage_requests where schedule_id=%s order by offered_at,id',(shift,)).fetchall()
                                assert len(rows)==2 and rows[0]==(request_id,'Cancelled') and rows[1][0]!=request_id and rows[1][1]=='Offered'
                            console.locator('#owner-refresh').click()
                            console.locator('#owner-coverage section').last.get_by_role('button',name='Deny',exact=True).click()
                            expect(console.locator('#owner-message')).to_contain_text('Coverage denied.')
                    # No response remains visibly Offered, rather than being
                    # mislabeled as accepted or silently assigned elsewhere.
                    console.locator('#owner-refresh').click()
                    refresh_clock(original)
                    with psycopg.connect(dsn) as db:
                        actual=db.execute('select s.employee_id,s.status,c.status from trunks_staff.schedules s join trunks_staff.coverage_requests c on c.schedule_id=s.id where c.id=%s',(request_id,)).fetchone()
                    expected_status={'approved':'Approved','declined':'Declined','denied':'Denied','ignored':'Offered','cancelled':'Cancelled',
                                     'withdrawn':'Cancelled','withdrawn_after_accept':'Cancelled',
                                     'withdrawal_unconfirmed_receipt':'Cancelled','withdrawal_conflict':'Approved',
                                     'withdrawal_reoffer_after_unconfirmed_create':'Cancelled',
                                     'expired_offered':'Offered','expired_accepted':'Accepted'}[outcome]
                    status_text={'approved':'Owner approved','declined':'Teammate declined','denied':'Owner denied','ignored':'Waiting for teammate','cancelled':'Offer closed',
                                 'withdrawn':'Offer withdrawn','withdrawn_after_accept':'Offer withdrawn',
                                 'withdrawal_unconfirmed_receipt':'Offer withdrawn','withdrawal_conflict':'Owner approved',
                                 'withdrawal_reoffer_after_unconfirmed_create':'Offer withdrawn',
                                 'expired_offered':'Offer expired','expired_accepted':'Offer expired'}[outcome]
                    displayed=original.locator(f'#clock-outgoing-coverage li[data-coverage-request-id="{request_id}"]')
                    expect(displayed).to_contain_text(status_text)
                    expect(replacement.locator('#clock-outgoing-coverage')).to_contain_text('No shift offers sent.')
                    assert actual==(workers[1 if expected_status=='Approved' else 0][0], 'cancelled' if outcome=='cancelled' else 'scheduled',expected_status)
                    assert all(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1') for page in pages)
                    assert not errors,errors
                    checks.append({'width':width,'outcome':outcome,'database_state':expected_status,'browser_time_zones':['Pacific','Tokyo','London']})
                    if outcome=='ignored':
                        # Clear this offer deliberately through the owner so
                        # subsequent .last selectors cannot target stale rows.
                        console.locator('#owner-coverage section').last.get_by_role('button',name='Deny',exact=True).click()
                        expect(console.locator('#owner-message')).to_contain_text('Coverage denied.')
                    console.screenshot(path=str(evidence/f'owner-{width}-{outcome}.png'))
                    if outcome.startswith('expired'):
                        request.get_by_role('button',name='Close expired offer',exact=True).click()
                        expect(console.locator('#owner-message')).to_contain_text('Expired coverage offer closed.')
                        with psycopg.connect(dsn) as db:
                            assert db.execute('select c.status,s.employee_id from trunks_staff.coverage_requests c join trunks_staff.schedules s on s.id=c.schedule_id where c.id=%s',(request_id,)).fetchone()==('Denied',workers[0][0])
                # The first tab has not refreshed since losing an offer receipt.
                # A second tab withdraws it; retrying the old ID must not claim
                # a new offer was sent or silently revive the closed request.
                shift=uuid4()
                start=datetime.now(timezone.utc)+timedelta(days=4,hours=56+width_index*64)
                repo.assign_shift(owner,workers[0][0],shift,'Security',start,start+timedelta(hours=2))
                refresh_clock(original)
                original.locator('#coverage-offer [name=shift_id]').select_option(str(shift))
                original.locator('#coverage-offer [name=teammate_code]').fill('TB-9901')
                original.route(create_url,corrupt_creation)
                original.locator('#coverage-offer button').click()
                expect(original.locator('#clock-message')).to_contain_text('could not confirm the server response')
                original.unroute(create_url)
                with psycopg.connect(dsn) as db:
                    stale_id=db.execute('select id from trunks_staff.coverage_requests where schedule_id=%s',(shift,)).fetchone()[0]
                other_tab=contexts[0].new_page()
                other_tab.on('pageerror',lambda error:errors.append(str(error)))
                other_tab.on('console',console_error)
                other_tab.goto(origin+'/api/staff/team/clock')
                other_tab.locator('#pin-form [name=pin]').fill(workers[0][1])
                other_tab.locator('#pin-form button').click()
                sent=other_tab.locator(f'#clock-outgoing-coverage li[data-coverage-request-id="{stale_id}"]')
                sent.get_by_role('button',name='Withdraw offer',exact=True).click()
                sent.get_by_role('button',name='Confirm withdrawal',exact=True).click()
                expect(other_tab.locator('#clock-message')).to_contain_text('Offer withdrawn.')
                expected_http_errors[create_url]=409
                status_url=origin+'/api/staff/team/status'
                expected_http_errors[status_url]=503
                failed_refreshes=[]
                def fail_refresh(route):
                    failed_refreshes.append(True)
                    route.fulfill(status=503,json={'error':'Synthetic status refresh interruption'})
                original.route(status_url,fail_refresh)
                original.locator('#coverage-offer button').click()
                expect(original.locator('#clock-message')).to_contain_text('already closed')
                assert len(failed_refreshes)==1
                original.unroute(status_url)
                original.locator('#coverage-offer [name=shift_id]').select_option(str(shift))
                original.locator('#coverage-offer [name=teammate_code]').fill('TB-9901')
                original.locator('#coverage-offer button').click()
                expect(original.locator('#clock-message')).to_contain_text('Coverage offered.')
                expect(original.locator(f'#clock-outgoing-coverage li[data-coverage-request-id="{stale_id}"]')).to_contain_text('Offer withdrawn')
                original.locator('#clock-outgoing-coverage').screenshot(path=str(evidence/f'stale-offer-retry-{width}.png'))
                with psycopg.connect(dsn) as db:
                    rows=db.execute('select id,status from trunks_staff.coverage_requests where schedule_id=%s order by offered_at,id',(shift,)).fetchall()
                    assert len(rows)==2 and rows[0]==(stale_id,'Cancelled') and rows[1][0]!=stale_id and rows[1][1]=='Offered'
                checks.append({'width':width,'outcome':'withdrawal_stale_tab_retry','database_state':'Cancelled and fresh Offered','browser_time_zones':['Pacific','Tokyo','London']})
                console.locator('#owner-refresh').click()
                console.locator('#owner-coverage section').last.get_by_role('button',name='Deny',exact=True).click()
                expect(console.locator('#owner-message')).to_contain_text('Coverage denied.')
                other_tab.close()
                assert not errors,errors
                # Identical names and matching shift times must remain
                # distinguishable by employee ID before the owner decides.
                ambiguous_start=datetime.now(timezone.utc)+timedelta(days=20,hours=width_index*4)
                ambiguous=[]
                for sender in (workers[0][0],duplicate_name):
                    assigned,offered=uuid4(),uuid4()
                    repo.assign_shift(owner,sender,assigned,'Security',ambiguous_start,ambiguous_start+timedelta(hours=2))
                    repo._scalar('select trunks_staff.offer_coverage(%s,%s,%s,%s)',(sender,assigned,'TB-9901',offered))
                    ambiguous.append((assigned,offered,sender))
                console.locator('#owner-refresh').click()
                expect(console.locator('#owner-refresh')).to_be_enabled()
                first_offer=console.locator('#owner-coverage section').filter(has_text='TB-9900')
                selected_offer=console.locator('#owner-coverage section').filter(has_text='TB-9902')
                expect(first_offer).to_have_count(1);expect(selected_offer).to_have_count(1)
                check_owner_shift_dates(first_offer,ambiguous_start,ambiguous_start+timedelta(hours=2))
                check_owner_shift_dates(selected_offer,ambiguous_start,ambiguous_start+timedelta(hours=2),'TB-9902')
                console.locator('#owner-coverage').screenshot(path=str(evidence/f'owner-duplicate-names-{width}.png'))
                selected_offer.get_by_role('button',name='Approve',exact=True).click()
                expect(console.locator('#owner-message')).to_contain_text('Coverage approved.')
                with psycopg.connect(dsn) as db:
                    states={str(row[0]):(row[1],row[2]) for row in db.execute('select c.id,c.status,s.employee_id from trunks_staff.coverage_requests c join trunks_staff.schedules s on s.id=c.schedule_id where c.id=any(%s::uuid[])',([row[1] for row in ambiguous],)).fetchall()}
                    assert states=={str(ambiguous[0][1]):('Offered',workers[0][0]),str(ambiguous[1][1]):('Approved',workers[1][0])}
                    assert db.execute("select entity_id from trunks_staff.audit_events where entity_id=any(%s::uuid[]) and action='coverage_approved'",([row[1] for row in ambiguous],)).fetchall()==[(ambiguous[1][1],)]
                checks.append({'width':width,'outcome':'owner_duplicate_names','database_state':'selected offer Approved, other offer remains Offered','browser_time_zones':['Pacific','Tokyo','London']})
                first_offer.get_by_role('button',name='Deny',exact=True).click()
                expect(console.locator('#owner-message')).to_contain_text('Coverage denied.')
                assert not errors,errors
                # Keep the next viewport's synthetic shifts within the real
                # 30-upcoming-shift projection instead of accumulating fixtures.
                with psycopg.connect(dsn) as db:
                    remaining=db.execute("select id,version from trunks_staff.schedules where organization_id=%s and status='scheduled'",(organization,)).fetchall()
                for assignment,version in remaining:
                    repo._scalar('select trunks_staff.change_shift(%s,%s,%s,true)',(owner,assignment,version))
                for context in contexts:context.close()
            browser.close()
        (evidence/'accessibility-summary.json').write_text(json.dumps(accessibility,indent=2))
        assert not [scan for scan in accessibility if scan['violations']], 'Automated staff accessibility violations; inspect accessibility-summary.json'
        assert not errors,errors
        (evidence/'result.json').write_text(json.dumps({'result':'passed','checks':checks,'unexpected_errors':errors,'expected_console_errors':expected_console_errors,
            'scope':'Actual local HTTP routes/database and Chrome actions; provider login only substituted; no physical readers'},indent=2))
        print(f'Coverage browser passed {len(checks)} viewport/state groups.',flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','checks':checks,'error':str(error),'browser_errors':errors},indent=2))
        raise
    finally:server.shutdown();thread.join(timeout=5)

"""Real browser coverage actions, notifications and schedule ownership."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from threading import Thread
from uuid import uuid4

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
    checks=[];errors=[];accessibility=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            for width in (390,1180):
                contexts=[browser.new_context(viewport={'width':width,'height':850},timezone_id=zone)
                          for zone in ('America/Los_Angeles','Asia/Tokyo','Europe/London')]
                pages=[context.new_page() for context in contexts]
                original,replacement,console=pages
                for page in pages:
                    page.on('pageerror',lambda error:errors.append(str(error)))
                    page.on('console',lambda entry:errors.append(entry.text) if entry.type=='error' else None)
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
                for index,outcome in enumerate(('approved','declined','denied','ignored','cancelled')):
                    shift=uuid4()
                    start=datetime.now(timezone.utc)+timedelta(days=4,hours=index*4+(0 if width==390 else 28))
                    repo.assign_shift(owner,workers[0][0],shift,'Security',start,start+timedelta(hours=2))
                    original.locator('#clock-refresh').click()
                    original.locator('#coverage-offer [name=shift_id]').select_option(str(shift))
                    original.locator('#coverage-offer [name=teammate_code]').fill('TB-9901')
                    original.locator('#coverage-offer button').click()
                    expect(original.locator('#clock-message')).to_contain_text('Coverage')
                    expect(original.locator('#clock-outgoing-coverage')).to_contain_text('Waiting for teammate')
                    replacement.locator('#clock-refresh').click()
                    offer=replacement.locator('#clock-coverage li').filter(has_text='Synthetic coverage worker 0').last
                    expect(offer.get_by_role('button',name='Accept',exact=True)).to_be_visible()
                    assert 'Pacific' in offer.inner_text()
                    console.locator('#owner-refresh').click()
                    request=console.locator('#owner-coverage section').last
                    expect(request).to_contain_text('Offered')
                    with psycopg.connect(dsn) as db:
                        request_id=db.execute('select id from trunks_staff.coverage_requests where schedule_id=%s',(shift,)).fetchone()[0]
                    if outcome=='approved':
                        offer.get_by_role('button',name='Accept',exact=True).click()
                        expect(offer).to_contain_text('Waiting for owner approval')
                        original.locator('#clock-refresh').click()
                        expect(original.locator('#clock-outgoing-coverage li').first).to_contain_text('Teammate accepted')
                        console.locator('#owner-refresh').click()
                        expect(request).to_contain_text('Accepted')
                        request.get_by_role('button',name='Approve',exact=True).click()
                        expect(console.locator('#owner-message')).to_contain_text('Coverage approved.')
                        replacement.locator('#clock-refresh').click()
                        expect(replacement.locator('#clock-updates')).to_contain_text('approved')
                    elif outcome=='declined':
                        offer.get_by_role('button',name='Decline',exact=True).click()
                        expect(replacement.locator('#clock-message')).to_contain_text('Coverage offer declined.')
                        console.locator('#owner-refresh').click()
                        expect(console.locator('#owner-updates')).to_contain_text('declined')
                    elif outcome=='denied':
                        request.get_by_role('button',name='Deny',exact=True).click()
                        expect(console.locator('#owner-message')).to_contain_text('Coverage denied.')
                        replacement.locator('#clock-refresh').click()
                        expect(replacement.locator('#clock-updates')).to_contain_text('denied')
                    elif outcome=='cancelled':
                        row=console.locator('#owner-assigned-shifts p').filter(has_text='Synthetic coverage worker 0').last
                        row.get_by_role('button',name='Edit or cancel',exact=True).click()
                        console.once('dialog',lambda dialog:dialog.accept())
                        console.locator('#owner-cancel-shift').click()
                        expect(console.locator('#owner-message')).to_contain_text('cancelled')
                        replacement.locator('#clock-refresh').click()
                    # No response remains visibly Offered, rather than being
                    # mislabeled as accepted or silently assigned elsewhere.
                    console.locator('#owner-refresh').click()
                    original.locator('#clock-refresh').click()
                    with psycopg.connect(dsn) as db:
                        actual=db.execute('select s.employee_id,s.status,c.status from trunks_staff.schedules s join trunks_staff.coverage_requests c on c.schedule_id=s.id where c.id=%s',(request_id,)).fetchone()
                    expected_status={'approved':'Approved','declined':'Declined','denied':'Denied','ignored':'Offered','cancelled':'Cancelled'}[outcome]
                    status_text={'approved':'Owner approved','declined':'Teammate declined','denied':'Owner denied','ignored':'Waiting for teammate','cancelled':'Offer closed'}[outcome]
                    expect(original.locator('#clock-outgoing-coverage li').first).to_contain_text(status_text)
                    expect(replacement.locator('#clock-outgoing-coverage')).to_contain_text('No shift offers sent.')
                    assert actual==(workers[1 if outcome=='approved' else 0][0], 'cancelled' if outcome=='cancelled' else 'scheduled',expected_status)
                    assert all(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1') for page in pages)
                    assert not errors,errors
                    checks.append({'width':width,'outcome':outcome,'database_state':expected_status,'browser_time_zones':['Pacific','Tokyo','London']})
                    if outcome=='ignored':
                        # Clear this offer deliberately through the owner so
                        # subsequent .last selectors cannot target stale rows.
                        console.locator('#owner-coverage section').last.get_by_role('button',name='Deny',exact=True).click()
                        expect(console.locator('#owner-message')).to_contain_text('Coverage denied.')
                    console.screenshot(path=str(evidence/f'owner-{width}-{outcome}.png'))
                for context in contexts:context.close()
            browser.close()
        (evidence/'accessibility-summary.json').write_text(json.dumps(accessibility,indent=2))
        assert not [scan for scan in accessibility if scan['violations']], 'Automated staff accessibility violations; inspect accessibility-summary.json'
        (evidence/'result.json').write_text(json.dumps({'result':'passed','checks':checks,'unexpected_errors':errors,
            'scope':'Actual local HTTP routes/database and Chrome actions; provider login only substituted; no physical readers'},indent=2))
        print(f'Coverage browser passed {len(checks)} viewport/state groups.',flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','checks':checks,'error':str(error),'browser_errors':errors},indent=2))
        raise
    finally:server.shutdown();thread.join(timeout=5)

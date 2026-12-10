"""Real report/print checks for long names, large amounts and failed fonts."""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import secrets
from tempfile import mkdtemp
from threading import Thread
from uuid import uuid4

from flask import Flask,send_from_directory
from playwright.sync_api import Error as BrowserError, sync_playwright
from pypdf import PdfReader
import psycopg
from werkzeug.serving import make_server

from staff_api import staff_api
from staff_auth import SupabaseOwnerAuth
from staff_repository import StaffRepository
from staff_reports import run_scheduled_weekly_csv
from staff_restore_fixture import staff_rows
from staff_soak_fixture import QuietHandler

ROOT=Path(__file__).resolve().parents[1]

def check_pdf_edges(dsn):
    evidence=Path(mkdtemp(prefix='trunks-pdf-edges-'))
    print(f'PDF edge evidence: {evidence}',flush=True)
    repo=StaffRepository(dsn+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=secrets.token_bytes(32))
    owner,organization,provider=uuid4(),uuid4(),uuid4()
    with psycopg.connect(dsn) as db:
        db.execute('insert into auth.users values (%s)',(owner,))
        db.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic print edges')",(organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic owner')",(owner,organization))
    names=['Synthetic '+('Longunbrokentext'*8)[:110], 'Synthetic =formula, "quoted" <b>literal</b> & José', 'Synthetic zero tips']
    for index,name in enumerate(names):
        employee=repo.create_employee(owner,f'TB-{9850+index}',name,'Bartender')
        with psycopg.connect(dsn) as db:
            card=uuid4()
            db.execute("insert into trunks_staff.timecards(id,organization_id,employee_id,shift_role,clock_in_at,clock_out_at,source) values (%s,%s,%s,'Bartender','2026-12-08T23:00:00-08:00','2026-12-09T03:00:00-08:00','PIN')",(card,organization,employee))
            if index!=1:
                amount='99999999.99' if index==0 else '0'
                db.execute("insert into trunks_staff.tip_reports(organization_id,employee_id,timecard_id,report_date,pos_tips,cash_tips) values (%s,%s,%s,'2026-12-08',%s,%s)",(organization,employee,card,amount,amount))
    token='own_'+secrets.token_urlsafe(32)
    assert repo.create_owner_session(owner,provider,token,datetime.now(timezone.utc)+timedelta(minutes=20))
    app=Flask(__name__,template_folder=str(ROOT/'templates'))
    app.register_blueprint(staff_api(SupabaseOwnerAuth('https://pdf-edge.example.invalid','synthetic',repo),repo,owner_pin_only=True))
    @app.get('/<path:path>')
    def asset(path):
        if path in ('style.css','supabase-owner.css','supabase-owner.js'):
            return send_from_directory(ROOT,path)
        if path.startswith('assets/'):
            return send_from_directory(ROOT/'assets',path[7:])
        if path=='favicon.ico':
            return '',204
        return '',404
    server=make_server('127.0.0.1',0,app,threaded=True,request_handler=QuietHandler)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    cases=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            for failed_fonts in (False,True):
                page=browser.new_page(viewport={'width':1180,'height':860})
                errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.route('**/api/staff/owner/sign-in',lambda route:route.fulfill(json={'token':token}))
                if failed_fonts:
                    page.route('**/assets/fonts/**',lambda route:route.abort())
                page.goto(f'http://127.0.0.1:{server.server_port}/api/staff/owner/console')
                assert page.title()=='Owner Console pilot | Trunks Bar'
                page.locator('#owner-login [name=pin]').fill('7943216851')
                page.locator('#owner-login button').click()
                page.wait_for_selector('#owner-dashboard:not([hidden])')
                filters=page.locator('#owner-timecard-filter')
                filters.locator('[name=from]').fill('2026-12-08')
                filters.locator('[name=through]').fill('2026-12-09')
                filters.locator('button[type=submit]').click()
                page.wait_for_function("document.querySelectorAll('#owner-timecards tr').length===3")
                assert page.locator('#owner-summary-hours').inner_text()=='12h 00m'
                assert page.locator('#owner-summary-pos').inner_text()=='$99,999,999.99'
                assert page.locator('#owner-timecards b').count()==0,'Employee text became HTML'
                page.emulate_media(media='print')
                page.evaluate("dispatchEvent(new Event('beforeprint'))")
                page.evaluate('document.fonts.ready')
                pdf=page.pdf(format='Letter',landscape=True,print_background=True)
                suffix='failed-fonts' if failed_fonts else 'normal'
                (evidence/(suffix+'.pdf')).write_bytes(pdf)
                document=PdfReader(BytesIO(pdf))
                text=' '.join(' '.join(part.extract_text().split()) for part in document.pages)
                assert all(part.extract_text().strip() for part in document.pages)
                assert '$199,999,999.98' in text and '$0.00' in text and '—' in text
                assert 'TB-9850' in text and 'TB-9851' in text and 'TB-9852' in text
                geometry=page.locator('.owner-print-page').evaluate_all('''pages=>pages.map(page=>{
                    const footer=page.querySelector('.owner-ledger-footer').getBoundingClientRect();
                    const overflowing=[...page.querySelectorAll('tbody td')].flatMap(cell=>{
                        const range=document.createRange();range.selectNodeContents(cell);
                        const bounds=cell.getBoundingClientRect();
                        return [...range.getClientRects()].some(rect=>rect.right>bounds.right+1 || rect.bottom>bounds.bottom+1)
                            ? [{column:cell.cellIndex,text:cell.textContent}] : [];
                    });
                    return {rowsInside:[...page.querySelectorAll('tbody tr')].every(row=>row.getBoundingClientRect().bottom<footer.top),overflowing};
                })''')
                (evidence/(suffix+'-geometry.json')).write_text(json.dumps(geometry,indent=2))
                assert all(row['rowsInside'] and not row['overflowing'] for row in geometry),geometry
                assert not errors,errors
                page.emulate_media(media='screen')
                page.evaluate("dispatchEvent(new Event('afterprint'))")
                if not failed_fonts:
                    # Crash only this Playwright-owned disposable Chromium while
                    # PrintToPDF is inside beforeprint. The user's browser is not
                    # attached to this fixture or affected by the crash.
                    archive, row_count = run_scheduled_weekly_csv(repo, owner, evidence/'private-archives',
                        now=datetime(2026,12,14,15,tzinfo=timezone.utc))
                    assert row_count == 3
                    archive_digest = sha256(archive.read_bytes()).hexdigest()
                    with psycopg.connect(dsn) as db:
                        before_print = staff_rows(db)
                    browser_control = browser.new_browser_cdp_session()
                    interrupted = []
                    def crash_during_print(message):
                        if message.text != 'synthetic-pdf-generation-started':
                            return
                        interrupted.append(True)
                        try:
                            browser_control.send('Browser.crash')
                        except BrowserError:
                            pass  # Closing the owned browser ends its CDP call.
                    page.on('console', crash_during_print)
                    page.evaluate("""addEventListener('beforeprint',()=>{
                        console.log('synthetic-pdf-generation-started');
                        const until=performance.now()+5000;
                        while(performance.now()<until){};
                    },{once:true})""")
                    try:
                        page.pdf(format='Letter',landscape=True,print_background=True)
                        raise AssertionError('The PDF completed instead of being interrupted')
                    except BrowserError as error:
                        assert 'closed' in str(error).lower(), type(error).__name__
                    assert interrupted == [True] and not browser.is_connected()
                    with psycopg.connect(dsn) as db:
                        assert staff_rows(db) == before_print, 'Interrupted PDF changed staff data'
                    assert sha256(archive.read_bytes()).hexdigest() == archive_digest
                    browser = p.chromium.launch(channel='chrome',headless=True)
                    page = browser.new_page(viewport={'width':1180,'height':860})
                    page.route('**/api/staff/owner/sign-in',lambda route:route.fulfill(json={'token':token}))
                    page.goto(f'http://127.0.0.1:{server.server_port}/api/staff/owner/console')
                    page.locator('#owner-login [name=pin]').fill('7943216851')
                    page.locator('#owner-login button').click()
                    page.wait_for_selector('#owner-dashboard:not([hidden])')
                    filters = page.locator('#owner-timecard-filter')
                    filters.locator('[name=from]').fill('2026-12-08')
                    filters.locator('[name=through]').fill('2026-12-09')
                    filters.locator('button[type=submit]').click()
                    page.wait_for_function("document.querySelectorAll('#owner-timecards tr').length===3")
                    page.emulate_media(media='print')
                    page.evaluate("dispatchEvent(new Event('beforeprint'))")
                    recovered_pdf = page.pdf(format='Letter',landscape=True,print_background=True)
                    recovered = PdfReader(BytesIO(recovered_pdf))
                    recovered_text = ' '.join(part.extract_text() for part in recovered.pages)
                    assert all(code in recovered_text for code in ('TB-9850','TB-9851','TB-9852'))
                    assert '$199,999,999.98' in recovered_text and all(part.extract_text().strip() for part in recovered.pages)
                    (evidence/'recovered-after-interruption.pdf').write_bytes(recovered_pdf)
                    assert sha256(archive.read_bytes()).hexdigest() == archive_digest
                    with psycopg.connect(dsn) as db:
                        assert staff_rows(db) == before_print
                    cases.append({'owned_browser_crashed_during_pdf':True,'source_rows_unchanged':True,
                                  'completed_archive_unchanged':True,'recovered_pdf_pages':len(recovered.pages)})
                    page.emulate_media(media='screen')
                    page.evaluate("dispatchEvent(new Event('afterprint'))")
                filters.locator('[name=from]').fill('2026-12-01')
                filters.locator('[name=through]').fill('2026-12-01')
                filters.locator('button[type=submit]').click()
                page.locator('#owner-timecards-empty').wait_for(state='visible')
                assert not page.locator('#owner-print').is_visible()
                assert page.locator('.owner-print-page').count()==0
                cases.append({'failed_fonts':failed_fonts,'pages':len(document.pages),'empty_print_unavailable':True})
                page.close()
            browser.close()
        (evidence/'result.json').write_text(json.dumps({'result':'passed','cases':cases},indent=2))
        print('PDF long-name, maximum amount, literal text, font failure and empty-report checks passed.',flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','cases':cases,'error':str(error)},indent=2))
        raise
    finally:
        server.shutdown()
        thread.join(timeout=5)

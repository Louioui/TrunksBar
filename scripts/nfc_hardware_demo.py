"""Create a disposable local employee/card station using a real ACR122U.

The existing SQLite Team Clock is used for hardware verification. This is not
production enrollment in the Supabase pilot. No card contents are written.
"""
import json
import os
from pathlib import Path
import secrets
import sys
from threading import Thread
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    if len(sys.argv)!=2:raise SystemExit('Provide a new private hardware-test directory.')
    folder=Path(sys.argv[1]).resolve();folder.mkdir(mode=0o700,parents=True,exist_ok=True);folder.chmod(0o700)
    state=folder/'private-state';state.mkdir(mode=0o700,exist_ok=True)
    for key in list(os.environ):
        if key.startswith(('TRUNKS_','SUPABASE_','PG')):os.environ.pop(key)
    os.environ['TRUNKS_STATE']=str(state)
    from server import app,db,OWNER_PIN
    from nfc_bridge import MacReader,create_server,enroll,credential
    from team_clock import badge_digest
    from werkzeug.serving import make_server,WSGIRequestHandler
    class Quiet(WSGIRequestHandler):
        def log_request(self,*args,**kwargs):pass
    reader=MacReader();uid=reader.read_uid();time.sleep(.15)
    if not uid or reader.read_uid()!=uid:raise SystemExit('Keep one card on the reader and try again.')
    client=app.test_client();client.get('/staff')
    with client.session_transaction() as session:csrf=session['csrf']
    response=client.post('/staff',data={'action':'login','pin':OWNER_PIN,'csrf':csrf})
    if response.status_code not in (302,303):raise RuntimeError('Private test owner sign-in failed.')
    with app.app_context():
        employee=db().execute("SELECT id,role FROM team_members WHERE name='NFC Test Employee'").fetchone()
    if employee is None:
        with client.session_transaction() as session:csrf=session['csrf']
        response=client.post('/owner/team',data={'action':'add','csrf':csrf,'name':'NFC Test Employee',
            'role':'Bartender','pin':f'{secrets.randbelow(10**8):08d}'})
        if response.status_code not in (200,302,303):raise RuntimeError('Test employee creation failed.')
        with app.app_context():
            employee=db().execute("SELECT id,role FROM team_members WHERE name='NFC Test Employee'").fetchone()
    if employee is None:raise RuntimeError('The test employee was not saved.')
    with app.app_context():
        assigned=db().execute('SELECT member,status FROM team_badges WHERE digest=?',(badge_digest(credential(uid)),)).fetchone()
    if assigned and assigned['member']!=employee['id']:raise RuntimeError('Card already belongs to another account in this test station.')
    if not assigned or assigned['status']!='Active':enroll(state/'bar.sqlite',employee['id'],uid)
    httpd=make_server('127.0.0.1',0,app,threaded=True,request_handler=Quiet)
    origin=f'http://127.0.0.1:{httpd.server_port}'
    bridge=create_server(reader,origin,8765)
    thread=Thread(target=bridge.serve_forever,daemon=True);thread.start()
    metadata={'employee_name':'NFC Test Employee','employee_id':f"TB-{employee['id']:04d}",
              'role':employee['role'],'card_linked':True,'origin':origin,
              'clock_url':origin+'/team-clock?kiosk=1&station=NFC+hardware+test',
              'bridge_origin':origin,'bridge_port':8765,'scope':'Isolated SQLite hardware test; actual ACR122U/card; no Supabase production enrollment'}
    (folder/'station.json').write_text(json.dumps(metadata,indent=2));(folder/'station.json').chmod(0o600)
    print(json.dumps(metadata),flush=True)
    try:httpd.serve_forever()
    finally:
        bridge.shutdown();thread.join(timeout=5);bridge.server_close();httpd.server_close()

if __name__=='__main__':main()

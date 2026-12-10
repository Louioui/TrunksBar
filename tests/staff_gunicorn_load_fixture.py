"""Bounded real HTTP load through one Gunicorn worker and four threads.

Uses the shipped Render configuration with a loopback-only inherited socket.
No provider call, hosted traffic, production state or external listener is used.
Pre-worker wait includes local transport, parsing and dispatch; it is not a pure
measurement of Gunicorn's internal queue length or a hosted performance claim.
"""
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime,timedelta,timezone
from io import StringIO
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import statistics
import subprocess
import sys
from tempfile import mkdtemp
from threading import Barrier,Event,Lock,Thread
from time import perf_counter,time_ns
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from uuid import uuid4

import psycopg
from staff_repository import StaffRepository

ROOT=Path(__file__).resolve().parents[1]

def distribution(values):
    values=sorted(values)
    return {'p50':round(statistics.median(values),4),'p95':round(values[min(len(values)-1,int(len(values)*.95))],4),
            'p99':round(values[min(len(values)-1,int(len(values)*.99))],4),'max':round(max(values),4)}

def check_gunicorn_load(dsn):
    evidence=Path(mkdtemp(prefix='trunks-gunicorn-load-'))
    print(f'Gunicorn HTTP load evidence: {evidence}',flush=True)
    lookup=secrets.token_hex(32)
    repo=StaffRepository(dsn+' user=trunks_staff_test_login',require_tls=False,pin_lookup_key=lookup.encode())
    owner,organization=uuid4(),uuid4()
    with psycopg.connect(dsn) as db:
        db.execute('insert into auth.users values (%s)',(owner,))
        db.execute("insert into trunks_staff.organizations(id,name) values (%s,'Synthetic Gunicorn load')",(organization,))
        db.execute("insert into trunks_staff.owner_users(id,organization_id,display_name) values (%s,%s,'Synthetic HTTP owner')",(owner,organization))
    staff=[];owner_tokens=[]
    for index in range(20):
        role=('Bartender','Barback','Security')[index%3]
        employee=repo.create_employee(owner,f'TB-{9800+index}',f'Synthetic HTTP worker {index}',role)
        pin=str(798000+index);assert repo.reset_employee_pin(owner,employee,pin)
        staff.append((employee,pin,role))
    for _ in range(10):
        provider=uuid4()
        with psycopg.connect(dsn) as db:db.execute('insert into auth.sessions values (%s,%s)',(provider,owner))
        token='own_'+secrets.token_urlsafe(32)
        assert repo.create_owner_session(owner,provider,token,datetime.now(timezone.utc)+timedelta(minutes=20))
        owner_tokens.append(token)
    state=evidence/'private-state';state.mkdir(mode=0o700)
    env={key:value for key,value in os.environ.items() if not key.startswith(('TRUNKS_','SUPABASE_','PG'))}
    env.update(TRUNKS_STATE=str(state),TRUNKS_ENV='test',TRUNKS_SUPABASE_API='1',SUPABASE_URL='https://synthetic.example.invalid',
        SUPABASE_ANON_KEY='synthetic-public-key',TRUNKS_PUBLIC_URL='https://synthetic.example.invalid',
        TRUNKS_STAFF_DATABASE_URL=dsn+' user=trunks_staff_test_login',TRUNKS_STAFF_PIN_LOOKUP_KEY=lookup,
        TRUNKS_TRUST_LOOPBACK_PROXY='1')
    config=evidence/'gunicorn-observation.py'
    dispatch=evidence/'dispatch.jsonl'
    config.write_text('''import json,os,time,runpy
globals().update({key:value for key,value in runpy.run_path('''+repr(str(ROOT/'gunicorn_render.py'))+''').items() if not key.startswith('__')})
def pre_request(worker,request):
    request_id=next((value for key,value in request.headers if key.upper()=='X-TRUNKS-TEST-REQUEST-ID'),None)
    if request_id:
        entry=json.dumps({'request_id':request_id,'worker_started_ns':time.time_ns()})+'\\n'
        fd=os.open('''+repr(str(dispatch))+''',os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
        try:os.write(fd,entry.encode())
        finally:os.close(fd)
''')
    listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(128)
    port=listener.getsockname()[1]
    logs=evidence/'server.log';log_file=logs.open('w')
    child=subprocess.Popen([sys.executable,'-m','gunicorn','--config',str(config),'--bind',f'fd://{listener.fileno()}','--workers','1','--threads','4',
        '--forwarded-allow-ips','127.0.0.1','--access-logfile','-','--error-logfile','-','server:app'],
        cwd=ROOT,env=env,pass_fds=(listener.fileno(),),stdout=log_file,stderr=subprocess.STDOUT,start_new_session=True)
    listener.close()
    origin=f'http://127.0.0.1:{port}'
    observations=[];stop=Event();requests=[];mutex=Lock();employee_tokens=[]
    def observe():
        while not stop.wait(.15):
            rows=subprocess.run(['ps','-axo','pid=,ppid=,rss=,%cpu='],capture_output=True,text=True,check=True).stdout.splitlines()
            records=[list(map(float,line.split())) for line in rows if len(line.split())==4]
            ids={child.pid}
            for _ in range(4):ids.update(int(pid) for pid,parent,_,_ in records if int(parent) in ids)
            selected=[row for row in records if int(row[0]) in ids]
            observations.append({'elapsed_seconds':round(perf_counter()-started,3),'processes':len(selected),
                                 'rss_mib':round(sum(row[2] for row in selected)/1024,2),'cpu_percent':round(sum(row[3] for row in selected),1)})
    def call(method,path,body=None,token=None,client=1):
        request_id=str(uuid4());issued=time_ns();began=perf_counter()
        headers={'X-Forwarded-Proto':'https','X-Forwarded-For':f'192.0.2.{client}',
                 'X-Trunks-Test-Request-ID':request_id,'Content-Type':'application/json'}
        if token:headers['Authorization']='Bearer '+token
        request=Request(origin+'/api/staff/'+path,data=json.dumps(body).encode() if body is not None else None,
                        headers=headers,method=method)
        try:
            with urlopen(request,timeout=30) as response:
                payload=response.read();assert response.status==200
                assert response.headers['Cache-Control']=='private, no-store'
                content_type=response.headers.get('Content-Type','')
        except HTTPError as error:
            with error:raise AssertionError(('Unexpected load response',method,path,error.code)) from None
        with mutex:requests.append({'request_id':request_id,'issued_ns':issued,'method':method,'resource':path.split('?')[0],
                                    'seconds':perf_counter()-began,'status':200})
        return json.loads(payload) if 'application/json' in content_type else payload
    started=perf_counter();observer=None
    try:
        # Readiness is read-only and bounded; attempts are excluded from load counts.
        for _ in range(100):
            if child.poll() is not None:raise AssertionError('Isolated Gunicorn exited before readiness; inspect its private test log')
            try:
                with urlopen(Request(origin+'/api/staff/owner/console',headers={'X-Forwarded-Proto':'https'}),timeout=.2) as response:
                    if response.status==200:break
            except OSError:pass
            Event().wait(.05)
        else:raise AssertionError('Isolated Gunicorn did not become ready')
        observer=Thread(target=observe,daemon=True);observer.start()
        barrier=Barrier(30)
        def worker(index):
            _,pin,role=staff[index];barrier.wait()
            token=call('POST','team/sign-in',{'pin':pin},client=index+1)['token']
            with mutex:employee_tokens.append(token)
            card=call('POST','team/clock-in',{},token,index+1)['timecard_id']
            assert call('POST','team/clock-in',{},token,index+1)['timecard_id']==card
            call('POST','team/sign-out',{},token,index+1)
            token=call('POST','team/sign-in',{'pin':pin},client=index+1)['token']
            with mutex:employee_tokens.append(token)
            earnings={'pos_tips':'10.00','cash_tips':'5.00'} if role=='Bartender' else {'barback_earnings':'5.00'} if role=='Barback' else {}
            assert call('POST','team/clock-out/'+card,earnings,token,index+1)['timecard_id']==card
            assert call('POST','team/clock-out/'+card,earnings,token,index+1)['timecard_id']==card
            call('POST','team/sign-out',{},token,index+1)
        def owner_work(index):
            barrier.wait()
            for _ in range(10):
                assert len(call('GET','owner/overview',token=owner_tokens[index],client=50+index)['employees'])==20
        with ThreadPoolExecutor(max_workers=30) as pool:
            tasks=[pool.submit(worker,index) for index in range(20)]+[pool.submit(owner_work,index) for index in range(10)]
            for task in tasks:task.result(timeout=60)
        report=call('GET','owner/timecards?include_csv=1',token=owner_tokens[0],client=50)
        rows=list(csv.DictReader(StringIO(report['csv'].lstrip('\ufeff'))))
        assert len(rows)==20
        with psycopg.connect(dsn) as db:
            assert db.execute('select count(*),count(*) filter(where clock_out_at is null),count(*) filter(where clock_out_at<clock_in_at) from trunks_staff.timecards where organization_id=%s',(organization,)).fetchone()==(20,0,0)
            assert db.execute('select count(*),sum(total_reported) from trunks_staff.tip_reports where organization_id=%s',(organization,)).fetchone()==(14,140)
        dispatch_rows={row['request_id']:row['worker_started_ns'] for line in dispatch.read_text().splitlines() if (row:=json.loads(line))}
        assert all(row['request_id'] in dispatch_rows for row in requests)
        waits=[max(0,(dispatch_rows[row['request_id']]-row['issued_ns'])/1e9) for row in requests]
        assert observations
        peak=max(row['rss_mib'] for row in observations)
        assert peak<512,('Local four-thread server exceeded its declared 512 MiB test budget',peak)
        (evidence/'requests.json').write_text(json.dumps(requests,indent=2))
        (evidence/'process-observations.json').write_text(json.dumps(observations,indent=2))
        result={'result':'passed','http_requests':len(requests),'employee_workflows':20,'concurrent_owner_readers':10,
                'timecards':20,'earnings_reports':14,'total_reported':'140.00','latency_seconds':distribution([row['seconds'] for row in requests]),
                'client_to_worker_start_seconds':distribution(waits),'server_subtree_peak_rss_mib':peak,
                'scope':'Local one-worker/four-thread Gunicorn on a loopback-only inherited socket, real server.py and database; forwarded HTTPS header emulates trusted ingress; no hosted provider/capacity claim'}
        (evidence/'result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
    except Exception as error:
        (evidence/'result.json').write_text(json.dumps({'result':'failed','completed_requests':len(requests),'error_type':type(error).__name__},indent=2))
        raise
    finally:
        stop.set()
        if observer:observer.join(timeout=5)
        if child.poll() is None:
            os.killpg(child.pid,signal.SIGTERM)
            try:child.wait(timeout=15)
            except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
        log_file.close()
        assert not any(value in logs.read_text() for value in (*[pin for _,pin,_ in staff],*owner_tokens,*employee_tokens,lookup))

"""Bounded unauthenticated read-only public deployment comparison.

Never reads bodies for private probes. Only known customer snapshot files are
downloaded; evidence contains hashes and statuses, not customer/staff records.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import ssl
from tempfile import mkdtemp
from urllib.error import HTTPError,URLError
from urllib.request import Request,urlopen

ROOT=Path(__file__).resolve().parents[1]
ORIGIN='https://trunksbar.dev'
PRIVATE=['/owner/team','/team-clock','/staff','/api/staff/owner/console',
    '/api/staff/owner/timecards','/api/staff/team/status','/staff_repository.py',
    '/.env','/bar.sqlite','/staff.dump','/backup.sql','/staff.csv','/ledger.pdf',
    '/supabase/staff-foundation.sql','/supabase-owner.js','/supabase-clock.js']

def main():
    evidence=Path(mkdtemp(prefix='trunks-public-deployed-'))
    print(f'Public deployment evidence: {evidence}',flush=True)
    context=ssl.create_default_context()
    def request(path,read_public=False):
        req=Request(ORIGIN+path,headers={'User-Agent':'TrunksReleaseReadiness/1.0'})
        try:
            response=urlopen(req,timeout=15,context=context)
        except HTTPError as error:
            response=error
        except URLError as error:
            return {'path':path,'error_type':type(error.reason).__name__}
        with response:
            status=response.code
            record={'path':path,'status':status,'final_origin':response.url.split('/',3)[:3],
                    'content_type':response.headers.get('Content-Type'),
                    'cache_status':response.headers.get('X-Vercel-Cache')}
            if read_public:
                content=response.read(2_000_001)
                record['bytes']=len(content)
                record['sha256']=sha256(content).hexdigest()
                if path.endswith('.ics'):
                    record['calendar_fields_sha256']=sha256('\n'.join(content.decode().splitlines()).encode()).hexdigest()
            return record
    public=[]
    for source in sorted((ROOT/'public-site').rglob('*')):
        if source.is_file():
            relative=source.relative_to(ROOT/'public-site').as_posix()
            public.append((source,'/'+relative))
    def compare(entry):
        source,path=entry
        record=request(path,True)
        record['snapshot_sha256']=sha256(source.read_bytes()).hexdigest()
        record['matches_snapshot']=record.get('status')==200 and record.get('sha256')==record['snapshot_sha256']
        record['content_equivalent']=record['matches_snapshot']
        if source.suffix=='.ics' and record.get('status')==200:
            record['content_equivalent']=record.get('calendar_fields_sha256')==sha256('\n'.join(source.read_text().splitlines()).encode()).hexdigest()
        return record
    with ThreadPoolExecutor(max_workers=4) as workers:
        comparisons=list(workers.map(compare,public))
        private=list(workers.map(request,PRIVATE))
    result={'origin':ORIGIN,'scope':'24 known customer snapshot bodies and sixteen private GET status probes without reading their bodies; no credentials, writes, or stress load',
        'public':comparisons,'private_statuses':private,
        'public_matches':sum(row['matches_snapshot'] for row in comparisons),
        'public_content_equivalent':sum(row['content_equivalent'] for row in comparisons),
        'public_checked':len(comparisons),'private_denied':sum(row.get('status') in (401,403,404) for row in private),
        'private_checked':len(private)}
    result['result']='passed' if result['public_content_equivalent']==len(comparisons) and result['private_denied']==len(private) else 'differences_or_unverified'
    (evidence/'result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({key:value for key,value in result.items() if key not in ('public','private_statuses')},indent=2),flush=True)

if __name__=='__main__':
    main()

"""Verify guards with disposable source copies and real disposable databases.

Only an assertion failure in the selected regression profile kills a mutant.
Import/syntax failures and timeouts do not count. The worktree is never mutated.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import mkdtemp, TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
PROFILES={
    'auth':['-m','unittest','discover','-s','tests','-p','test_staff_auth.py'],
    'export':['-m','unittest','discover','-s','tests','-p','test_staff_export_status.py'],
    'tenant':['scripts/check_staff_schema.sh','--authorization-matrix'],
    'stale':['scripts/check_staff_schema.sh','--correction-race'],
    'access':['scripts/check_staff_schema.sh','--owner-conflicts','1'],
    'coverage':['scripts/check_staff_schema.sh','--coverage-races','1'],
    'pdf':['scripts/check_staff_schema.sh','--pdf-edges'],
    'browser':['scripts/check_staff_schema.sh','--browser-failures'],
}
MUTATIONS=[
 ('Owner token format guard removed','auth',[('staff_auth.py','if not OWNER_SESSION.fullmatch(token):','if False:')]),
 ('Employee tenant join removed','tenant',[('staff_repository.py',
     'join trunks_staff.owner_users o using (organization_id)\n                   left join trunks_staff.employee_pin_credentials',
     'join trunks_staff.owner_users o on true\n                   left join trunks_staff.employee_pin_credentials')]),
 ('Stale clock-in guard removed','stale',[('staff_repository.py','if closed_since_sign_in:','if False:')]),
 ('Duplicate receipt replaced with a new ID','stale',[('staff_repository.py',
     'if session[1] is not None:\n                    return session[1]',
     'if session[1] is not None:\n                    return UUID(int=0)')]),
 ('Concurrent owner access revision ignored','access',[('staff_repository.py',
     'if not hmac.compare_digest(self._access_version(employee_id, *state), expected_version):',
     'if False:')]),
 ('Resolved coverage conflict ignored','coverage',[(filename,"if offer.status <> 'Offered' then","if false then")
     for filename in ('supabase/staff-foundation.sql','supabase/staff-coverage-lock-order.sql')]),
 ('Failed export falsely completed','export',[('staff_reports.py',"pending.update(status='failed',", "pending.update(status='completed', sha256='0'*64, row_count=0,")]),
 ('Completed archive allowed regeneration','export',[('staff_reports.py',"if job and job['status'] == 'completed':\n        # Never rebuild", "if False:\n        # Never rebuild")]),
 ('Pride Ledger row total omitted','pdf',[('supabase-owner.js','money(card.barback_earnings), money(card.total_reported),','money(card.barback_earnings), money(null),')]),
 ('Incomplete overview employee row accepted','browser',[('supabase-owner.js',"return rows('employees', worker) && rows('report_employees', worker) &&", "return rows('employees', value => true) && rows('report_employees', worker) &&")]),
]

def main():
    evidence=Path(mkdtemp(prefix='trunks-workflow-mutations-'))
    print(f'Mutation evidence: {evidence}',flush=True)
    originals={str(path.relative_to(ROOT)):path.read_bytes() for path in ROOT.glob('*.py')}
    outcomes=[]
    with TemporaryDirectory(prefix='trunks-mutant-source-') as scratch:
        target=Path(scratch)
        for filename,content in originals.items():
            (target/filename).write_bytes(content)
        for folder in ('scripts','tests','supabase','templates'):
            shutil.copytree(ROOT/folder,target/folder,ignore=shutil.ignore_patterns('__pycache__'))
        for source in ROOT.glob('*.js'):
            shutil.copyfile(source,target/source.name)
        for source in ROOT.glob('*.css'):
            shutil.copyfile(source,target/source.name)
        (target/'assets').symlink_to(ROOT/'assets',target_is_directory=True)
        def run(label,profile,mutated):
            command=PROFILES[profile]
            command=([sys.executable]+command if command[0]=='-m' else ['bash']+command)
            env=dict(os.environ,TRUNKS_CHECK_PYTHON=sys.executable,PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(target))
            result=subprocess.run(command,cwd=target,env=env,capture_output=True,text=True,timeout=180)
            output=result.stdout+result.stderr
            (evidence/f'{len(outcomes):02d}-{profile}.log').write_text(output)
            detected=result.returncode!=0 and 'AssertionError' in output and not any(error in output for error in ('SyntaxError','ModuleNotFoundError','NameError'))
            passed=detected if mutated else result.returncode==0
            outcomes.append({'case':label,'profile':profile,'mutation':mutated,'passed':passed,'returncode':result.returncode})
            (evidence/'result.json').write_text(json.dumps({'result':'running','cases':outcomes},indent=2))
            print(f'{label}: {"PASS" if passed else "FAIL"}',flush=True)
            if not passed:
                (evidence/'result.json').write_text(json.dumps({'result':'failed','cases':outcomes},indent=2))
                raise AssertionError(f'Profile failed baseline or did not detect mutation: {label}; evidence {evidence}')
        for profile in PROFILES:
            run('Baseline '+profile,profile,False)
        for label,profile,replacements in MUTATIONS:
            saved={}
            try:
                for filename,before,after in replacements:
                    path=target/filename
                    content=path.read_text()
                    saved[filename]=content
                    assert content.count(before)==1,(label,filename,content.count(before))
                    changed=content.replace(before,after,1)
                    if path.suffix=='.py':
                        compile(changed,filename,'exec')
                    path.write_text(changed)
                run(label,profile,True)
            finally:
                for filename,content in saved.items():
                    (target/filename).write_text(content)
        assert all((ROOT/filename).read_bytes()==content for filename,content in originals.items()),'Worktree source changed during mutation run'
    (evidence/'result.json').write_text(json.dumps({'result':'passed','cases':outcomes,'mutants_detected':len(MUTATIONS),
        'scope':'Temporary source copies; local PostgreSQL for tenant, punch, access and coverage checks; auth/export named unit profiles'},indent=2))
    print(f'All {len(MUTATIONS)} workflow mutants detected; worktree Python modules unchanged.',flush=True)

if __name__=='__main__':
    main()

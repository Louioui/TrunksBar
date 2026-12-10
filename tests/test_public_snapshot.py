import os
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PublicSnapshotTests(unittest.TestCase):
    def test_interrupted_export_preserves_the_previous_complete_snapshot(self):
        for fault in ('route','publish'):
            with self.subTest(fault=fault):
                self.failed_export(fault)

    def failed_export(self,fault):
        with tempfile.TemporaryDirectory(prefix='trunks-export-failure-') as temporary:
            output=Path(temporary)/'snapshot'
            output.mkdir()
            previous=output/'index.html'
            previous.write_text('Previously verified customer snapshot')
            before={str(path.relative_to(output)):sha256(path.read_bytes()).hexdigest() for path in output.rglob('*') if path.is_file()}
            code="""
import runpy,sys
from pathlib import Path
from unittest.mock import patch
from flask import Response
from flask.testing import FlaskClient
original=FlaskClient.get
rename=Path.rename
fault=sys.argv[3]
def interrupted(self,path,*args,**kwargs):
    if fault=='route' and path=='/gallery':
        return Response('Synthetic public route outage',status=503)
    return original(self,path,*args,**kwargs)
def publication(self,target):
    if fault=='publish' and self.name=='next' and self.parent.name.startswith('.public-export-'):
        raise OSError('Synthetic publication outage')
    return rename(self,target)
script=sys.argv[1]
sys.argv=[script,'--output',sys.argv[2]]
with patch.object(FlaskClient,'get',interrupted),patch.object(Path,'rename',publication):
    runpy.run_path(script,run_name='__main__')
"""
            env={key:value for key,value in os.environ.items() if not key.startswith(('TRUNKS_','SUPABASE_','PG'))}
            result=subprocess.run([sys.executable,'-c',code,str(ROOT/'scripts/export_public.py'),str(output),fault],
                cwd=ROOT,env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('AssertionError' if fault=='route' else 'Synthetic publication outage',result.stderr)
            self.assertNotIn('Exported ',result.stdout)
            after={str(path.relative_to(output)):sha256(path.read_bytes()).hexdigest() for path in output.rglob('*') if path.is_file()}
            self.assertEqual(after,before,'A failed export partially rewrote the last complete snapshot')
            self.assertEqual(list(Path(temporary).glob('.public-export-*')),[])

    def test_explicit_state_exports_saved_public_content_without_changing_the_source(self):
        with tempfile.TemporaryDirectory(prefix='trunks-source-export-') as temporary:
            state=Path(temporary)/'state with spaces & punctuation'
            state.mkdir()
            output=Path(temporary)/'snapshot'
            env={key:value for key,value in os.environ.items() if not key.startswith(('TRUNKS_','SUPABASE_','PG'))}
            env.update(TRUNKS_STATE=str(state),TRUNKS_PUBLIC_URL='https://synthetic.example.invalid')
            code="""
from server import app,write
with app.app_context():
    write('DELETE FROM events',())
    write('INSERT INTO events(title,start,end,description,visible) VALUES (?,?,?,?,1)',
        ('Synthetic saved owner event','2027-06-01T18:00','2027-06-01T22:00','Synthetic content only'))
    write('UPDATE drinks SET name=?,price=? WHERE id=1',('Synthetic saved menu item','SYNTHETIC_INTERNAL_PRICE'))
"""
            subprocess.run([sys.executable,'-c',code],cwd=ROOT,env=env,capture_output=True,check=True)
            database=state/'bar.sqlite'
            before=sha256(database.read_bytes()).hexdigest()
            subprocess.run([sys.executable,str(ROOT/'scripts/export_public.py'),'--state',str(state),'--output',str(output)],
                cwd=ROOT,env=env,capture_output=True,check=True)
            self.assertEqual(sha256(database.read_bytes()).hexdigest(),before)
            self.assertFalse((state/'bar.sqlite?mode=ro').exists())
            self.assertIn('Synthetic saved owner event',(output/'events/index.html').read_text())
            self.assertIn('Synthetic saved menu item',(output/'menu/index.html').read_text())
            for html in output.rglob('*.html'):
                self.assertNotIn('SYNTHETIC_INTERNAL_PRICE',html.read_text())

    def test_missing_explicit_state_fails_without_creating_a_database_or_replacing_output(self):
        with tempfile.TemporaryDirectory(prefix='trunks-missing-export-') as temporary:
            state=Path(temporary)/'state';state.mkdir()
            output=Path(temporary)/'snapshot';output.mkdir()
            previous=output/'index.html';previous.write_text('Previous customer snapshot')
            env={key:value for key,value in os.environ.items() if not key.startswith(('TRUNKS_','SUPABASE_','PG'))}
            result=subprocess.run([sys.executable,str(ROOT/'scripts/export_public.py'),'--state',str(state),'--output',str(output)],
                cwd=ROOT,env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertEqual(previous.read_text(),'Previous customer snapshot')
            self.assertEqual(list(state.iterdir()),[])

    @unittest.skipUnless(shutil.which("node"), "Node is required for the static build")
    def test_build_rejects_private_routes_files_links_and_secrets_preserving_previous_build(self):
        for name, content in (
            ("owner/index.html", "Private owner page"),
            ("index.html", '<form action="/staff" method="post">Private sign-in</form>'),
            ("index.html", '<a href="/api/staff/owner/console">Owner console</a>'),
            ("assets/weekly.csv", "Synthetic staff export"),
            ("assets/backup.zip", "Synthetic backup archive"),
            ("assets/config.json", '{"key":"sb_secret_synthetic_test_value"}'),
            ("assets/config.txt", "postgresql://synthetic.invalid/test"),
            ("assets/.env", "SYNTHETIC_VALUE=private"),
            ("assets/link.txt", None),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                for folder in ("scripts", "public-site", "assets", "public-dist"):
                    (root / folder).mkdir()
                script = root / "scripts/build_public.cjs"
                shutil.copyfile(ROOT / "scripts/build_public.cjs", script)
                previous = root / "public-dist/index.html"
                previous.write_text("Previously verified public content")
                (root / "public-site/index.html").write_text("Customer content")
                target = root / name if name.startswith("assets/") else root / "public-site" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                if content is None:
                    target.symlink_to(previous)
                else:
                    target.write_text(content)
                result = subprocess.run(["node", str(script)], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(previous.read_text(), "Previously verified public content")
                self.assertNotIn("sb_secret_synthetic_test_value", result.stderr)
                self.assertEqual(list(root.glob(".public-build-*")), [])

    def test_export_removes_obsolete_generated_event_files(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "snapshot"
            obsolete = output / "events" / "999999"
            obsolete.mkdir(parents=True)
            for name in ("index.html", "calendar.ics", "poster.jpg"):
                (obsolete / name).write_text("Previously published test content")
            unrelated = obsolete / "editor-notes.txt"
            unrelated.write_text("Keep this unmanaged file")
            env = dict(os.environ)
            env.pop("TRUNKS_SUPABASE_API", None)
            subprocess.run(
                [sys.executable, str(ROOT / "scripts/export_public.py"), "--output", str(output)],
                cwd=ROOT, env=env, check=True, capture_output=True,
            )
            self.assertEqual(list(obsolete.iterdir()), [unrelated])
            self.assertTrue((output / "index.html").is_file())
            self.assertTrue((output / "sitemap.xml").is_file())

    @unittest.skipUnless(shutil.which("node"), "Node is required for the static build")
    def test_build_replaces_stale_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("scripts", "public-site", "assets", "public-dist"):
                (root / name).mkdir()
            script = root / "scripts/build_public.cjs"
            shutil.copyfile(ROOT / "scripts/build_public.cjs", script)
            (root / "public-dist/withdrawn.html").touch()
            (root / "public-site/index.html").write_text("Public customer page")
            (root / "assets/demo.txt").write_text("Public asset")
            subprocess.run(["node", str(script)], check=True, capture_output=True)
            self.assertFalse((root / "public-dist/withdrawn.html").exists())
            self.assertTrue((root / "public-dist/index.html").is_file())
            self.assertTrue((root / "public-dist/assets/demo.txt").is_file())

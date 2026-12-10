"""Optional, pinned local axe engine for rendered-page test profiles.

The engine is supplied explicitly from an isolated test tool directory. Nothing
is downloaded or added to the customer bundle by this helper.
"""
from hashlib import sha256
import json
import os
from pathlib import Path

def engine_path():
    value=os.environ.get('TRUNKS_AXE_PATH')
    if not value:return None
    path=Path(value)
    manifest=json.loads((path.parent/'manifest.json').read_text())
    assert manifest['version']=='4.14.1' and manifest['registry_integrity_verified'] is True
    assert sha256(path.read_bytes()).hexdigest()==manifest['engine_sha256']
    return path

def audit_page(page,label,evidence):
    path=engine_path()
    if path is None:return None
    page.add_script_tag(path=str(path))
    result=page.evaluate("""async()=>await axe.run(document,{
      runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}
    })""")
    (evidence/(label+'-axe.json')).write_text(json.dumps(result,indent=2))
    return {'label':label,'engine_version':result['testEngine']['version'],
            'violations':[{'id':entry['id'],'impact':entry['impact'],'nodes':len(entry['nodes'])} for entry in result['violations']],
            'incomplete':[{'id':entry['id'],'nodes':len(entry['nodes'])} for entry in result['incomplete']],
            'passes':len(result['passes'])}

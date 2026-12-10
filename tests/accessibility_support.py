"""Optional, pinned local axe engine for rendered-page test profiles.

The engine is supplied explicitly from an isolated test tool directory. Nothing
is downloaded or added to the customer bundle by this helper.
"""
from hashlib import sha256
import json
import os
import re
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


def measure_obscured_solid_contrast(page, label, evidence):
    """Resolve only solid-color contrast measurements missed through clipping.

    Retains axe's incomplete entries. Gradients, transparency, filters and mixed
    blending fail closed instead of being represented as measured contrast.
    """
    result = json.loads((evidence/(label+'-axe.json')).read_text())
    measurements = []

    def rgba(value):
        match = re.fullmatch(r'rgba?\(([\d.,\s]+)\)', value)
        assert match, ('Unsupported color syntax', value)
        values = [float(part) for part in match[1].split(',')]
        assert len(values) in (3, 4), values
        return values[:3], values[3] if len(values) == 4 else 1

    def luminance(color):
        values = [value/255 for value in color]
        linear = [value/12.92 if value <= .04045 else ((value+.055)/1.055)**2.4 for value in values]
        return sum(value*weight for value, weight in zip(linear, (.2126, .7152, .0722)))

    for entry in result['incomplete']:
        if entry['id'] != 'color-contrast':
            continue
        for node in entry['nodes']:
            assert len(node['target']) == 1, node['target']
            selector = node['target'][0]
            measured = page.locator(selector).evaluate('''element => {
                const layers = [];
                for (let current = element; current; current = current.parentElement) {
                    const style = getComputedStyle(current);
                    layers.push({background: style.backgroundColor, image: style.backgroundImage,
                        opacity: style.opacity, filter: style.filter, blend: style.mixBlendMode,
                        backdrop: style.backdropFilter});
                }
                return {foreground: getComputedStyle(element).color, layers};
            }''')
            foreground, alpha = rgba(measured['foreground'])
            assert alpha == 1, measured
            background = None
            for layer in measured['layers']:
                assert layer['image'] == 'none' and layer['opacity'] == '1', layer
                assert layer['filter'] == 'none' and layer['blend'] == 'normal' and layer['backdrop'] == 'none', layer
                color, alpha = rgba(layer['background'])
                assert alpha in (0, 1), layer
                if background is None and alpha == 1:
                    background = color
            assert background is not None, measured
            light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
            ratio = (light+.05)/(dark+.05)
            measurements.append({'selector': selector, 'foreground': measured['foreground'],
                'background_rgb': background, 'contrast_ratio': round(ratio, 4),
                'required_ratio': 4.5, 'result': 'passed' if ratio >= 4.5 else 'failed'})
            assert ratio >= 4.5, measurements[-1]
    (evidence/(label+'-solid-contrast.json')).write_text(json.dumps(measurements, indent=2))
    return measurements

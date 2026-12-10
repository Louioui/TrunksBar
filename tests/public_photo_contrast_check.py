"""Conservative rendered contrast checks with deliberately white test photos.

Unlike an axe gradient-incomplete result, this samples the rendered backdrop
under each text run after making only its foreground transparent. It does not
establish full WCAG conformance or analyze every photographic composition.
"""
from functools import partial
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from io import BytesIO
import json
import math
from pathlib import Path
from tempfile import mkdtemp
from threading import Thread

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass

class LocalServer(ThreadingHTTPServer):request_queue_size=128

def luminance(rgb):
    values=[value/255 for value in rgb]
    linear=[value/12.92 if value<=.04045 else ((value+.055)/1.055)**2.4 for value in values]
    return sum(a*b for a,b in zip(linear,(.2126,.7152,.0722)))

def contrast(first,second):
    first,second=sorted((luminance(first),luminance(second)))
    return (second+.05)/(first+.05)

def main():
    evidence=Path(mkdtemp(prefix='trunks-photo-contrast-'))
    print(f'Photographic text contrast evidence: {evidence}',flush=True)
    server=LocalServer(('127.0.0.1',0),partial(Quiet,directory=str(ROOT/'public-dist')))
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    white=BytesIO();Image.new('RGB',(16,16),'white').save(white,format='PNG')
    results=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            for width in (320,390,768,1180):
                page=browser.new_page(viewport={'width':width,'height':900},device_scale_factor=1,reduced_motion='reduce')
                page.route('**/assets/photography/**',lambda route:route.fulfill(status=200,body=white.getvalue(),content_type='image/png'))
                page.goto(f'http://127.0.0.1:{server.server_port}/gallery/',wait_until='networkidle')
                page.evaluate('document.fonts.ready')
                geometry=page.locator('.night-photo-caption').evaluate_all("""elements=>elements.map(element=>{
                  const range=document.createRange();range.selectNodeContents(element.firstChild);
                  return {label:element.firstChild.textContent,color:getComputedStyle(element).color,
                    rects:[...range.getClientRects()].map(r=>({x:r.x+scrollX,y:r.y+scrollY,width:r.width,height:r.height}))};
                })""")
                # The image can load lazily; make each caption's associated
                # picture complete before sampling its white backdrop.
                for index in range(page.locator('.night-photo').count()):
                    link=page.locator('.night-photo').nth(index);link.scroll_into_view_if_needed()
                    link.locator('img').evaluate("image=>image.loading='eager'")
                    page.wait_for_function('(index)=>document.querySelectorAll(".night-photo img")[index].naturalWidth>0',arg=index)
                page.evaluate('scrollTo(0,0)')
                original=page.screenshot(full_page=True)
                (evidence/f'white-photos-{width}.png').write_bytes(original)
                page.locator('.night-photo-caption').evaluate_all("elements=>elements.forEach(element=>element.style.color='transparent')")
                backdrop=Image.open(BytesIO(page.screenshot(full_page=True))).convert('RGB')
                for item in geometry:
                    # Caption text is white in the approved gallery style.
                    assert item['color']=='rgb(255, 255, 255)',item['color']
                    minimum=21.0
                    for rect in item['rects']:
                        left=max(0,math.floor(rect['x']));right=min(backdrop.width,math.ceil(rect['x']+rect['width']))
                        top=max(0,math.floor(rect['y']));bottom=min(backdrop.height,math.ceil(rect['y']+rect['height']))
                        for y in range(top,bottom):
                            for x in range(left,right):minimum=min(minimum,contrast((255,255,255),backdrop.getpixel((x,y))))
                    results.append({'width':width,'caption':item['label'],'minimum_ratio':round(minimum,3),'required':4.5})
                page.close()
            browser.close()
        failures=[row for row in results if row['minimum_ratio']<4.5]
        (evidence/'result.json').write_text(json.dumps({'result':'failed' if failures else 'passed','checks':results,'failed_caption_runs':len(failures),
            'scope':'Conservative text-run backdrop samples against white synthetic photos at four widths; foreground temporarily transparent for sampling only'},indent=2))
        assert not failures,[(x['width'],x['caption'],x['minimum_ratio']) for x in failures[:8]]
        print(f'Passed {len(results)} caption contrast runs.',flush=True)
    finally:server.shutdown();thread.join(timeout=5)

if __name__=='__main__':main()

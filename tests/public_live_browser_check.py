"""Small read-only Chrome smoke profile on the confirmed customer domain.

No production writes, contact submissions or load testing. Browser plugin not
available; installed Playwright/Chrome fallback. Broken-photo requests are
aborted inside the test browser only.
"""
import json
from pathlib import Path
from tempfile import mkdtemp
from playwright.sync_api import sync_playwright

ORIGIN='https://trunksbar.dev'

def main():
    evidence=Path(mkdtemp(prefix='trunks-public-live-browser-'))
    print(f'Live public browser evidence: {evidence}',flush=True)
    checks=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chrome',headless=True)
        for width in (390,1180):
            context=browser.new_context(viewport={'width':width,'height':860},reduced_motion='reduce')
            page=context.new_page()
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.on('console',lambda entry:errors.append(entry.text) if entry.type=='error' else None)
            assert page.goto(ORIGIN+'/',wait_until='networkidle').status==200
            assert 'Trunks' in page.title() and page.locator('main').inner_text().strip()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            page.screenshot(path=str(evidence/f'home-{width}.png'))
            page.locator('header nav a[href="#menu"]').click()
            assert page.url.endswith('#menu')
            page.goto(ORIGIN+'/menu/')
            page.get_by_role('searchbox',name='Search drinks').fill('Trunks Bull')
            assert page.locator('.item').count()==1
            assert '$' not in page.locator('#menu').inner_text()
            page.goto(ORIGIN+'/events/')
            event=page.locator('.lineup a').first
            title=event.locator('h3').inner_text()
            event.click()
            assert title.casefold() in page.locator('main').inner_text().casefold()
            page.reload()
            assert title.casefold() in page.locator('main').inner_text().casefold()
            page.go_back()
            assert '/events/' in page.url
            page.goto(ORIGIN+'/groups/')
            assert page.locator('a[href="tel:+13106521015"]').is_visible()
            assert page.locator('form').count()==0
            page.goto(ORIGIN+'/gallery/')
            page.locator('[data-night-photo]').first.click()
            page.wait_for_function("document.querySelector('[data-photo-full]').naturalWidth>0")
            page.locator('[data-photo-next]').click()
            assert page.locator('[data-photo-count]').inner_text().startswith('2 /')
            page.keyboard.press('Escape')
            assert page.locator('.night-viewer[open]').count()==0
            assert page.locator('[data-night-photo]').first.evaluate('el=>el===document.activeElement')
            checks.append({'width':width,'normal_flow':'passed' if not errors else 'console_errors','errors':errors})
            context.close()
        page=browser.new_page(viewport={'width':390,'height':860})
        page.route('**/assets/photography/**',lambda route:route.abort())
        page.goto(ORIGIN+'/gallery/')
        page.locator('[data-night-photo]').first.click()
        page.wait_for_function("document.querySelector('[data-photo-full]').complete")
        recovery=page.locator('[data-photo-retry]').count()>0 and page.locator('[data-photo-retry]').is_visible()
        page.screenshot(path=str(evidence/'live-failed-photo.png'))
        checks.append({'browser_injected_failed_photo_recovery_deployed':recovery,
                      'scope':'client-only network abort; no hosted file changed'})
        browser.close()
    result={'result':'passed' if recovery and all(not row.get('errors') for row in checks) else 'known_deployment_difference_or_console_errors',
            'origin':ORIGIN,'checks':checks}
    (evidence/'result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2),flush=True)

if __name__=='__main__':
    main()

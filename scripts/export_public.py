"""Export only customer pages. Never export employee routes or database files."""
import argparse
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--state', type=Path, help='Optional local state to snapshot public content from')
args = parser.parse_args()

with tempfile.TemporaryDirectory(prefix='trunks-public-') as temporary:
    if args.state:
        source = sqlite3.connect(f'{args.state / "bar.sqlite"}?mode=ro', uri=True)
        destination = sqlite3.connect(Path(temporary) / 'bar.sqlite')
        source.backup(destination)
        destination.close()
        source.close()
    os.environ['TRUNKS_STATE'] = temporary
    os.environ['TRUNKS_PUBLIC_URL'] = 'https://trunksbar.dev'
    os.environ.pop('TRUNKS_PREVIEW_QR_ORIGIN', None)
    sys.path.insert(0, str(ROOT))
    from server import app, public_events

    output = ROOT / 'public-site'
    output.mkdir(exist_ok=True)
    client = app.test_client()
    with app.test_request_context('/'):
        event_ids = [event['id'] for event in public_events()]
    paths = ['/', '/menu', '/events', '/happy-hour', '/groups', '/gallery', '/qr.png',
             '/menu/qr.png', '/robots.txt', '/sitemap.xml']
    for event_id in event_ids:
        paths += [f'/events/{event_id}', f'/events/{event_id}/calendar.ics']
        poster = f'/events/{event_id}/poster.jpg'
        if client.get(poster).status_code == 200:
            paths.append(poster)

    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, (path, response.status_code)
        body = response.data
        target = output / path.lstrip('/')
        if response.mimetype == 'text/html':
            target = (output / path.lstrip('/') / 'index.html') if path != '/' else output / 'index.html'
            html = body.decode()
            html = re.sub(r' data-venue-now="[^"]*"', '', html)
            html = re.sub(r'<meta name="csrf-token"[^>]*>', '', html)
            html = re.sub(r'<a href="/staff">Owner sign-in</a>', '', html)
            html = html.replace('src="/menu-refresh.js"', 'src="/public-menu.js"')
            # Static happy-hour pages need the shared formatter without polling.
            if 'src="/public-menu.js"' not in html:
                html = html.replace('<script defer src="/site.js">', '<script defer src="/public-menu.js"></script><script defer src="/site.js">')
            if path == '/groups':
                html = re.sub(r'<form method="post" action="/groups".*?</form>',
                              '<p>Call Trunks to discuss your group size, date, and availability.</p>'
                              '<a class="btn primary" href="tel:+13106521015">Call (310) 652-1015</a>', html, flags=re.S)
            body = ('\n'.join(line.rstrip() for line in html.splitlines()) + '\n').encode()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)

    for name in ['style.css', 'app.js', 'neon.js', 'site.js', 'venue-clock.js', 'photography.css', 'photography.js']:
        content = (ROOT / name).read_text()
        if name == 'site.js':
            content = content.replace("if (syncing || document.visibilityState !== 'visible') return;",
                                      'refreshCountdown(); return; // Static site uses the device clock.\n' +
                                      "    if (syncing || document.visibilityState !== 'visible') return;")
        (output / name).write_text(content)
    (output / 'public-menu.js').write_text(
        "const clockHour = (hour, minutes = false) => (hour % 12 || 12) + "
        "(minutes ? ':00' : '') + (hour % 24 < 12 ? ' AM' : ' PM');\n"
        "function watchDrinkMenu() {}\n")
    # Fail closed if any private page or working inquiry form slips into export.
    for file in output.rglob('*.html'):
        html = file.read_text()
        assert not re.search(r'<form|href="/(?:staff|owner|team-clock)', html), file
    print(f'Exported {len(paths)} public routes to {output}.')

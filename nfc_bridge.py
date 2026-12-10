"""Local ACR122U bridge for the Team Clock. Run only on the kiosk Mac."""
import argparse
import ctypes
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from team_clock import badge_digest


class MacReader:
    def __init__(self):
        self.pcsc = ctypes.CDLL('/System/Library/Frameworks/PCSC.framework/PCSC')

    def read_uid(self):
        context = ctypes.c_uint64()
        result = self.pcsc.SCardEstablishContext(0, None, None, ctypes.byref(context))
        if result:
            raise RuntimeError(f'PC/SC unavailable: {result}')
        try:
            return self._read_uid(context)
        finally:
            self.pcsc.SCardReleaseContext(context)

    def _read_uid(self, context):
        size = ctypes.c_uint32(0)
        self.pcsc.SCardListReaders(context, None, None, ctypes.byref(size))
        if not size.value:
            raise RuntimeError('No PC/SC readers found')
        names = ctypes.create_string_buffer(size.value)
        result = self.pcsc.SCardListReaders(context, None, names, ctypes.byref(size))
        if result:
            raise RuntimeError(f'Cannot list readers: {result}')
        reader = next((name for name in names.raw.split(b'\0') if b'ACR122U' in name), None)
        if not reader:
            raise RuntimeError('ACR122U not found')
        card = ctypes.c_uint64()
        protocol = ctypes.c_uint32()
        result = self.pcsc.SCardConnect(context, reader, 2, 3, ctypes.byref(card), ctypes.byref(protocol))
        if result:
            code = result & 0xffffffff
            if code in (0x8010000C, 0x80100069):  # No smart card / card removed.
                return None
            raise RuntimeError(f'Card reader connection failed: 0x{code:08X}')
        try:
            class PCI(ctypes.Structure):
                _fields_ = [('protocol', ctypes.c_uint32), ('length', ctypes.c_uint32)]
            command = (ctypes.c_ubyte * 5)(0xFF, 0xCA, 0, 0, 0)
            response = (ctypes.c_ubyte * 258)()
            length = ctypes.c_uint32(len(response))
            pci = PCI(protocol.value, ctypes.sizeof(PCI))
            result = self.pcsc.SCardTransmit(card, ctypes.byref(pci), command, 5, None,
                                              response, ctypes.byref(length))
            if result or length.value < 3 or bytes(response[length.value - 2:length.value]) != b'\x90\x00':
                raise RuntimeError('Card UID read failed')
            return bytes(response[:length.value - 2]).hex().upper()
        finally:
            self.pcsc.SCardDisconnect(card, 0)


def credential(uid):
    if not isinstance(uid, str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}){4,10}', uid):
        raise ValueError('Invalid NFC card UID')
    return 'ACR122U-' + uid.upper()


def enroll(db_path, member, uid):
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        if not conn.execute('SELECT 1 FROM team_members WHERE id=? AND active=1', (member,)).fetchone():
            raise ValueError('Employee ID is not active')
        code = credential(uid)
        owner = conn.execute('SELECT member FROM team_badges WHERE digest=?', (badge_digest(code),)).fetchone()
        if owner and owner[0] != member:
            raise ValueError('Card is already assigned to another employee')
        now = int(time.time())
        retired = conn.execute("""UPDATE team_badges SET status='Disabled',retired=?
            WHERE member=? AND kind='NFC' AND status='Active' RETURNING id""",
            (now, member)).fetchall()
        conn.executemany('DELETE FROM team_sessions WHERE badge=?', ((row[0],) for row in retired))
        conn.executemany('INSERT INTO team_badge_events(badge,at,status,note) VALUES (?,?,?,?)',
                         ((row[0], now, 'Disabled', 'Owner replaced NFC credential') for row in retired))
        conn.execute("""INSERT INTO team_badges(member,kind,digest,issued,status)
            VALUES (?, 'NFC', ?, ?, 'Active')
            ON CONFLICT(digest) DO UPDATE SET status='Active',retired=NULL,issued=excluded.issued""",
            (member, badge_digest(code), now))
        conn.execute('INSERT INTO team_audit VALUES (?,?,?)',
                     (now, member, 'Owner replaced NFC credential' if retired else 'Owner issued NFC credential'))


def issue_qr(db_path, member, output):
    import qrcode
    code = secrets.token_urlsafe(32)
    output = Path(output)
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix='.badge-', delete=False) as staged:
            pending = Path(staged.name)
            qrcode.make(code).save(staged, format='PNG')
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            if not conn.execute('SELECT 1 FROM team_members WHERE id=? AND active=1', (member,)).fetchone():
                raise ValueError('Employee ID is not active')
            now = int(time.time())
            retired = conn.execute("""UPDATE team_badges SET status='Disabled',retired=?
                WHERE member=? AND kind='QR' AND status='Active' RETURNING id""",
                (now, member)).fetchall()
            conn.executemany('DELETE FROM team_sessions WHERE badge=?', ((row[0],) for row in retired))
            conn.executemany('INSERT INTO team_badge_events(badge,at,status,note) VALUES (?,?,?,?)',
                             ((row[0], now, 'Disabled', 'Owner replaced QR credential') for row in retired))
            conn.execute("""INSERT INTO team_badges(member,kind,digest,qr_token,issued,status)
                VALUES (?, 'QR', ?, ?, ?, 'Active')""",
                (member, badge_digest(code), code, now))
            conn.execute('INSERT INTO team_audit VALUES (?,?,?)',
                         (now, member, 'Owner replaced QR credential' if retired else 'Owner issued QR credential'))
            # A failed publish rolls back the badge replacement.
            pending.replace(output)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
    return output


def create_server(reader, origin, port):
    # The same USB reader can be reached from multiple browser tabs. Never queue another hardware call behind a stalled one.
    scan_lock = Lock()
    team_post = re.compile(
        r'/api/staff/team/(?:setup|sign-in|nfc-sign-in|sign-out|clock-in|coverage'
        r'|clock-out/[0-9a-fA-F-]{36}|coverage/[0-9a-fA-F-]{36}/(?:response|withdraw))\Z'
    )
    public_asset = re.compile(r'/assets/[A-Za-z0-9._-]+\Z')
    app_assets = {'install.js', 'app.css', 'sw.js', 'offline.html', 'kiosk.webmanifest'}
    app_assets.update(f'{kind}-{size}.png' for kind in ('team', 'kiosk') for size in (192, 512))

    class Handler(BaseHTTPRequestHandler):
        def local_origin(self):
            return f'http://127.0.0.1:{self.server.server_port}'

        def valid_host(self):
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

        def send_data(self, status, payload, content_type):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'private, no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            if urlsplit(self.path).path == '/staff-app/sw.js':
                self.send_header('Service-Worker-Allowed', '/')
            if content_type.startswith('text/html'):
                self.send_header('Content-Security-Policy',
                                 "default-src 'self'; script-src 'self'; connect-src 'self'; "
                                 "style-src 'self'; object-src 'none'; base-uri 'none'; "
                                 "frame-ancestors 'none'; form-action 'self'")
                self.send_header('X-Frame-Options', 'DENY')
            self.end_headers()
            self.wfile.write(payload)

        def proxy(self, path, method='GET', body=None):
            headers = {'Accept-Encoding': 'identity'}
            if method == 'POST':
                headers['Content-Type'] = 'application/json'
                authorization = self.headers.get('Authorization', '')
                if authorization:
                    headers['Authorization'] = authorization
            elif path == '/api/staff/team/status':
                authorization = self.headers.get('Authorization', '')
                if authorization:
                    headers['Authorization'] = authorization
            request = Request(origin + path, data=body, headers=headers, method=method)
            try:
                with urlopen(request, timeout=15) as upstream:
                    status, payload = upstream.status, upstream.read(2_000_001)
                    content_type = upstream.headers.get('Content-Type', 'application/octet-stream')
            except HTTPError as error:
                with error:
                    status, payload = error.code, error.read(2_000_001)
                    content_type = error.headers.get('Content-Type', 'application/json')
            except (URLError, TimeoutError):
                self.send_data(502, b'{"error":"Staff server unavailable. Use your PIN after reconnecting."}',
                               'application/json')
                return
            if len(payload) > 2_000_000:
                self.send_data(502, b'{"error":"Staff server response too large."}', 'application/json')
                return
            if path == '/api/staff/team/clock' and content_type.startswith('text/html'):
                payload = payload.replace(b'/staff-app/team.webmanifest', b'/staff-app/kiosk.webmanifest')
                payload = payload.replace(b'/staff-app/team-192.png', b'/staff-app/kiosk-192.png')
            self.send_data(status, payload, content_type)

        def do_OPTIONS(self):
            if (not self.valid_host()
                    or urlsplit(self.path).path != '/scan'
                    or self.headers.get('Origin') != origin
                    or self.headers.get('Access-Control-Request-Method') != 'GET'):
                self.send_response(403)
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'GET')
            if self.headers.get('Access-Control-Request-Private-Network') == 'true':
                self.send_header('Access-Control-Allow-Private-Network', 'true')
            self.send_header('Vary', 'Origin')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()

        def do_GET(self):
            if not self.valid_host():
                self.send_error(403)
                return
            path = urlsplit(self.path).path
            if path == '/clock':
                self.proxy('/api/staff/team/clock')
                return
            if path.startswith('/staff-app/') and path.removeprefix('/staff-app/') in app_assets:
                self.proxy(path)
                return
            if path in ('/supabase-clock.js', '/style.css', '/assets/favicon.svg') or public_asset.fullmatch(path):
                self.proxy(path)
                return
            if path == '/api/staff/team/status':
                if self.headers.get('Sec-Fetch-Site') != 'same-origin':
                    self.send_error(403)
                    return
                self.proxy(path)
                return
            if path != '/scan':
                self.send_error(404)
                return
            requester = self.headers.get('Origin')
            local_kiosk = (requester in (None, self.local_origin())
                           and self.headers.get('Sec-Fetch-Site') == 'same-origin')
            if requester != origin and not local_kiosk:
                self.send_response(403)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Cache-Control', 'no-store')
                if requester and requester != 'null':
                    self.send_header('Access-Control-Allow-Origin', requester)
                    self.send_header('Vary', 'Origin')
                self.end_headers()
                self.wfile.write(b'{"error":"origin_rejected"}')
                return
            try:
                if scan_lock.acquire(blocking=False):
                    try:
                        uid = reader.read_uid()
                        payload = json.dumps({'status': 'card' if uid else 'waiting',
                                              'credential': credential(uid) if uid else None}).encode()
                    finally:
                        scan_lock.release()
                else:
                    payload = b'{"status":"busy","credential":null}'
                self.send_response(200)
            except ValueError:
                payload = b'{"error":"Card UID read failed"}'
                self.send_response(503)
            except RuntimeError as error:
                payload = json.dumps({'error': str(error)}).encode()
                self.send_response(503)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Access-Control-Allow-Origin', requester or self.local_origin())
            self.send_header('Vary', 'Origin')
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            if (not self.valid_host()
                    or self.headers.get('Origin') != self.local_origin()
                    or self.headers.get('Sec-Fetch-Site') != 'same-origin'
                    or self.headers.get('Content-Type', '').split(';')[0] != 'application/json'):
                self.send_error(403)
                return
            path = urlsplit(self.path).path
            if not team_post.fullmatch(path):
                self.send_error(404)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                self.send_error(400)
                return
            if not 0 < length <= 64_000:
                self.send_error(413)
                return
            self.proxy(path, 'POST', self.rfile.read(length))

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def serve(reader, origin, port):
    create_server(reader, origin, port).serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', help='Exact Team Clock website origin, e.g. https://example.com')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--enroll', type=int, metavar='EMPLOYEE_ID')
    parser.add_argument('--issue-qr', type=int, metavar='EMPLOYEE_ID')
    parser.add_argument('--qr-output', help='Private PNG file for the QR badge')
    args = parser.parse_args()
    state = Path(os.environ.get('TRUNKS_STATE', Path.home() / '.local/share/trunks-preview'))
    if args.issue_qr:
        if not args.qr_output:
            parser.error('--qr-output is required with --issue-qr')
        print(f'QR badge saved to {issue_qr(state / "bar.sqlite", args.issue_qr, args.qr_output)}')
        return
    reader = MacReader()
    if args.enroll:
        uid = None
        print('Hold the employee card on the ACR122U reader...')
        for _ in range(100):
            uid = reader.read_uid()
            if uid:
                break
            time.sleep(0.1)
        if not uid:
            raise SystemExit('No card found within 10 seconds')
        enroll(state / 'bar.sqlite', args.enroll, uid)
        print(f'Card assigned to employee TB-{args.enroll:04d}.')
    else:
        if not args.origin or urlsplit(args.origin).path not in ('', '/'):
            parser.error('--origin must be the exact website origin')
        print(f'ACR122U kiosk ready at http://127.0.0.1:{args.port}/clock (staff server: {args.origin})')
        serve(reader, args.origin.rstrip('/'), args.port)


if __name__ == '__main__':
    main()

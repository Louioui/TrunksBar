import io
import json
import os
import re
import secrets
import sqlite3
import smtplib
import ssl
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, send_from_directory, session, url_for, Response
from urllib.parse import urlencode
from werkzeug.security import generate_password_hash, check_password_hash
from xml.sax.saxutils import escape
import click
import qrcode
from PIL import Image, ImageOps, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent
STATE = Path(os.environ.get('TRUNKS_STATE', Path.home() / '.local/share/trunks-preview'))
STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
def secret(name):
    path = STATE / name
    if not path.exists():
        with open(path, 'x') as f:
            os.chmod(path, 0o600)
            f.write(secrets.token_urlsafe(24))
    return path.read_text().strip()

app = Flask(__name__, static_folder=None)
app.secret_key = secret('session-key')
PASSWORD = os.environ.get('TRUNKS_PASSWORD') or secret('staff-password')
app.config.update(MAX_CONTENT_LENGTH=16384, SESSION_COOKIE_SAMESITE='Strict')
PUBLIC_URL = os.environ.get('TRUNKS_PUBLIC_URL', '').rstrip('/')
app.config.update(SESSION_COOKIE_SECURE=PUBLIC_URL.startswith('https://'),
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=8), TEMPLATES_AUTO_RELOAD=True)
LA = ZoneInfo('America/Los_Angeles')
seed = json.loads((ROOT/'menu.json').read_text())
def db():
    if 'db' not in g:
        g.db = sqlite3.connect(STATE/'bar.sqlite')
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close(error):
    if 'db' in g: g.db.close()

with app.app_context(), db() as conn:
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS drinks(id INTEGER PRIMARY KEY,category TEXT,name TEXT,price TEXT,visible INTEGER);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,title TEXT,start TEXT,end TEXT,description TEXT,visible INTEGER);
    CREATE TABLE IF NOT EXISTS inquiries(id INTEGER PRIMARY KEY,name TEXT,email TEXT,day TEXT,guests INTEGER,note TEXT);
    CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY,opens INTEGER,ends INTEGER);
    CREATE TABLE IF NOT EXISTS metrics(day TEXT,action TEXT,count INTEGER,PRIMARY KEY(day,action));''')
    conn.execute('CREATE TABLE IF NOT EXISTS login_attempts(ip TEXT, at REAL)')
    for table, column, kind in [('events','annual','INTEGER DEFAULT 0'),
                                ('events','featured','INTEGER DEFAULT 0'),
                                ('events','art','TEXT DEFAULT \'amber\''),
                                ('events','image','BLOB'),
                                ('events','creation_id','TEXT'),
                                ('events','version','INTEGER NOT NULL DEFAULT 0'),
                                ('drinks','creation_id','TEXT'),
                                ('drinks','version','INTEGER NOT NULL DEFAULT 0'),
                                ('settings','menu_updated','TEXT'),
                                ('inquiries','submission_id','TEXT')]:
        if column not in {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {kind}')
    conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS inquiry_submission ON inquiries(submission_id)')
    for table in ('events', 'drinks'):
        conn.execute(f'CREATE UNIQUE INDEX IF NOT EXISTS {table}_creation ON {table}(creation_id)')
    if not conn.execute('select 1 from settings').fetchone():
        conn.execute('insert into settings(id,opens,ends) values(1,13,20)')
        for cat, rows in seed.items():
            conn.executemany('insert into drinks(category,name,price,visible) values(?,?,?,1)',[(cat,n,'$'+str(p) if isinstance(p,int) else p) for n,p in rows])
        for title,m,d in [('Christmas',12,25),('New Year’s Eve',12,31),('National Margarita Day',2,22)]:
            now=datetime.now(LA)
            start=datetime(now.year,m,d,11,tzinfo=LA)
            if now>=start+timedelta(hours=15): start=start.replace(year=start.year+1)
            conn.execute('insert into events(title,start,end,description,visible,annual) values(?,?,?,?,1,1)',(title,start.strftime('%Y-%m-%dT%H:%M'),(start+timedelta(hours=15)).strftime('%Y-%m-%dT%H:%M'),'Join us at Trunks on Santa Monica Boulevard.'))

def rows(sql,args=()): return db().execute(sql,args).fetchall()
def write(sql,args):
    with db(): db().execute(sql,args)
def record(action):
    write('insert into metrics values(?,?,1) on conflict(day,action) do update set count=count+1',(datetime.now(LA).date().isoformat(),action))

def public_link(path):
    return (PUBLIC_URL or request.url_root.rstrip('/')) + path

@app.cli.command('reset-password')
def reset_password():
    password = click.prompt('New staff password', hide_input=True, confirmation_prompt=True)
    if len(password) < 12:
        raise click.ClickException('Use at least 12 characters.')
    path = STATE/'staff-password-hash'
    with open(path, 'w', opener=lambda p, flags: os.open(p, flags, 0o600)) as target:
        target.write(generate_password_hash(password))
    click.echo('Staff password updated. Existing staff sessions will ask for the new password.')

@app.cli.command('backup')
def backup():
    folder = STATE/'backups'
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder/f"trunks-{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.sqlite"
    with sqlite3.connect(target) as destination:
        db().backup(destination)
    click.echo(target)

def notify_staff(inquiry):
    host = os.environ.get('TRUNKS_SMTP_HOST')
    sender = os.environ.get('TRUNKS_MAIL_FROM')
    recipient = os.environ.get('TRUNKS_MAIL_TO')
    if not all([host, sender, recipient]):
        return
    name,email,day,guests,note = inquiry
    try:
        message = EmailMessage()
        message['Subject'] = 'New Trunks Bar group inquiry'
        message['From'], message['To'] = sender, recipient
        staff_url = (PUBLIC_URL or 'http://127.0.0.1:4180') + '/staff'
        message.set_content(f'{name}\n{email}\nPreferred date: {day}\nGuests: {guests}\n\n{note}\n\nStaff desk: {staff_url}')
        with smtplib.SMTP(host, int(os.environ.get('TRUNKS_SMTP_PORT', '587')), timeout=5) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if os.environ.get('TRUNKS_SMTP_USER'):
                smtp.login(os.environ['TRUNKS_SMTP_USER'], os.environ['TRUNKS_SMTP_PASSWORD'])
            smtp.send_message(message)
    except (OSError, ValueError, KeyError):
        app.logger.warning('Group inquiry saved. Staff email delivery failed.')
@app.before_request
def protect():
    if request.path == '/staff' and request.method == 'POST':
        request.max_content_length = 4 * 1024 * 1024
    session.setdefault('csrf',secrets.token_urlsafe(24))
    if session.get('staff'):
        path = STATE/'staff-password-hash'
        version = path.stat().st_mtime_ns if path.exists() else 0
        if session.get('staff_version', 0) != version:
            session.pop('staff', None)
    if request.method=='POST' and not secrets.compare_digest(request.form.get('csrf',''),session['csrf']): abort(403)

@app.after_request
def avoid_caching_staff(response):
    if request.path == '/staff':
        response.headers['Cache-Control'] = 'no-store'
    return response

@app.get('/assets/<path:name>')
def asset(name): return send_from_directory(ROOT/'assets',name)
@app.get('/<any(app.js,neon.js,site.js,style.css):name>')
def static_file(name): return send_from_directory(ROOT,name)
@app.template_filter('when')
def when(s): return datetime.fromisoformat(s).strftime('%b %-d, %Y · %-I:%M %p')
@app.template_filter('clock')
def clock(hour):
    hour = int(hour) % 24
    return f'{hour % 12 or 12}:00 {"AM" if hour < 12 else "PM"}'

def event_form_time(value):
    local = datetime.strptime(value, '%Y-%m-%dT%H:%M')
    aware = local.replace(tzinfo=LA)
    if aware.astimezone(timezone.utc).astimezone(LA).replace(tzinfo=None) != local:
        raise ValueError('This local time does not exist.')
    return local
def public_events():
    now = datetime.now(LA).replace(tzinfo=None)
    events = []
    for row in rows('select id,title,start,end,description,visible,annual,featured,art,image is not null as has_image from events where visible'):
        event = dict(row)
        start, end = (datetime.fromisoformat(event[key]) for key in ('start','end'))
        if event['annual'] and end <= now:
            duration = end - start
            for year in range(max(start.year + 1, now.year - 1), now.year + 9):
                try:
                    candidate = start.replace(year=year)
                except ValueError:
                    continue
                if candidate + duration > now:
                    event.update(start=candidate.isoformat(timespec='minutes'),
                                 end=(candidate + duration).isoformat(timespec='minutes'))
                    break
        events.append(event)
    return sorted(events, key=lambda event: event['start'])

def upcoming():
    return [e for e in public_events() if e['end'] > datetime.now(LA).strftime('%Y-%m-%dT%H:%M')]
@app.get('/')
@app.get('/menu')
def home():
    menu={cat:[] for cat in seed}
    for r in rows('select * from drinks where visible order by id'): menu[r['category']].append([r['name'],r['price']])
    events = upcoming()
    featured = next((event for event in events if event['featured']), None)
    return render_template('home.html',menu=menu,hours=dict(rows('select * from settings')[0]),events=events,
                           featured=featured, compact=request.path=='/menu', canonical=public_link(request.path))
@app.post('/activity/<action>')
def activity(action):
    labels={'directions':'Directions taps','call':'Call taps','group-start':'Group form starts'}
    if action not in labels: abort(404)
    record(labels[action])
    return '',204

@app.get('/menu/qr.png')
def qr():
    out=io.BytesIO()
    qrcode.make(public_link('/menu')).save(out,format='PNG')
    out.seek(0)
    return send_file(out,mimetype='image/png', as_attachment='download' in request.args, download_name='trunks-drink-menu.png')
@app.get('/events/<int:id>')
@app.get('/events/<int:id>/calendar.ics')
def event(id):
    e = next((entry for entry in public_events() if entry['id'] == id), None)
    if e is None: abort(404)
    if request.path.endswith('.ics'):
        def utc(s): return datetime.fromisoformat(s).replace(tzinfo=LA).astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        name=e['title'].replace('\\','\\\\').replace(',','\\,').replace(';','\\;')
        lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Trunks//Events//EN','BEGIN:VEVENT',f'UID:event-{id}-{e["start"][:10]}@trunksbar.local','DTSTAMP:'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'),'DTSTART:'+utc(e['start']),'DTEND:'+utc(e['end']),'SUMMARY:'+name,'LOCATION:Trunks Bar\\, 8809 Santa Monica Blvd\\, West Hollywood','END:VEVENT','END:VCALENDAR']
        record('Calendar downloads')
        return Response('\r\n'.join(lines)+'\r\n',mimetype='text/calendar',headers={'Content-Disposition':f'attachment; filename="trunks-{id}.ics"'})
    start = datetime.fromisoformat(e['start']).replace(tzinfo=LA)
    end = datetime.fromisoformat(e['end']).replace(tzinfo=LA)
    dates = '/'.join(t.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ') for t in [start,end])
    google = 'https://calendar.google.com/calendar/render?' + urlencode(dict(action='TEMPLATE',text=e['title']+' at Trunks',dates=dates,location='8809 Santa Monica Blvd, West Hollywood, CA',details=e['description']))
    schema = {'@context':'https://schema.org','@type':'Event','name':e['title'],'startDate':start.isoformat(),'endDate':end.isoformat(),'description':e['description'],'location':{'@type':'Place','name':'Trunks Bar','address':'8809 Santa Monica Blvd, West Hollywood, CA 90069'}}
    record('Event views')
    return render_template('page.html',page='event',title=e['title'],e=e,google=google,schema=schema,
                           start_iso=start.isoformat(), canonical=public_link(request.path), description=e['description'])

@app.get('/events/<int:id>/poster.jpg')
def event_poster(id):
    result = rows('select image from events where id=? and visible and image is not null',(id,))
    if not result: abort(404)
    return Response(result[0]['image'],mimetype='image/jpeg')

@app.get('/events')
def event_index():
    future = upcoming()
    past = [e for e in reversed(public_events()) if e['id'] not in {item['id'] for item in future}]
    return render_template('page.html',page='events',title='Events',events=future,past=past,canonical=public_link('/events'))

@app.get('/happy-hour')
def happy_hour():
    hours = rows('select * from settings')[0]
    specials = rows("select name,price from drinks where visible and category='Happy Hour' order by id")
    return render_template('page.html',page='happy',title='Happy hour in West Hollywood',hours=hours,specials=specials,canonical=public_link('/happy-hour'))

@app.get('/robots.txt')
def robots():
    return Response(f'User-agent: *\nDisallow: /staff\nSitemap: {public_link("/sitemap.xml")}\n',mimetype='text/plain')

@app.get('/sitemap.xml')
def sitemap():
    paths = ['/', '/menu', '/groups', '/events', '/happy-hour']
    paths.extend(f'/events/{e["id"]}' for e in upcoming())
    urls = ''.join(f'<url><loc>{escape(public_link(path))}</loc></url>' for path in paths)
    return Response(f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',mimetype='application/xml')
@app.route('/groups',methods=['GET','POST'])
def groups():
    today = datetime.now(LA).date()
    if request.method=='POST':
        f=request.form
        fields = {key: f.get(key, '').strip() for key in ('name','email','day','guests','note')}
        submission_id = f.get('submission_id') or secrets.token_urlsafe(24)
        if not re.fullmatch(r'[\w-]{32}',submission_id): abort(400)
        try:
            valid = (
                1 <= int(fields['guests']) <= 1000 and
                datetime.strptime(fields['day'], '%Y-%m-%d').date() >= today and
                re.fullmatch(r'[^\s@]+@[^\s@]+', fields['email']) and
                bool(fields['name'])
            )
        except ValueError:
            valid = False
        if not valid:
            return render_template('page.html',page='groups',title='Group visits',today=today,
                                   canonical=public_link('/groups'), fields=fields, submission_id=submission_id,
                                   error='Enter your name, a valid email, a date today or later, and a guest count from 1 to 1,000.'), 400
        inquiry = tuple(fields.values())
        with db() as conn:
            saved = conn.execute('''insert into inquiries(name,email,day,guests,note,submission_id)
                                    values(?,?,?,?,?,?) on conflict(submission_id) do nothing''', (*inquiry,submission_id))
        if saved.rowcount:
            record('Group inquiries received')
            notify_staff(inquiry)
        session['received']=True
        return redirect('/groups',303)
    received = session.pop('received',False)
    if not received: record('Group page views')
    return render_template('page.html',page='groups',title='Group visits',received=received,today=today,
                           canonical=public_link('/groups'),fields={},submission_id=secrets.token_urlsafe(24))
@app.route('/staff',methods=['GET','POST'])
def staff():
    if request.method=='POST':
        f=request.form
        if f.get('action')=='login':
            now = datetime.now(timezone.utc).timestamp()
            ip = request.remote_addr or 'unknown'
            with db() as conn:
                conn.execute('delete from login_attempts where at<?',(now-900,))
                if conn.execute('select count(*) from login_attempts where ip=?',(ip,)).fetchone()[0] >= 8:
                    return render_template('page.html',page='staff',title='Staff desk',error='Too many attempts. Try again in 15 minutes.'),429
                conn.execute('insert into login_attempts values(?,?)',(ip,now))
            path = STATE/'staff-password-hash'
            password = f.get('password','')
            valid = check_password_hash(path.read_text(),password) if path.exists() else secrets.compare_digest(password.encode(),PASSWORD.encode())
            if not valid:
                return render_template('page.html',page='staff',title='Staff desk',error='That password didn’t match. Try again.'),403
            write('delete from login_attempts where ip=?',(ip,))
            session.clear()
            session['csrf']=secrets.token_urlsafe(24)
            session.permanent=True
            session['staff']=True
            session['staff_version']=path.stat().st_mtime_ns if path.exists() else 0
        elif not session.get('staff'): abort(403)
        elif f['action']=='logout': session.clear()
        elif f['action']=='hours':
            try: a,b=int(f['opens']),int(f['ends'])
            except ValueError: abort(400)
            if not 0<=a<b<=24:
                flash('Choose an end time after the start time.', 'error')
                session['staff_notice'] = 'hours'
                return redirect('/staff#happy-hours',303)
            write('update settings set opens=?,ends=?',(a,b))
            flash('Happy-hour times saved.')
            session['staff_notice'] = 'hours'
            return redirect('/staff#happy-hours',303)
        elif f['action'] in ('drink','event'):
            return save_staff_item(f['action'])
        return redirect('/staff',303)
    return render_staff(staff_notice=session.pop('staff_notice', None))

def render_staff(**context):
    data = {}
    if session.get('staff'):
        for table in ['drinks','settings','inquiries']: data[table]=rows('select * from '+table+' order by rowid desc')
        data['events'] = rows('select id,title,start,end,description,visible,annual,featured,art,version,image is not null as has_image from events order by id desc')
    return render_template('page.html',page='staff',title='Staff desk',cats=seed,
                           drink_key=secrets.token_urlsafe(24), event_key=secrets.token_urlsafe(24),
                           **data, **context)

def save_staff_item(kind):
    form = request.form
    item_id = form.get('id', type=int)
    version = form.get('version', type=int)
    creation_id = form.get('creation_id') or None
    visible = int('visible' in form)
    if kind == 'drink':
        table = 'drinks'
        fields = {key: form.get(key, '').strip() for key in ('category', 'name', 'price')}
    else:
        table = 'events'
        fields = {key: form.get(key, '').strip() for key in ('title', 'start', 'end', 'description')}
        fields.update(annual=int('annual' in form), featured=int('featured' in form), art=form.get('art', 'amber'))
    fields['visible'] = visible

    def invalid(message, status=400):
        draft = dict(fields, id=item_id, version=version, creation_id=creation_id)
        return render_staff(editor_error=message, draft=draft, draft_kind=kind), status

    if kind == 'drink':
        if fields['category'] not in seed or not fields['name'] or not fields['price']:
            return invalid('Choose a category and enter a drink name and price.')
    else:
        if not fields['title'] or len(fields['title'].splitlines()) != 1:
            return invalid('Enter an event name on one line.')
        try:
            start, end = (event_form_time(fields[key]) for key in ('start', 'end'))
        except ValueError:
            return invalid('Choose valid start and end times in Pacific time.')
        if end <= start:
            return invalid('Choose an end date and time after the start.')
        if fields['art'] not in ('amber','violet','emerald'):
            return invalid('Choose one of the available poster colors.')
        poster = request.files.get('poster')
        if poster and poster.filename:
            try:
                with Image.open(poster.stream, formats=['JPEG', 'PNG', 'WEBP']) as image:
                    if image.width * image.height > 20_000_000:
                        return invalid('Choose a smaller poster image.', 413)
                    resized = ImageOps.exif_transpose(image)
                    resized.thumbnail((1440, 1440))
                    output = io.BytesIO()
                    resized.convert('RGB').save(output, 'JPEG', quality=86)
                    fields['image'] = output.getvalue()
            except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
                return invalid('Choose a valid JPEG, PNG, or WebP poster.')
        elif 'remove_poster' in form:
            fields['image'] = None

    with db() as conn:
        if item_id is not None:
            assignments = ','.join(key+'=?' for key in fields)
            clause = 'id=?' if version is None else 'id=? and version=?'
            keys = (item_id,) if version is None else (item_id, version)
            saved = conn.execute(f'update {table} set {assignments},version=version+1 where {clause}', (*fields.values(), *keys))
        else:
            fields['creation_id'] = creation_id
            placeholders = ','.join('?' for _ in fields)
            saved = conn.execute(f"insert into {table}({','.join(fields)}) values({placeholders}) on conflict(creation_id) do nothing", tuple(fields.values()))
        if kind == 'drink' and saved.rowcount:
            conn.execute('update settings set menu_updated=?',(datetime.now(LA).date().isoformat(),))

    if item_id is not None and not saved.rowcount:
        current = rows(f'select version from {table} where id=?', (item_id,))
        if not current:
            flash(f'This {kind} no longer exists. Add a new one if needed.', 'error')
        else:
            version = current[0]['version']
            return invalid(f'Another staff tab saved this {kind} first. Your draft is below. Review it before saving again.', 409)
    else:
        flash(f'{kind.capitalize()} saved.' if saved.rowcount else f'This {kind} was already saved.')
    session['staff_notice'] = kind
    return redirect(f'/staff#staff-{kind}s',303)

if __name__=='__main__': app.run(port=int(os.environ.get('PORT','4180')),host='127.0.0.1')

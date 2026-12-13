import io
import fcntl
import hashlib
import json
import os
import re
import secrets
import sqlite3
import smtplib
import ssl
import tempfile
from contextlib import closing
from email.message import EmailMessage
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from flask import Flask, abort, g, redirect, render_template, request, send_file, send_from_directory, session, url_for, Response
from itsdangerous import BadData, URLSafeTimedSerializer
from urllib.parse import urlencode, urlsplit
from werkzeug.exceptions import HTTPException, ServiceUnavailable
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash, check_password_hash
from xml.sax.saxutils import escape
import click
import qrcode
from PIL import Image, ImageOps, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent
ARTWORK_LIBRARY = {
    "Defaults": {
        "Default artwork": (
            ("amber", "Automatic for holiday events", None),
        ),
    },
    "Happy Hour": {
        "Happy Hour": (
            ("happy-hour-amber-glass", "Amber Glass", "happy-hour-amber-glass.png"),
            ("happy-hour-illustrated-lounge", "Illustrated Lounge", "happy-hour-illustrated-lounge.png"),
        ),
    },
    "Holidays": {
        "Cinco de Mayo": (
            ("cinco-agave-mural", "Agave After Hours · Street Art", "cinco-agave-mural.png"),
            ("cinco-tile-bar-pixel", "Turquoise Cantina · Pixel Art", "cinco-tile-bar-pixel.png"),
            ("cinco-digital-cantina", "Lime Signal Cantina · Digital Art", "cinco-digital-cantina.png"),
            ("cinco-pop-mural", "Citrus Wall · Pop Art", "cinco-pop-mural.png"),
            ("papel-picado-pulse", "Papel Picado Pulse", "papel-picado-pulse.png"),
        ),
        "Valentine's Day": (
            ("valentine-heartbeat-pop", "Heartbeat Toast · Pop Art", "valentine-heartbeat-pop.png"),
            ("valentine-ruby-booth-pixel", "Ruby Booth · Pixel Art", "valentine-ruby-booth-pixel.png"),
            ("valentine-neon-signal", "Neon Signal · Digital Art", "valentine-neon-signal.png"),
            ("valentine-booth-pixel", "Ruby Booth After Dark · Pixel Art", "valentine-booth-pixel.png"),
            ("valentine-heart-mural", "Heart Mural · Street Art", "valentine-heart-mural.png"),
            ("valentine-glass-orbit", "Valentine Glass Orbit", "valentine-glass-orbit.png"),
        ),
        "Easter": (
            ("easter-faceted-spring-cubism", "Faceted Spring · Cubism", "easter-faceted-spring-cubism.png"),
            ("easter-moonlit-garden-pixel", "Moonlit Easter Garden · Pixel Art", "easter-moonlit-garden-pixel.png"),
            ("easter-pastel-screenprint", "Pastel Egg Screenprint · Pop Art", "easter-pastel-screenprint.png"),
            ("easter-neon-garden", "Holographic Spring · Digital Art", "easter-neon-garden.png"),
            ("easter-bunny-mural", "Bunny Wall · Street Art", "easter-bunny-mural.png"),
            ("easter-glasshouse-bloom", "Glasshouse Easter Bloom", "easter-glasshouse-bloom.png"),
        ),
        "Lunar New Year": (
            ("lunar-metaphysical-courtyard", "Moon Gate Stillness · Metaphysical Art", "lunar-metaphysical-courtyard.png"),
            ("lunar-dragon-street-pixel", "Dragon Lantern Street · Pixel Art", "lunar-dragon-street-pixel.png"),
            ("lunar-lantern-theatre", "Lunar Lantern Theatre", "lunar-lantern-theatre.png"),
        ),
        "Christmas": (
            ("christmas-living-scene", "Snowman Christmas · Living Scene", "christmas-living-scene.png"),
            ("christmas", "Christmas Lights", "christmas-pixel-scene.png"),
            ("christmas-lounge", "Christmas Lounge", "christmas-lounge-pixel-scene.png"),
            ("christmas-snowglobe", "Christmas Snowglobe", "christmas-snowglobe.webp"),
            ("tinsel-reel", "Tinsel on Film", "tinsel-reel.webp"),
            ("gingerbread-marquee", "Gingerbread Marquee", "gingerbread-marquee.webp"),
            ("holiday-matchbook", "Holiday Matchbook", "holiday-matchbook.webp"),
            ("candlelit-evergreen", "Candlelit Evergreen", "candlelit-evergreen.webp"),
            ("winter-window", "Winter Window", "winter-window.webp"),
            ("ornament-orbit", "Ornament Orbit", "ornament-orbit.webp"),
            ("peppermint-lantern", "Peppermint Lantern", "peppermint-lantern.webp"),
        ),
        "New Year's Eve": (
            ("midnight-skyline-living-scene", "Midnight Skyline · Living Scene", "midnight-skyline-living-scene.png"),
            ("new-year", "New Year's Eve", "new-year-pixel-scene.png"),
            ("new-year-countdown", "New Year Countdown Bar", "new-year-countdown-bar-pixel-scene.png"),
            ("midnight-confetti", "Midnight Confetti", "midnight-confetti.webp"),
            ("rooftop-rocket", "Rooftop Rockets", "rooftop-rocket.webp"),
            ("midnight-kiss", "Midnight Kiss", "midnight-kiss.webp"),
            ("champagne-foam", "Champagne Foam", "champagne-foam.webp"),
            ("gold-rain-countdown", "Gold Rain Countdown", "gold-rain-countdown.webp"),
            ("independence-motion", "Independence Day · Moving Artwork", "independence-motion.png"),
        ),
        "Halloween": (
            ("halloween", "Halloween Night", "halloween-pixel-scene.png"),
            ("halloween-costume", "Halloween Costume Lounge", "halloween-costume-pixel-scene.png"),
            ("halloween-shadow-puppets", "Halloween Shadow Puppets", "halloween-shadow-puppets.webp"),
            ("halloween-shadow-theatre", "Halloween Shadow Theatre · Moving Artwork", "halloween-shadow-theatre.png"),
            ("haunted-jukebox", "Haunted Jukebox", "haunted-jukebox.webp"),
            ("black-cat-booth", "Black Cat Booth", "black-cat-booth.webp"),
            ("phantom-coupe", "Phantom Coupe", "phantom-coupe.webp"),
            ("monster-newsprint", "Monster Newsprint", "monster-newsprint.webp"),
            ("moonlit-mask", "Moonlit Mask", "moonlit-mask.webp"),
            ("pumpkin-radio", "Pumpkin Radio", "pumpkin-radio.webp"),
            ("witchlight-window", "Witchlight Window", "witchlight-window.webp"),
        ),
        "Thanksgiving": (
            ("thanksgiving-golden-river-painting", "Golden River · Post-impressionism", "thanksgiving-golden-river-painting.png"),
            ("thanksgiving-copper-glow-pixel", "Copper Harvest Glow · Pixel Art", "thanksgiving-copper-glow-pixel.png"),
            ("thanksgiving-wheatpaste", "Shared Harvest · Street Art", "thanksgiving-wheatpaste.png"),
            ("thanksgiving-golden-grid", "Golden Table · Digital Art", "thanksgiving-golden-grid.png"),
            ("thanksgiving-patchwork-pop", "Harvest Print · Pop Art", "thanksgiving-patchwork-pop.png"),
            ("thanksgiving-motion", "Thanksgiving · Moving Artwork", "thanksgiving-motion.png"),
        ),
        "St. Patrick's Day": (
            ("st-patricks-emerald-pixel", "Emerald Stained Glass · Pixel Art", "st-patricks-emerald-pixel.png"),
            ("st-patricks-emerald-window", "Emerald Window · Digital Pixel Art", "st-patricks-emerald-window.png"),
            ("st-patricks-lime-mural", "Lime Door · Street Art", "st-patricks-lime-mural.png"),
            ("st-patricks-pop-print", "Shamrock Print · Pop Art", "st-patricks-pop-print.png"),
            ("st-patricks-neon-grid", "Shamrock Constellation · Digital Art", "st-patricks-neon-grid.png"),
            ("st-patricks-motion", "St. Patrick's Day · Moving Artwork", "st-patricks-motion.png"),
        ),
    },
    "Cocktails": {
        "Margarita": (
            ("lime-swirl-living-scene", "Lime Swirl · Living Scene", "lime-swirl-living-scene.png"),
            ("margarita", "Margarita Party", "margarita-pixel-scene.png"),
            ("margarita-lime-pop", "Margarita Lime Pop", "margarita-lime-pop.webp"),
            ("salt-crystal", "Salt Crystal", "salt-crystal.webp"),
            ("paloma-pink", "Grapefruit Glow", "paloma-pink.webp"),
            ("lime-dive", "Lime Dive", "lime-dive.webp"),
            ("prickly-pear", "Prickly Pear Sunset", "prickly-pear.webp"),
        ),
        "Tequila": (
            ("agave-breeze-local", "Agave Breeze · Moving Artwork", "tequila-agave-noir.webp"),
            ("tequila-tasting", "Tequila Tasting", "tequila-tasting-pixel-scene.png"),
            ("tequila-agave-noir", "Tequila Agave Noir", "tequila-agave-noir.webp"),
            ("tequila-oak", "Reposado in Oak", "tequila-oak.webp"),
            ("agave-mosaic", "Agave Mosaic", "agave-mosaic.webp"),
            ("tequila-moon", "Tequila Moon", "tequila-moon.webp"),
        ),
    },
    "Pride & Community": {
        "Pride": (
            ("pride", "Pride Night", "pride-pixel-scene.png"),
            ("pride-street", "Pride Street Party", "pride-street-pixel-scene.png"),
            ("pride-prism", "Pride Prism", "pride-prism.webp"),
            ("pride-quilt", "Pride Patchwork", "pride-quilt.webp"),
            ("pride-after-rain", "Pride After the Rain", "pride-after-rain.webp"),
            ("spectrum-petals", "Spectrum Petals", "spectrum-petals.webp"),
            ("pride-chrome", "Pride in Chrome", "pride-chrome.webp"),
            ("pride-stencil", "Pride Stencil", "pride-stencil.webp"),
            ("pride-beaded", "Pride in Beads", "pride-beaded.webp"),
            ("spectrum-tide", "Spectrum Tide", "spectrum-tide.webp"),
            ("pride-neon-crosswalk-mural", "Crosswalk Mural · Street Art", "pride-neon-crosswalk-mural.png"),
            ("pride-spectrum-circuit", "Spectrum Circuit · Digital Art", "pride-spectrum-circuit.png"),
            ("pride-community-collage", "Community Cutouts · Pop Art", "pride-community-collage.png"),
            ("pride-rainbow-pixel", "Rainbow Block Party · Pixel Art", "pride-rainbow-pixel.png"),
            ("pride-pool-night", "Pool Night · Digital Art", "pride-pool-night.png"),
            ("pride-throwback-mixtape", "90s Mixtape · Pop Art", "pride-throwback-mixtape.png"),
            ("pride-margarita-flight", "Margarita Flight · Street Art", "pride-margarita-flight.png"),
            ("pride-friendsgiving", "Friendsgiving · Street Art", "pride-friendsgiving.png"),
            ("pride-neon-dancefloor", "Neon Dance Floor · Digital Art", "pride-neon-dancefloor.png"),
            ("pride-street-party", "Street Party · Street Art", "pride-street-party.png"),
            ("pride-red-dress-cocktails", "Red Dress Cocktails · Pop Art", "pride-red-dress-cocktails.png"),
            ("pride-latin-night", "Latin Night · Linocut Art", "pride-latin-night.png"),
            ("pride-tequila-tasting", "Tequila Tasting · Digital Art", "pride-tequila-tasting.png"),
            ("pride-drag-show", "Drag Show · Pop Art", "pride-drag-show.png"),
            ("pride-sunset-patio", "Sunset Patio · Digital Art", "pride-sunset-patio.png"),
            ("pride-vinyl-lounge", "Vinyl Lounge · Pop Art", "pride-vinyl-lounge.png"),
            ("pride-community-quilt", "Community Quilt · Street Art", "pride-community-quilt.png"),
            ("pride-spectrum-arcade", "Spectrum Arcade · Pixel Art", "pride-spectrum-arcade.png"),
        ),
        "Red Dress Party": (
            ("satin-breeze-local", "Satin Breeze · Moving Artwork", "red-dress-satin.webp"),
            ("red-dress", "Red Dress Party", "red-dress-pixel-scene.png"),
            ("ruby-feathers", "Ruby Feathers", "ruby-feathers.webp"),
            ("red-dress-sketch", "Red Dress Atelier", "red-dress-sketch.webp"),
        ),
    },
    "Music": {
        "DJ & Disco": (
            ("dj-strobe-motion", "DJ Strobe · Moving Artwork", "dj-strobe-motion.png"),
            ("dj", "DJ Night", "dj-night-pixel-scene.png"),
            ("disco", "Disco Dance Night", "disco-dance-pixel-scene.png"),
            ("disco-starlight", "Disco Starlight", "disco-starlight.webp"),
            ("disco-silk", "Disco in Silk", "disco-silk.webp"),
            ("headphones-wire", "Headphones & Wire", "headphones-wire.webp"),
            ("laser-cathedral", "Laser Cathedral", "laser-cathedral.webp"),
            ("music-turntable-street", "Turntable Wall · Street Art", "music-turntable-street.png"),
            ("disco-prism-digital", "Prism Floor · Digital Art", "disco-prism-digital.png"),
            ("music-jukebox-pixel", "Jukebox Glow · Pixel Art", "music-jukebox-pixel.png"),
        ),
        "Drag": (
            ("drag-spotlight-motion", "Drag Spotlight · Moving Artwork", "drag-spotlight-motion.png"),
            ("drag", "Drag Show", "drag-show-pixel-scene.png"),
            ("drag-dressing-room", "Drag Dressing Room", "drag-dressing-room.webp"),
            ("drag-paper-crown", "Drag Paper Crown", "drag-paper-crown.webp"),
        ),
        "Throwbacks": (
            ("throwback", "90s Throwback", "90s-throwback-pixel-scene.png"),
            ("mixtape-magnet", "Mixtape Magnet", "mixtape-magnet.webp"),
            ("boombox-block", "Boombox Block Party", "boombox-block.webp"),
            ("throwback-mixtape-pop", "Mixtape Floor · Pop Art", "throwback-mixtape-pop.png"),
        ),
        "Latin Night": (
            ("latin-rhythm-local", "Latin Rhythm · Moving Artwork", "latin-pressed-vinyl.webp"),
            ("latin", "Latin Night", "latin-night-pixel-scene.png"),
            ("latin-pressed-vinyl", "Latin Night on Vinyl", "latin-pressed-vinyl.webp"),
            ("salsa-shadow", "Salsa in Shadow", "salsa-shadow.webp"),
            ("conga-copper", "Copper Congas", "conga-copper.webp"),
            ("tropical-lino", "Tropical Rhythm", "tropical-lino.webp"),
            ("maracas-in-motion", "Maracas in Motion", "maracas-in-motion.webp"),
        ),
    },
    "Pool": {
        "Pool": (
            ("pool-eight-ball-motion", "Pool Eight Ball · Moving Artwork", "pool-eight-ball-motion.png"),
            ("pool", "Pool Tournament", "pool-tournament-pixel-scene.png"),
            ("break-shot", "The Break Shot", "break-shot.webp"),
            ("bank-shot", "Bank Shot Blueprint", "bank-shot.webp"),
            ("pool-neon-break", "Neon Break · Digital Art", "pool-neon-break.png"),
            ("pool-pixel-lounge", "Pixel Lounge Break · Pixel Art", "pool-pixel-lounge.png"),
            ("pool-wall-break", "Wall Break · Street Art", "pool-wall-break.png"),
            ("pool-crowd-pop", "Table Talk · Pop Art", "pool-crowd-pop.png"),
        ),
    },
}
GIF_ARTWORK = {
    "halloween-shadow-theatre",
    "thanksgiving-motion",
    "st-patricks-motion",
    "independence-motion",
    "dj-strobe-motion",
    "drag-spotlight-motion",
    "pool-eight-ball-motion",
    "papel-picado-pulse",
    "valentine-glass-orbit",
    "easter-glasshouse-bloom",
    "lunar-lantern-theatre",
    "agave-breeze-local", "satin-breeze-local", "latin-rhythm-local",
    "lime-swirl-living-scene",
    "midnight-skyline-living-scene",
    "christmas-living-scene",
    "peppermint-lantern",
    "gold-rain-countdown",
    "witchlight-window",
    "spectrum-tide",
    "laser-cathedral",
    "maracas-in-motion",
    "champagne-foam",
    "rooftop-rocket",
    "winter-window",
    "lime-dive",
    "pride-chrome",
}
MOTION_ARTWORK = GIF_ARTWORK | {
    "winter-window",
    "rooftop-rocket",
    "champagne-foam",
    "phantom-coupe",
    "lime-dive",
    "pride-chrome",
}
POSTER_THEMES = {
    key: (name, image)
    for category in ARTWORK_LIBRARY.values()
    for family in category.values()
    for key, name, image in family
}
HOLIDAY_ART = {'christmas': 'christmas', "new year's eve": 'new-year',
               'national margarita day': 'margarita'}


def event_art_scene(event):
    art = event['art']
    if art == 'amber':
        title = event['title'].strip().casefold().replace('’', "'")
        art = HOLIDAY_ART.get(title)
    return f'{art}-scene' if art in POSTER_THEMES and art not in ('amber', 'classic-amber') else ''

def configured_public_origin(value):
    value = value.strip()
    if not value:
        return ''
    message = 'TRUNKS_PUBLIC_URL must be an HTTP or HTTPS origin without a path, query, or fragment.'
    try:
        origin = urlsplit(value)
        port = origin.port  # Validate explicit ports before building public links.
    except ValueError as error:
        raise SystemExit(message) from error
    if (origin.scheme not in ('http', 'https') or not origin.hostname or origin.username is not None
            or origin.path not in ('', '/') or origin.query or origin.fragment or port == 0
            or any(character.isspace() for character in value)):
        raise SystemExit(message)
    return f'{origin.scheme}://{origin.netloc}'

PUBLIC_URL = configured_public_origin(os.environ.get('TRUNKS_PUBLIC_URL', ''))
PREVIEW_QR_ORIGIN = configured_public_origin(os.environ.get('TRUNKS_PREVIEW_QR_ORIGIN', ''))
VENUE_ADDRESS = {
    '@type': 'PostalAddress',
    'streetAddress': '8809 Santa Monica Blvd',
    'addressLocality': 'West Hollywood',
    'addressRegion': 'CA',
    'postalCode': '90069',
    'addressCountry': 'US',
}
STATE = Path(os.environ.get('TRUNKS_STATE', Path.home() / '.local/share/trunks-preview'))
STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
def secret(name, generate=lambda: secrets.token_urlsafe(24)):
    path = STATE / name
    with open(path, 'a+', opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        file.seek(0)
        value = file.read().strip()
        if not value:
            value = generate()
            file.write(value)
            file.flush()
        return value

app = Flask(__name__, static_folder=None)
app.config['WEBSITE_ARTWORK'] = POSTER_THEMES
app.config['WEBSITE_ARTWORK_LIBRARY'] = ARTWORK_LIBRARY
STAFF_ONLY = os.environ.get('TRUNKS_STAFF_ONLY') == '1'
if STAFF_ONLY and os.environ.get('TRUNKS_SUPABASE_API') != '1':
    raise RuntimeError('Staff-only hosting requires the Supabase staff API.')
app.secret_key = secret('session-key')
OWNER_PIN_PATTERN = re.compile(r'[0-9]{7,12}')
configured_owner_pin = os.environ.get('TRUNKS_OWNER_PIN')
if configured_owner_pin and not OWNER_PIN_PATTERN.fullmatch(configured_owner_pin):
    raise ValueError('TRUNKS_OWNER_PIN must be 7–12 digits.')
legacy_pin = os.environ.get('TRUNKS_PASSWORD', '')
OWNER_PIN = configured_owner_pin or (legacy_pin if OWNER_PIN_PATTERN.fullmatch(legacy_pin) else
                                    secret('owner-pin', lambda: f'{secrets.randbelow(10**10):010d}'))
OWNER_PIN_HASH_FILE = STATE/'owner-pin-hash'
OWNER_PIN_INITIAL_VERSION = -1
MAX_POSTER_BYTES = 4 * 1024 * 1024
GROUP_SUBMISSION_ID = re.compile(r'[A-Za-z0-9_-]{32}')
# Keep the URL-encoded browser form within the request limit, including Unicode text.
GROUP_FIELD_LIMITS = {'name': 120, 'email': 254, 'note': 1200}
app.config.update(MAX_CONTENT_LENGTH=16384, SESSION_COOKIE_SAMESITE='Strict')
app.config.update(SESSION_COOKIE_SECURE=PUBLIC_URL.startswith('https://'),
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=8), TEMPLATES_AUTO_RELOAD=True)
if os.environ.get('TRUNKS_SUPABASE_API') == '1':
    import click
    from psycopg import Error as StaffDatabaseError
    from staff_api import staff_api
    from staff_auth import OWNER_PIN as STAFF_OWNER_PIN, OwnerPinLogin, SupabaseOwnerAuth
    from staff_config import validate_staff_configuration
    from staff_reports import run_scheduled_weekly_csv, write_weekly_csv
    from staff_repository import StaffRepository

    required = ('SUPABASE_URL', 'SUPABASE_ANON_KEY', 'TRUNKS_STAFF_DATABASE_URL', 'TRUNKS_STAFF_PIN_LOOKUP_KEY')
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError('Missing staff API configuration: ' + ', '.join(missing))
    enable_simulation = validate_staff_configuration(os.environ)
    report_job = os.environ.get('TRUNKS_STAFF_REPORT_JOB') == '1'
    owner_pin_login = None if report_job else OwnerPinLogin.from_environment(os.environ)
    repository = StaffRepository(
        os.environ['TRUNKS_STAFF_DATABASE_URL'],
        pin_lookup_key=os.environ['TRUNKS_STAFF_PIN_LOOKUP_KEY'].encode('utf-8'),
    )
    if not report_job:
        owner_auth = SupabaseOwnerAuth(
            os.environ['SUPABASE_URL'], os.environ['SUPABASE_ANON_KEY'], repository, pin_login=owner_pin_login,
        )
        app.register_blueprint(staff_api(
            owner_auth, repository,
            enable_simulation=enable_simulation,
            weekly_archive_dir=os.environ.get('TRUNKS_STAFF_REPORT_DIR'),
            owner_pin_only=owner_pin_login is not None,
            public_owner_id=os.environ.get('TRUNKS_STAFF_OWNER_ID'),
        ))

    @app.cli.command('reset-staff-owner-pin')
    def reset_staff_owner_pin():
        """Set the Supabase staff owner's PIN and revoke current owner sessions."""
        admin_url = os.environ.get('TRUNKS_STAFF_ADMIN_DATABASE_URL')
        if owner_pin_login is None or not admin_url:
            raise click.ClickException('Configure the staff owner and the operation-only staff administrator connection.')
        try:
            validate_staff_configuration({**os.environ, 'TRUNKS_STAFF_DATABASE_URL': admin_url})
        except RuntimeError:
            raise click.ClickException('The administrator connection must match the configured staff project.') from None
        pin = click.prompt('New staff owner PIN', hide_input=True, confirmation_prompt=True)
        if not STAFF_OWNER_PIN.fullmatch(pin):
            raise click.ClickException('Use a randomly chosen owner PIN of 7 to 12 digits.')
        admin_repository = StaffRepository(
            admin_url, pin_lookup_key=os.environ['TRUNKS_STAFF_PIN_LOOKUP_KEY'].encode('utf-8'),
        )
        try:
            updated = admin_repository.reset_owner_pin(owner_pin_login.owner_id, pin)
        except StaffDatabaseError:
            raise click.ClickException('The staff owner PIN could not be changed. Check the project and migration.') from None
        if not updated:
            raise click.ClickException('The configured user is not an active staff owner in this project.')
        click.echo('Staff owner PIN updated. Previous Owner Console sessions ended.')

    @app.cli.command('export-weekly-staff-csv')
    @click.option('--owner-id', required=True, type=click.UUID, envvar='TRUNKS_STAFF_REPORT_OWNER')
    @click.option('--output-dir', required=True, type=click.Path(file_okay=False),
                  envvar='TRUNKS_STAFF_REPORT_DIR')
    @click.option('--scheduled', is_flag=True, help='Archive the oldest week due. Weeks become eligible Monday at 6 AM Pacific.')
    def export_weekly_staff_csv(owner_id, output_dir, scheduled):
        """Generate a private staff CSV for a completed Pacific week."""
        try:
            export = run_scheduled_weekly_csv if scheduled else write_weekly_csv
            result = export(repository, owner_id, output_dir)
        except (ValueError, OSError, StaffDatabaseError) as error:
            raise click.ClickException('Weekly export failed. Check the active owner, database and private output directory.') from error
        if result is not None:
            path, count = result
            click.echo(f'{path.name} saved ({count} timecards).')

if os.environ.get('TRUNKS_TRUST_LOOPBACK_PROXY') == '1':
    direct_app = app.wsgi_app
    proxied_app = ProxyFix(direct_app, x_for=1, x_proto=1)

    def behind_loopback_proxy(environ, start_response):
        handler = proxied_app if environ.get('REMOTE_ADDR') in ('127.0.0.1', '::1') else direct_app
        return handler(environ, start_response)

    app.wsgi_app = behind_loopback_proxy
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
    BEGIN IMMEDIATE;
    CREATE TABLE IF NOT EXISTS drinks(id INTEGER PRIMARY KEY,category TEXT,name TEXT,price TEXT,visible INTEGER);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,title TEXT,start TEXT,end TEXT,description TEXT,visible INTEGER);
    CREATE TABLE IF NOT EXISTS inquiries(id INTEGER PRIMARY KEY,name TEXT,email TEXT,day TEXT,guests INTEGER,note TEXT);
    CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY,opens INTEGER,ends INTEGER);
    CREATE TABLE IF NOT EXISTS staff_sessions(token_hash TEXT PRIMARY KEY,expires REAL NOT NULL,password_version INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS metrics(day TEXT,action TEXT,count INTEGER,PRIMARY KEY(day,action));''')
    conn.execute('CREATE TABLE IF NOT EXISTS login_attempts(ip TEXT, at REAL)')
    for table, column, kind in [('events','annual','INTEGER DEFAULT 0'),
                                ('events','featured','INTEGER DEFAULT 0'),
                                ('events','art','TEXT DEFAULT \'amber\''),
                                ('events','image','BLOB'),
                                ('events','creation_id','TEXT'),
                                ('events','version','INTEGER NOT NULL DEFAULT 0'),
                                ('events','calendar_date','TEXT'),
                                ('events','calendar_modified','TEXT'),
                                ('drinks','creation_id','TEXT'),
                                ('drinks','version','INTEGER NOT NULL DEFAULT 0'),
                                ('settings','menu_updated','TEXT'),
                                ('settings','schedule_version','INTEGER NOT NULL DEFAULT 0'),
                                ('settings','happy_override','TEXT'),
                                ('settings','happy_override_until','INTEGER'),
                                ('inquiries','submission_id','TEXT'),
                                ('inquiries','notification_due','REAL'),
                                ('inquiries','notification_attempts','INTEGER NOT NULL DEFAULT 0')]:
        if column not in {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {kind}')
    conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS inquiry_submission ON inquiries(submission_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS inquiry_notification_due ON inquiries(notification_due) WHERE notification_due IS NOT NULL')
    for table in ('events', 'drinks'):
        conn.execute(f'CREATE UNIQUE INDEX IF NOT EXISTS {table}_creation ON {table}(creation_id)')
    if not conn.execute('select 1 from settings').fetchone():
        conn.execute('insert into settings(id,opens,ends) values(1,13,20)')
        for cat, rows in seed.items():
            conn.executemany('insert into drinks(category,name,price,visible) values(?,?,?,1)',[(cat,n,'$'+str(p) if isinstance(p,int) else p) for n,p in rows])
        now = datetime.now(LA)
        duration = timedelta(hours=15)
        for title, month, day in [('Christmas', 12, 25), ('New Year’s Eve', 12, 31), ('National Margarita Day', 2, 22)]:
            # The previous year's New Year's Eve can still be in progress after midnight.
            start = datetime(now.year - 1, month, day, 11, tzinfo=LA)
            while start + duration <= now:
                start = start.replace(year=start.year + 1)
            end = start + duration
            conn.execute('''INSERT INTO events(title,start,end,description,visible,annual)
                            VALUES(?,?,?,?,1,1)''',
                         (title, start.strftime('%Y-%m-%dT%H:%M'), end.strftime('%Y-%m-%dT%H:%M'),
                          'Join us at Trunks on Santa Monica Boulevard.'))
    conn.execute('''UPDATE events SET calendar_date=COALESCE(calendar_date,substr(start,1,10)),
                   calendar_modified=COALESCE(calendar_modified,?)
                   WHERE calendar_date IS NULL OR calendar_modified IS NULL''',
                 (datetime.now(timezone.utc).isoformat(),))

def rows(sql,args=()): return db().execute(sql,args).fetchall()
def write(sql,args):
    with db(): db().execute(sql,args)

def database_is_busy(error):
    # SQLite stores the primary result code in the low byte of extended errors.
    primary_code = getattr(error, 'sqlite_errorcode', 0) & 0xff
    return primary_code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)

def record(action):
    # Optional counts should never wait for a staff edit or prevent a guest response.
    try:
        with closing(sqlite3.connect(STATE/'bar.sqlite', timeout=0)) as counter, counter:
            counter.execute('''INSERT INTO metrics VALUES (?, ?, 1)
                              ON CONFLICT(day,action) DO UPDATE SET count=count+1''',
                            (datetime.now(LA).date().isoformat(), action))
    except sqlite3.Error as error:
        if not database_is_busy(error):
            app.logger.warning('Could not update the activity counter for %s.', action, exc_info=True)

@app.template_global()
def public_link(path):
    return (PUBLIC_URL or request.url_root.rstrip('/')) + path

@app.template_global()
def venue_time_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)

@app.template_global()
def script_nonce():
    if 'script_nonce' not in g:
        g.script_nonce = secrets.token_urlsafe(24)
    return g.script_nonce

def staff_pin_version():
    try:
        return OWNER_PIN_HASH_FILE.stat().st_mtime_ns
    except FileNotFoundError:
        return OWNER_PIN_INITIAL_VERSION

def staff_token_hash():
    token = session.get('staff_token')
    return hashlib.sha256(token.encode()).hexdigest() if token else None

def require_current_staff_session():
    if not session.get('staff'):
        return
    active = rows(
        'SELECT 1 FROM staff_sessions WHERE token_hash=? AND expires>? AND password_version=?',
        (staff_token_hash(), datetime.now(timezone.utc).timestamp(), staff_pin_version()),
    )
    if not active:
        session.pop('staff', None)
        session.pop('staff_token', None)
        session.pop('staff_version', None)
        session.permanent = False

def page_result_signer(purpose, binding):
    return URLSafeTimedSerializer(app.secret_key, salt=f'{purpose}:{binding}')

def read_page_result(parameter, purpose, binding):
    result = request.args.get(parameter)
    if result and binding:
        try:
            return page_result_signer(purpose, binding).loads(result, max_age=300)
        except BadData:
            pass
    return None

def staff_notice_redirect(section, message, error=False):
    # A browser's tabs share the staff cookie. Put the confirmation on its own redirect.
    signer = page_result_signer('staff-notice', session['staff_token'])
    notice = signer.dumps({'section': section, 'message': message, 'error': error})
    return redirect(url_for('staff', notice=notice, _anchor=section), 303)

@app.cli.command('reset-owner-pin')
def reset_owner_pin():
    pin = click.prompt('New owner PIN', hide_input=True, confirmation_prompt=True)
    if not OWNER_PIN_PATTERN.fullmatch(pin):
        raise click.ClickException('Use 7–12 digits.')
    hashed = generate_password_hash(pin)
    fd, temp_path = tempfile.mkstemp(dir=STATE)
    pending = Path(temp_path)
    try:
        with os.fdopen(fd, 'w') as target:
            target.write(hashed)
        pending.replace(OWNER_PIN_HASH_FILE)
    finally:
        pending.unlink(missing_ok=True)
    click.echo('Owner PIN updated. Existing owner sessions will ask for the new PIN.')

app.cli.add_command(reset_owner_pin, 'reset-password')

@app.cli.command('backup')
def backup():
    folder = STATE/'backups'
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder/f"trunks-{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.sqlite"
    with tempfile.NamedTemporaryFile(prefix='.trunks-', suffix='.tmp', dir=folder, delete=False) as staging:
        pending = Path(staging.name)
    try:
        with closing(sqlite3.connect(pending)) as destination:
            db().backup(destination)
            destination.execute('PRAGMA secure_delete=ON')
            with destination:
                destination.execute('DELETE FROM staff_sessions')
                destination.execute('DELETE FROM login_attempts')
                destination.execute('DELETE FROM team_sessions')
                destination.execute('DELETE FROM team_invitations')
                destination.execute('DELETE FROM team_attempts')
                destination.execute('UPDATE team_badges SET qr_token=NULL WHERE qr_token IS NOT NULL')
                destination.execute('UPDATE team_members SET card=NULL WHERE card IS NOT NULL')
                destination.execute('UPDATE settings SET happy_override=NULL,happy_override_until=NULL')
                destination.execute('UPDATE inquiries SET notification_due=NULL WHERE notification_due IS NOT NULL')
            # Repack the copy so free pages from historical changes do not carry old credentials.
            destination.execute('VACUUM')
            if destination.execute('PRAGMA integrity_check(1)').fetchone() != ('ok',):
                raise click.ClickException('The database backup did not pass its integrity check.')
        pending.replace(target)
    except (OSError, sqlite3.Error) as error:
        raise click.ClickException(f'Could not finish the database backup: {error}') from error
    finally:
        pending.unlink(missing_ok=True)
    click.echo(target)

def inquiry_mail_config():
    # The state marker also protects demo data when a scheduler uses server:app.
    if (STATE / '.owner-demo').is_file():
        return None
    config = tuple(os.environ.get(key) for key in ('TRUNKS_SMTP_HOST', 'TRUNKS_MAIL_FROM', 'TRUNKS_MAIL_TO'))
    return config if all(config) else None

def deliver_inquiry_notification(inquiry_id):
    config = inquiry_mail_config()
    if not config:
        return None
    host, sender, recipient = config
    now = datetime.now(timezone.utc).timestamp()
    # Claim the notification before contacting SMTP, without holding a write lock during delivery.
    with db() as conn:
        claimed = conn.execute('''
            UPDATE inquiries SET notification_due=?,notification_attempts=notification_attempts+1
            WHERE id=? AND notification_due<=?
        ''', (now + 300, inquiry_id, now))
        if not claimed.rowcount:
            return None
        inquiry = conn.execute('''
            SELECT name,email,day,guests,note,submission_id,notification_attempts
            FROM inquiries WHERE id=?
        ''', (inquiry_id,)).fetchone()
    name, email, day, guests, note, submission_id, attempts = inquiry
    accepted = False
    try:
        message = EmailMessage()
        message['Subject'] = 'New Trunks Bar group inquiry'
        message['From'], message['To'] = sender, recipient
        message['Message-ID'] = f'<inquiry-{submission_id}@trunksbar.local>'
        staff_url = (PUBLIC_URL or 'http://127.0.0.1:4180') + '/staff'
        message.set_content(f'{name}\n{email}\nPreferred date: {day}\nGuests: {guests}\n\n{note}\n\nWebsite settings: {staff_url}')
        with smtplib.SMTP(host, int(os.environ.get('TRUNKS_SMTP_PORT', '587')), timeout=5) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if os.environ.get('TRUNKS_SMTP_USER'):
                smtp.login(os.environ['TRUNKS_SMTP_USER'], os.environ['TRUNKS_SMTP_PASSWORD'])
            smtp.send_message(message)
            accepted = True
    except (OSError, ValueError, KeyError):
        if not accepted:
            app.logger.warning('Group inquiry saved. Staff email queued for retry.')
    retry_at = None
    if not accepted:
        retry_delays = (60, 300, 900, 1800, 3600)
        delay = retry_delays[min(attempts - 1, len(retry_delays) - 1)]
        retry_at = datetime.now(timezone.utc).timestamp() + delay
    # Allow longer for SQLite to record the SMTP result. A known acceptance
    # should survive ordinary write contention without sending the message again.
    with closing(sqlite3.connect(STATE/'bar.sqlite', timeout=30)) as conn, conn:
        conn.execute('UPDATE inquiries SET notification_due=? WHERE id=? AND notification_attempts=?',
                     (retry_at, inquiry_id, attempts))
    return accepted

@app.cli.command('retry-inquiry-mail')
@click.option('--limit', type=click.IntRange(1, 100), default=25, show_default=True)
def retry_inquiry_mail(limit):
    """Send queued and retried staff notifications using the configured mail provider."""
    if not inquiry_mail_config():
        click.echo('Staff email is not configured.')
        return
    # The SQLite claim allows recovery after a worker exits. The process lock
    # prevents an expired claim from overlapping with a worker that is still alive.
    with open(STATE/'inquiry-mail.lock', 'a', opener=lambda path, flags: os.open(path, flags, 0o600)) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            click.echo('Staff email delivery is already running.')
            return
        due = rows('SELECT id FROM inquiries WHERE notification_due<=? ORDER BY notification_due LIMIT ?',
                   (datetime.now(timezone.utc).timestamp(), limit))
        results = [deliver_inquiry_notification(row['id']) for row in due]
    click.echo(f'Sent {sum(result is True for result in results)}. '
               f'Rescheduled {sum(result is False for result in results)}.')

@app.before_request
def protect():
    if STAFF_ONLY:
        if request.path == '/' and request.method in ('GET', 'HEAD'):
            dashboard = '/api/staff/team/clock' if request.host.split(':', 1)[0].lower() == 'team.trunksbar.dev' else '/api/staff/owner/console'
            return redirect(dashboard, 302)
        staff_static = {'/style.css', '/supabase-owner.css', '/supabase-owner.js', '/supabase-clock.js'}
        if (request.blueprint != 'supabase_staff' and request.endpoint != 'staff_health'
                and request.endpoint not in ('asset', 'staff_app_asset') and request.path not in staff_static):
            abort(404)
    if request.blueprint == 'supabase_staff' and not request.is_secure:
        abort(403)
    if request.blueprint == 'team' and app.config['SESSION_COOKIE_SECURE'] and not request.is_secure:
        if request.method in ('GET', 'HEAD'):
            return redirect(public_link(request.full_path.rstrip('?')), 308)
        abort(403)
    if PREVIEW_QR_ORIGIN and not app.config.get('OWNER_DEMO') and request.remote_addr not in ('127.0.0.1', '::1'):
        public_routes = {
            'home', 'asset', 'static_file', 'menu_data', 'venue_time', 'qr',
            'event', 'event_index', 'event_poster', 'happy_hour',
        }
        if request.method not in ('GET', 'HEAD') or request.endpoint not in public_routes:
            abort(404)
    if request.blueprint == 'team' and not app.config['SESSION_COOKIE_SECURE']:
        if (request.remote_addr not in ('127.0.0.1', '::1')
                or urlsplit(request.host_url).hostname not in ('localhost', '127.0.0.1', '::1')):
            abort(403)
    if request.path == '/staff' and request.method == 'POST':
        request.max_content_length = MAX_POSTER_BYTES + 64 * 1024
    if request.endpoint == 'team.owner' and request.method == 'POST' and session.get('staff'):
        request.max_content_length = 2 * 1024 * 1024 + 64 * 1024
    session.setdefault('csrf',secrets.token_urlsafe(24))
    if request.endpoint == 'staff':
        require_current_staff_session()
    # The Supabase API requires an explicit bearer header and ignores cookies.
    if request.method == 'POST' and request.blueprint != 'supabase_staff':
        supplied_token = request.form.get('csrf', '').encode('utf-8')
        if not secrets.compare_digest(supplied_token, session['csrf'].encode('utf-8')):
            if request.endpoint == 'groups':
                submission_id = request.form.get('submission_id', '')
                return render_group_form(
                    fields=group_form_fields(request.form),
                    submission_id=submission_id if GROUP_SUBMISSION_ID.fullmatch(submission_id) else None,
                    error='Your session changed. Your details are still here. Review them and select Send inquiry again.',
                ), 403
            abort(403)

@app.after_request
def set_browser_headers(response):
    if request.path in ('/staff', '/groups') or response.status_code >= 400:
        response.headers['Cache-Control'] = 'private, no-store'
    elif request.endpoint in ('home', 'event', 'happy_hour') and response.mimetype == 'text/html':
        response.headers.setdefault('Cache-Control', 'private, no-cache')
    elif request.endpoint == 'event_poster':
        response.headers.setdefault('Cache-Control', 'no-cache')
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    if request.path == '/staff':
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    if response.mimetype == 'text/html':
        response.headers['X-Frame-Options'] = 'DENY'
        reader_connection = (
            "connect-src 'self' http://127.0.0.1:8765/scan; "
            if request.endpoint in ('team.clock', 'team.owner', 'supabase_staff.team_clock_page') else ''
        )
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; "
            f"script-src 'self' 'nonce-{script_nonce()}'; "
            f"{reader_connection}"
            "style-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
    return response

@app.errorhandler(HTTPException)
def website_error(error):
    response = error.get_response()
    resource_routes = {'asset', 'static_file', 'menu_data', 'venue_time', 'qr',
                       'event_poster', 'activity', 'robots', 'sitemap'}
    if (not request.accept_mimetypes.accept_html or request.endpoint in resource_routes
            or request.path.endswith('.ics')):
        return response
    messages = {
        400: ('Check the form', 'Open the form again and check the details before sending.'),
        403: ('This form couldn’t be submitted', 'Open it again and try one more time. Staff may need to sign in again.'),
        404: ('Page unavailable', 'The link may have changed. You can check the current events or open the drink menu.'),
        405: ('This action isn’t available', 'Open the page again and try from there.'),
        413: ('That submission is too large', 'Go back to the form and choose a smaller file or shorten your message.'),
        503: ('Temporarily unavailable', 'Please wait a moment and try again.'),
    }
    title, message = messages.get(error.code, ('Something went wrong', 'Please try again in a moment.'))
    staff_recovery = request.endpoint == 'staff'
    response.set_data(render_template('error.html', title=title, message=message, staff_recovery=staff_recovery))
    return response

@app.errorhandler(sqlite3.OperationalError)
def database_error(error):
    if database_is_busy(error):
        return website_error(ServiceUnavailable(retry_after=2))
    return app.handle_exception(error)

@app.get('/assets/<path:name>')
def asset(name): return send_from_directory(ROOT/'assets',name)
@app.get('/healthz')
def staff_health(): return {'status': 'ok'}
@app.get('/<any(app.js,neon.js,site.js,style.css,"venue-clock.js","menu-refresh.js","team-clock.css","team-clock.js","supabase-clock.js","supabase-owner.js","supabase-owner.css"):name>')
def static_file(name): return send_from_directory(ROOT,name)

@app.get('/staff-app/<name>')
def staff_app_asset(name):
    allowed = {'install.js', 'app.css', 'sw.js', 'offline.html',
               'team.webmanifest', 'owner.webmanifest', 'kiosk.webmanifest'}
    allowed.update(f'{kind}-{size}.png' for kind in ('team', 'owner', 'kiosk') for size in (192, 512))
    if name not in allowed:
        abort(404)
    response = send_from_directory(ROOT / 'staff-app', name)
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    if name.endswith('.webmanifest'):
        response.mimetype = 'application/manifest+json'
    if name == 'sw.js':
        response.headers['Service-Worker-Allowed'] = '/'
    return response
@app.template_filter('when')
def when(s): return datetime.fromisoformat(s).strftime('%b %-d, %Y · %-I:%M %p')
@app.template_filter('date')
def date_label(s): return datetime.fromisoformat(str(s)).strftime('%B %-d, %Y')
@app.template_filter('clock')
def clock(hour, show_minutes=True):
    hour = int(hour) % 24
    minutes = ':00' if show_minutes else ''
    return f'{hour % 12 or 12}{minutes} {"AM" if hour < 12 else "PM"}'

def event_form_time(value):
    local = datetime.strptime(value, '%Y-%m-%dT%H:%M')
    aware = local.replace(tzinfo=LA)
    try:
        round_trip = aware.astimezone(timezone.utc).astimezone(LA).replace(tzinfo=None)
    except OverflowError as error:
        raise ValueError('This local time is outside the supported calendar range.') from error
    if round_trip != local:
        raise ValueError('This local time does not exist.')
    return local

def event_instants(start, end):
    # Use the first occurrence when clocks repeat an hour. An annual repeat
    # can land in a skipped hour, which resolves to the corresponding time
    # after the jump when it is converted back to Pacific time.
    first = start.replace(tzinfo=LA, fold=0).astimezone(timezone.utc)
    last = end.replace(tzinfo=LA, fold=0).astimezone(timezone.utc)
    if last <= first and end > start:
        last = first + (end - start)
    return first, last

def public_events(now=None):
    now = now if now is not None else datetime.now(timezone.utc)
    local_year = now.astimezone(LA).year
    events = []
    invalid_event_ids = []
    for row in rows('''SELECT id,title,start,end,description,visible,annual,featured,art,version,
                       calendar_date,calendar_modified,image IS NOT NULL AS has_image
                       FROM events WHERE visible'''):
        event = dict(row)
        try:
            start, end = (datetime.fromisoformat(event[key]) for key in ('start','end'))
            if start.tzinfo is not None or end.tzinfo is not None or end <= start:
                raise ValueError('Invalid local event range')
            first, last = event_instants(start, end)
            if last <= first:
                raise ValueError('Invalid event instant range')
        except (TypeError, ValueError, OverflowError):
            invalid_event_ids.append(event['id'])
            continue
        if event['annual'] and last <= now:
            duration = end - start
            for year in range(max(start.year + 1, local_year - 1), local_year + 9):
                try:
                    candidate = start.replace(year=year)
                except ValueError:
                    continue
                try:
                    candidate_first, candidate_last = event_instants(candidate, candidate + duration)
                except OverflowError:
                    break
                if candidate_last > now:
                    first, last = candidate_first, candidate_last
                    break
        event.update(start=first.astimezone(LA).isoformat(timespec='minutes')[:16],
                     end=last.astimezone(LA).isoformat(timespec='minutes')[:16],
                     start_instant=first, end_instant=last, art_scene=event_art_scene(event),
                     art_loop=event['art'] in GIF_ARTWORK)
        events.append(event)
    if invalid_event_ids:
        app.logger.warning('Public events skipped invalid dates: count=%s, event_ids=%s',
                           len(invalid_event_ids), invalid_event_ids[:5])
    return sorted(events, key=lambda event: event['start_instant'])

def upcoming(now=None):
    now = now if now is not None else datetime.now(timezone.utc)
    return [e for e in public_events(now) if e['end_instant'] > now]

def calendar_text(value):
    value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', value)
    return (value.replace('\\', '\\\\').replace(',', '\\,').replace(';', '\\;')
                 .replace('\r\n', '\n').replace('\r', '\n').replace('\n', '\\n'))

def calendar_line(line):
    parts = []
    current = bytearray()
    for char in line:
        encoded = char.encode('utf-8')
        if len(current) + len(encoded) > 75:
            parts.append(bytes(current))
            current = bytearray(b' ')
        current.extend(encoded)
    parts.append(bytes(current))
    return b'\r\n'.join(parts)

def calendar_time(instant):
    return instant.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')

def calendar_uid(event):
    # Keep the date used by earlier downloads even if staff change the start.
    anchor = event['calendar_date'] or event['start'][:10]
    if event['annual']:
        anchor = event['start'][:4] + anchor[4:]
    return f'event-{event["id"]}-{anchor}@trunksbar.local'

def menu_state():
    with db() as conn:
        conn.execute('BEGIN')
        visible_drinks = rows('select * from drinks where visible order by id')
        hours = dict(rows('select id,opens,ends,menu_updated,happy_override,happy_override_until from settings')[0])
    menu = {category: [] for category in seed}
    for drink in visible_drinks:
        menu[drink['category']].append([drink['name'], drink['price']])
    return {'menu': menu, 'hours': hours}

def public_menu_state():
    """Return the guest menu without internal pricing data."""
    state = menu_state()
    state['menu'] = {
        category: [[name, ''] for name, _price in items]
        for category, items in state['menu'].items()
    }
    return state

def next_closing_timestamp(now=None):
    local = (now if now is not None else datetime.now(LA)).astimezone(LA)
    close_day = local.date() + timedelta(days=1 if local.hour >= 2 else 0)
    return int(datetime.combine(close_day, time(2), LA).timestamp())

def events_version(events):
    lineup = [
        [event['id'], event['title'], event['featured'], event['art_scene'], event['art_loop'],
         event['start_instant'].isoformat(), event['end_instant'].isoformat()]
        for event in events
    ]
    return hashlib.sha256(json.dumps(lineup).encode()).hexdigest()

@app.get('/menu-data')
def menu_data():
    state = public_menu_state()
    known_version = request.args.get('events_version')
    if known_version is not None:
        events = upcoming()
        version = events_version(events)
        if version != known_version:
            featured = next((event for event in events if event['featured']), None)
            template = app.jinja_env.get_template('lineup.html').module
            state['events'] = {
                'version': version,
                'spotlight': str(template.next_events(events)),
                'lineup': str(template.lineup(events, featured)),
                'starts': [event['start'] for event in events],
            }
    state['server_time'] = venue_time_ms()
    response = app.json.response(state)
    response.headers['Cache-Control'] = 'no-store'
    return response

@app.get('/venue-time')
def venue_time():
    response = app.json.response({'server_time': venue_time_ms()})
    response.headers['Cache-Control'] = 'no-store'
    return response

@app.get('/')
@app.get('/menu')
def home():
    # Keep old printed menu QR codes useful after the menu was retired.
    events = upcoming()
    featured = next((event for event in events if event['featured']), None)
    schema = {
        '@context': 'https://schema.org', '@type': 'BarOrPub',
        '@id': public_link('/#trunks-bar'), 'name': 'Trunks Bar', 'url': public_link('/'),
        'telephone': '+13106521015', 'address': VENUE_ADDRESS,
        'image': public_link(url_for('asset', name='bar.jpg')),
        'openingHoursSpecification': [
            {'@type': 'OpeningHoursSpecification', 'dayOfWeek': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'],
             'opens': '13:00', 'closes': '02:00'},
            {'@type': 'OpeningHoursSpecification', 'dayOfWeek': 'Sunday', 'opens': '12:00', 'closes': '02:00'},
        ],
    }
    state = public_menu_state()
    return render_template('home.html',events=events,featured=featured,
                           compact=False,canonical=public_link("/"),
                           events_version=events_version(events),schema=schema,
                           public_menu=state['menu'], **state)
@app.post('/activity/<action>')
def activity(action):
    labels={'directions':'Directions taps','call':'Call taps','group-start':'Group form starts'}
    if action not in labels: abort(404)
    record(labels[action])
    return '',204

@app.get('/qr.png')
@app.get('/menu/qr.png')
def qr():
    out = io.BytesIO()
    is_homepage = request.path == '/qr.png'
    path = '/' if is_homepage else '/menu'
    preview_origin = PREVIEW_QR_ORIGIN if not app.config.get('OWNER_DEMO') else ''
    target = preview_origin + path if preview_origin else public_link(path)
    filename = 'trunks-homepage.png' if is_homepage else 'trunks-drink-menu.png'
    qrcode.make(target).save(out, format='PNG')
    out.seek(0)
    response = send_file(out, mimetype='image/png', as_attachment='download' in request.args,
                         download_name=filename)
    response.headers['Cache-Control'] = 'no-store'
    return response
@app.get('/events/<int:id>')
@app.get('/events/<int:id>/calendar.ics')
def event(id):
    e = next((entry for entry in public_events() if entry['id'] == id), None)
    if e is None: abort(404)
    first, last = e['start_instant'], e['end_instant']
    location = 'Trunks Bar, 8809 Santa Monica Blvd, West Hollywood, CA 90069'
    first_stamp, last_stamp = calendar_time(first), calendar_time(last)
    if request.path.endswith('.ics'):
        revised = datetime.fromisoformat(e['calendar_modified']) if e['calendar_modified'] else datetime.now(timezone.utc)
        lines = [
            'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Trunks//Events//EN', 'BEGIN:VEVENT',
            'UID:' + calendar_uid(e), 'SEQUENCE:' + str(e['version']),
            'DTSTAMP:' + calendar_time(revised),
            'DTSTART:' + first_stamp, 'DTEND:' + last_stamp,
            'SUMMARY:' + calendar_text(e['title']),
            'DESCRIPTION:' + calendar_text(e['description'] or ''),
            'LOCATION:' + calendar_text(location),
            'URL:' + public_link(f'/events/{id}'), 'END:VEVENT', 'END:VCALENDAR',
        ]
        record('Calendar downloads')
        body = b'\r\n'.join(map(calendar_line, lines)) + b'\r\n'
        return Response(body, content_type='text/calendar; charset=utf-8', headers={
            'Content-Disposition': f'attachment; filename="trunks-{id}.ics"', 'Cache-Control': 'no-cache',
        })
    start, end = first.astimezone(LA), last.astimezone(LA)
    dates = f'{first_stamp}/{last_stamp}'
    google = 'https://calendar.google.com/calendar/render?' + urlencode(dict(action='TEMPLATE',text=e['title']+' at Trunks',dates=dates,location=location,details=e['description']))
    canonical = public_link(request.path)
    schema = {
        '@context': 'https://schema.org', '@type': 'Event', 'url': canonical, 'name': e['title'],
        'startDate': start.isoformat(), 'endDate': end.isoformat(),
        'location': {'@type': 'Place', 'name': 'Trunks Bar', 'address': VENUE_ADDRESS},
        'organizer': {'@type': 'Organization', 'name': 'Trunks Bar', 'url': public_link('/')},
    }
    if e['description']:
        schema['description'] = e['description']
    if e['has_image']:
        schema['image'] = public_link(url_for('event_poster', id=id))
    record('Event views')
    return render_template('page.html',page='event',title=e['title'],e=e,google=google,schema=schema,
                           start_iso=start.isoformat(), start_zone=start.tzname(), end_zone=end.tzname(),
                           canonical=canonical, description=e['description'])

@app.get('/events/<int:id>/poster.jpg')
def event_poster(id):
    result = rows('select image from events where id=? and visible and image is not null',(id,))
    if not result: abort(404)
    return Response(result[0]['image'],mimetype='image/jpeg')

@app.get('/events')
def event_index():
    now = datetime.now(timezone.utc)
    published = public_events(now)
    future = [e for e in published if e['end_instant'] > now]
    past = [e for e in reversed(published) if e['end_instant'] <= now]
    return render_template('page.html',page='events',title='Events',events=future,past=past,canonical=public_link('/events'))

@app.get('/gallery')
def photo_gallery():
    from photography import PHOTOS
    return render_template('gallery.html', photos=PHOTOS, canonical=public_link('/gallery'),
                           canonical_origin=PUBLIC_URL or request.host_url.rstrip('/'))

@app.get('/photography.css')
@app.get('/photography.js')
def photography_static():
    return send_from_directory(ROOT, request.path.lstrip('/'))

@app.get('/happy-hour')
def happy_hour():
    state = public_menu_state()
    return render_template('page.html', page='happy', title='Happy hour in West Hollywood',
                           hours=state['hours'], specials=state['menu']['Happy Hour'],
                           canonical=public_link('/happy-hour'))

@app.get('/accessibility')
def accessibility():
    return render_template(
        'page.html',
        page='accessibility',
        title='Accessibility',
        description='Accessibility statement and assistance information for Trunks Bar in West Hollywood.',
        canonical=public_link('/accessibility'),
    )

@app.get('/robots.txt')
def robots():
    return Response(f'User-agent: *\nDisallow:\nSitemap: {public_link("/sitemap.xml")}\n',mimetype='text/plain')

@app.get('/sitemap.xml')
def sitemap():
    paths = ['/', '/groups', '/events', '/happy-hour', '/gallery', '/accessibility']
    paths.extend(f'/events/{e["id"]}' for e in upcoming())
    urls = ''.join(f'<url><loc>{escape(public_link(path))}</loc></url>' for path in paths)
    return Response(f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',mimetype='application/xml')

def normalize_group_note(note):
    return note.replace('\r\n', '\n').replace('\r', '\n')

def group_form_fields(form):
    fields = {key: form.get(key, '').strip() for key in ('name', 'email', 'day', 'guests', 'note')}
    fields['note'] = normalize_group_note(fields['note'])
    return fields

def render_group_form(*, fields=None, submission_id=None, error=None, received=False):
    return render_template(
        'page.html', page='groups', title='Group visits', canonical=public_link('/groups'),
        today=datetime.now(LA).date(), fields=fields or {}, submission_id=submission_id or secrets.token_urlsafe(24),
        error=error, received=received, limits=GROUP_FIELD_LIMITS,
    )

@app.route('/groups',methods=['GET','POST'])
def groups():
    if request.method=='POST':
        f=request.form
        fields = group_form_fields(f)
        submission_id = f.get('submission_id') or secrets.token_urlsafe(24)
        if not GROUP_SUBMISSION_ID.fullmatch(submission_id):
            abort(400)
        for key, label in (('name', 'your name'), ('email', 'your email address'), ('note', 'the note')):
            limit = GROUP_FIELD_LIMITS[key]
            # Browser maxlength counts UTF-16 units.
            if len(fields[key].encode('utf-16-le')) // 2 > limit:
                return render_group_form(
                    fields=fields, submission_id=submission_id,
                    error=f'Keep {label} to {limit:,} characters or fewer, then try again.',
                ), 400
        try:
            guests = int(fields['guests'])
            visit_day = datetime.strptime(fields['day'], '%Y-%m-%d').date()
            valid = (
                1 <= guests <= 1000 and visit_day >= datetime.now(LA).date() and
                re.fullmatch(r'[^\s@]+@[^\s@]+', fields['email']) and
                bool(fields['name'])
            )
        except ValueError:
            valid = False
        if not valid:
            return render_group_form(
                fields=fields, submission_id=submission_id,
                error='Enter your name, a valid email, a date today or later, and a guest count from 1 to 1,000.',
            ), 400
        inquiry = (fields['name'], fields['email'], visit_day.isoformat(), guests, fields['note'])
        due = datetime.now(timezone.utc).timestamp() if inquiry_mail_config() else None
        try:
            with db() as conn:
                saved = conn.execute('''INSERT INTO inquiries(name,email,day,guests,note,submission_id,notification_due)
                                        VALUES(?,?,?,?,?,?,?) ON CONFLICT(submission_id) DO NOTHING''',
                                     (*inquiry, submission_id, due))
                inquiry_id = saved.lastrowid if saved.rowcount else None
                if inquiry_id is None:
                    original = conn.execute('SELECT name,email,day,guests,note FROM inquiries WHERE submission_id=?',
                                            (submission_id,)).fetchone()
        except sqlite3.OperationalError as error:
            if not database_is_busy(error):
                raise
            return render_group_form(
                fields=fields, submission_id=submission_id,
                error='Your inquiry is still here. Please wait a moment and select Send inquiry again.',
            ), 503, {'Retry-After': '2'}
        if inquiry_id is not None:
            record('Group inquiries received')
        elif (*original[:4], normalize_group_note(original['note'] or '')) != inquiry:
            return render_group_form(
                fields=fields,
                error='This form already sent an earlier inquiry. Review your changes and select Send inquiry to submit a new request.',
            ), 409
        signer = page_result_signer('group-receipt', session['csrf'])
        return redirect(url_for('groups', receipt=signer.dumps(secrets.token_urlsafe(12))), 303)
    received = read_page_result('receipt', 'group-receipt', session['csrf']) is not None
    if not received: record('Group page views')
    initial_fields = {'note': 'Birthday celebration'} if not received and request.args.get('occasion') == 'birthday' else None
    return render_group_form(fields=initial_fields, received=received)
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
                    return render_template('page.html',page='staff',title='Owner sign-in',error='Too many attempts. Try again in 15 minutes.'),429
                conn.execute('insert into login_attempts values(?,?)',(ip,now))
            pin = f.get('pin', f.get('password', ''))
            valid = False
            if OWNER_PIN_PATTERN.fullmatch(pin):
                try:
                    with OWNER_PIN_HASH_FILE.open() as stored:
                        version = os.fstat(stored.fileno()).st_mtime_ns
                        valid = check_password_hash(stored.read(), pin)
                except FileNotFoundError:
                    version = OWNER_PIN_INITIAL_VERSION
                    valid = secrets.compare_digest(pin, OWNER_PIN)
            if not valid:
                return render_template('page.html',page='staff',title='Owner sign-in',error='That PIN didn’t match. Try again.'),403
            token = secrets.token_urlsafe(32)
            new_hash = hashlib.sha256(token.encode()).hexdigest()
            expires = now + app.permanent_session_lifetime.total_seconds()
            with db() as conn:
                conn.execute('DELETE FROM login_attempts WHERE ip=?', (ip,))
                conn.execute(
                    'DELETE FROM staff_sessions WHERE expires<=? OR password_version!=? OR token_hash=?',
                    (now, version, staff_token_hash()),
                )
                conn.execute('INSERT INTO staff_sessions VALUES (?,?,?)', (new_hash, expires, version))
            session.clear()
            session['csrf']=secrets.token_urlsafe(24)
            session.permanent=True
            session['staff']=True
            session['staff_token']=token
        elif not session.get('staff'): abort(403)
        elif f['action']=='logout':
            write('DELETE FROM staff_sessions WHERE token_hash=?', (staff_token_hash(),))
            session.clear()
        elif f['action']=='happy-save':
            mode = f.get('mode')
            if mode == 'schedule':
                return save_happy_hours(f)
            if mode not in ('on', 'off'):
                abort(400)
            return save_happy_override(mode, f.get('schedule_version', ''))
        elif f['action']=='hours':
            return save_happy_hours(f)
        elif f['action']=='happy-mode':
            mode = f.get('mode')
            if mode not in ('on', 'off', 'schedule'):
                abort(400)
            return save_happy_override(mode)
        elif f['action'] in ('drink','event'):
            return save_staff_item(f['action'])
        return redirect('/staff',303)
    notice = read_page_result('notice', 'staff-notice', session.get('staff_token'))
    return render_staff(staff_notice=notice)

def render_staff(**context):
    data = {}
    if session.get('staff'):
        data['drinks'] = sorted(rows('select * from drinks'), key=lambda drink: (drink['name'].casefold(), drink['id']))
        for table in ['settings', 'inquiries']:
            data[table] = rows('select * from ' + table + ' order by rowid desc')
        data['events'] = rows('select id,title,start,end,description,visible,annual,featured,art,version,image is not null as has_image from events order by id desc')
        hours = data['settings'][0]
        if (hours['happy_override_until'] or 0) > datetime.now(timezone.utc).timestamp():
            data['happy_override'] = hours['happy_override']
            data['happy_override_close'] = datetime.fromtimestamp(hours['happy_override_until'], LA)
    return render_template('page.html',page='staff',title='Website settings' if session.get('staff') else 'Owner sign-in',cats=seed,
                           drink_key=secrets.token_urlsafe(24), event_key=secrets.token_urlsafe(24),
                           max_poster_bytes=MAX_POSTER_BYTES, artwork_library=ARTWORK_LIBRARY,
                           motion_artwork=MOTION_ARTWORK, gif_artwork=GIF_ARTWORK,
                           poster_themes=POSTER_THEMES, **data, **context)

def save_happy_override(mode, version=None):
    override = None if mode == 'schedule' else mode
    expiry = next_closing_timestamp() if override else None
    draft = {'mode': mode}
    try:
        with db() as conn:
            saved = conn.execute('''UPDATE settings SET happy_override=?,happy_override_until=?,
                                    schedule_version=schedule_version+1
                                    WHERE id=1 AND (? IS NULL OR schedule_version=?)''',
                                 (override, expiry, version, version))
            current = conn.execute('SELECT happy_override,happy_override_until FROM settings WHERE id=1').fetchone()
    except sqlite3.OperationalError as error:
        if not database_is_busy(error):
            raise
        if version is not None:
            draft['schedule_version'] = version
        change = {'on': 'turn Happy Hour on', 'off': 'turn Happy Hour off',
                  'schedule': 'switch to the daily schedule'}[mode]
        return render_staff(hours_draft=draft,
                            hours_error=f'Could not {change}. Wait a moment, then try again.'), 503, {'Retry-After': '2'}
    if not saved.rowcount and tuple(current) != (override, expiry):
        return render_staff(hours_draft=draft,
                            hours_error='Settings changed in another tab. Review the saved setting before applying your choice.'), 409
    messages = {'on': 'Happy hour is on until closing.', 'off': 'Happy hour is off until closing.',
                'schedule': 'Happy hour is back on the daily schedule.'}
    return staff_notice_redirect('happy-hours', messages[mode])

def save_happy_hours(form):
    opens = form.get('opens', type=int)
    ends = form.get('ends', type=int)
    if opens not in range(24) or ends not in range(1, 25):
        abort(400)
    version = form.get('schedule_version', '')
    draft = {'mode': 'schedule', 'opens': opens, 'ends': ends}
    if opens >= ends:
        draft['schedule_version'] = version
        return render_staff(hours_draft=draft, hours_error='Choose an end time after the start time.'), 400

    apply_schedule = form.get('action') == 'happy-save'
    try:
        with db() as conn:
            if apply_schedule:
                saved = conn.execute('''UPDATE settings SET opens=?,ends=?,happy_override=NULL,
                                        happy_override_until=NULL,schedule_version=schedule_version+1
                                        WHERE id=1 AND schedule_version=?
                                        AND (opens!=? OR ends!=? OR happy_override IS NOT NULL)''',
                                     (opens, ends, version, opens, ends))
            else:
                saved = conn.execute('''UPDATE settings SET opens=?,ends=?,schedule_version=schedule_version+1
                                        WHERE id=1 AND schedule_version=? AND (opens!=? OR ends!=?)''',
                                     (opens, ends, version, opens, ends))
            current = conn.execute('SELECT opens,ends,happy_override FROM settings WHERE id=1').fetchone()
    except sqlite3.OperationalError as error:
        if not database_is_busy(error):
            raise
        draft['schedule_version'] = version
        return render_staff(hours_draft=draft,
                            hours_error='The times could not be saved just now. Your choices are still here. Wait a moment, then save again.'), 503, {'Retry-After': '2'}
    already_applied = (current['opens'], current['ends']) == (opens, ends) and (
        not apply_schedule or current['happy_override'] is None
    )
    if not saved.rowcount and not already_applied:
        return render_staff(hours_draft=draft,
                            hours_error='This form is out of date. Review the saved times and your choices before saving again.'), 409

    return staff_notice_redirect('happy-hours', 'Daily hours saved and applied.' if apply_schedule else 'Happy-hour times saved.')

def save_staff_item(kind):
    form = request.form
    raw_id = form.get('id', '')
    item_id = form.get('id', type=int)
    version = form.get('version', type=int)
    creation_id = form.get('creation_id', '')
    # The simplified editor publishes on save and leaves existing scheduling flags intact.
    simple_event = kind == 'event' and form.get('event_editor') == 'simple'
    visible = int(simple_event or 'visible' in form)
    max_row_id = (1 << 63) - 1
    if kind == 'drink':
        table = 'drinks'
        fields = {key: form.get(key, '').strip() for key in ('category', 'name', 'price')}
    else:
        table = 'events'
        fields = {key: form.get(key, '').strip() for key in ('title', 'start', 'end', 'description')}
        fields['art'] = form.get('art', 'amber')
        if not simple_event:
            fields.update(annual=int('annual' in form), featured=int('featured' in form))
    fields['visible'] = visible
    poster = request.files.get('poster') if kind == 'event' else None
    selecting_poster = bool(poster and poster.filename)
    remove_poster = kind == 'event' and not selecting_poster and 'remove_poster' in form

    def finish_save(message, error=False):
        return staff_notice_redirect(f'staff-{kind}s', message, error=error)

    def invalid(message, status=400, current=None):
        draft = {key: value for key, value in fields.items() if key != 'image'}
        draft.update(id=item_id, version=version, creation_id=creation_id, remove_poster=remove_poster)
        saved_details = []
        if current is not None:
            draft['version'] = current['version']
            labels = {'name': 'Drink name', 'price': 'Displayed price', 'title': 'Event title',
                      'start': 'Starts · Pacific', 'end': 'Ends · Pacific',
                      'art': 'Poster color', 'annual': 'Repeat every year', 'featured': 'Feature on homepage',
                      'visible': 'Published', 'image': 'Event image'}
            for key, proposed in fields.items():
                value = current[key]
                if proposed == value:
                    continue
                if key in ('visible', 'annual', 'featured'):
                    value = 'Yes' if value else 'No'
                elif key == 'image':
                    value = 'Image attached' if value else 'No image'
                elif key in ('start', 'end') and value:
                    value = when(value)
                saved_details.append((labels.get(key, key.capitalize()), value or 'None'))
        page = render_staff(
            editor_error=message, draft=draft, draft_kind=kind,
            editor_saved_details=saved_details, editor_reselect_poster=selecting_poster,
        )
        if status == 503:
            return page, status, {'Retry-After': '2'}
        return page, status

    if (raw_id and (item_id is None or not 1 <= item_id <= max_row_id)) or (not raw_id and 'version' in form):
        return finish_save(f'Could not identify this {kind}. Reopen its editor and try again.', error=True)
    if item_id is not None and (version is None or not 0 <= version < max_row_id):
        current = rows(f'SELECT * FROM {table} WHERE id=?', (item_id,))
        if not current:
            return finish_save(f'This {kind} no longer exists. Add a new one if needed.', error=True)
        return invalid('This editor is out of date. Review the saved values before saving again.', 409, current[0])
    if item_id is None and not re.fullmatch(r'[A-Za-z0-9_-]{32}', creation_id):
        creation_id = ''
        return invalid(f'This add form expired. Review your draft before saving this {kind}.', 409)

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
        fields.update(start=start.isoformat(timespec='minutes'), end=end.isoformat(timespec='minutes'))
        if fields['art'] not in POSTER_THEMES:
            return invalid('Choose one of the available event themes.')
        if selecting_poster:
            try:
                poster.stream.seek(0, io.SEEK_END)
                size = poster.stream.tell()
                poster.stream.seek(0)
                if size > MAX_POSTER_BYTES:
                    return invalid('The image is too large. Choose a file up to 4 MB.', 413)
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
        elif remove_poster:
            fields['image'] = None

    stored_fields = dict(fields)
    if kind == 'event':
        stored_fields['calendar_modified'] = datetime.now(timezone.utc).isoformat()
    try:
        with db() as conn:
            if item_id is not None:
                assignments = ','.join(key+'=?' for key in stored_fields)
                saved = conn.execute(f'UPDATE {table} SET {assignments},version=version+1 WHERE id=? AND version=?',
                                     (*stored_fields.values(), item_id, version))
            else:
                new_record = dict(stored_fields, creation_id=creation_id)
                if kind == 'event':
                    new_record['calendar_date'] = fields['start'][:10]
                placeholders = ','.join('?' for _ in new_record)
                saved = conn.execute(f"INSERT INTO {table}({','.join(new_record)}) VALUES({placeholders}) ON CONFLICT(creation_id) DO NOTHING",
                                     tuple(new_record.values()))
            if kind == 'drink' and saved.rowcount:
                conn.execute('update settings set menu_updated=?',(datetime.now(LA).date().isoformat(),))
    except sqlite3.OperationalError as error:
        if not database_is_busy(error):
            raise
        return invalid(f'The {kind} could not be saved just now. Your draft is still here. Wait a moment, then save again.', 503)

    if saved.rowcount:
        return finish_save(f'{kind.capitalize()} saved.')

    if item_id is not None:
        current = rows(f'SELECT * FROM {table} WHERE id=?', (item_id,))
        if not current:
            return finish_save(f'This {kind} no longer exists. Add a new one if needed.', error=True)
        if all(current[0][key] == value for key, value in fields.items()):
            return finish_save(f'This {kind} was already saved.')
        return invalid(f'Another staff tab saved this {kind} first. Review the saved values before saving again.',
                       409, current[0])

    current = rows(f'SELECT * FROM {table} WHERE creation_id=?', (creation_id,))
    intended = dict(fields)
    if kind == 'event':
        intended.setdefault('image', None)
    if current and all(current[0][key] == value for key, value in intended.items()):
        return finish_save(f'This {kind} was already saved.')
    creation_id = ''
    return invalid(f'This form already added a {kind}. Review the draft and save it again to add a new one.', 409)

from team_clock import install as install_team_clock

install_team_clock(app, db, require_current_staff_session, public_link)

if __name__ == '__main__':
    app.run(port=int(os.environ.get('PORT', '4180')),
            host='0.0.0.0' if PREVIEW_QR_ORIGIN else '127.0.0.1')

"""Private employee timekeeping and reported tip records."""
import csv
import hashlib
import io
import re
import secrets
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import qrcode
from flask import Blueprint, abort, redirect, render_template, request, send_file, session, url_for
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash

ROLES = ('Bartender', 'Barback', 'Security', 'Manager')
PACIFIC = ZoneInfo('America/Los_Angeles')


def badge_digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def install(app, db, require_owner, public_link):
    team = Blueprint('team', __name__)
    with app.app_context(), db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS team_members (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
            pin TEXT NOT NULL, card TEXT UNIQUE, active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS team_member_profiles (
            member INTEGER PRIMARY KEY REFERENCES team_members(id),
            email TEXT NOT NULL, phone TEXT NOT NULL, hire_date TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS team_member_photos (
            member INTEGER PRIMARY KEY REFERENCES team_members(id), jpeg BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_shifts (
            id INTEGER PRIMARY KEY, member INTEGER NOT NULL, role TEXT NOT NULL,
            started INTEGER NOT NULL, ended INTEGER, tips INTEGER, barback INTEGER
        );
        CREATE UNIQUE INDEX IF NOT EXISTS team_one_open
            ON team_shifts(member) WHERE ended IS NULL;
        CREATE TABLE IF NOT EXISTS team_breaks (
            id INTEGER PRIMARY KEY, shift INTEGER NOT NULL,
            started INTEGER NOT NULL, ended INTEGER
        );
        CREATE TABLE IF NOT EXISTS team_audit (
            at INTEGER NOT NULL, member INTEGER NOT NULL, action TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_policy_audit (
            id INTEGER PRIMARY KEY, at INTEGER NOT NULL, action TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_attempts (
            client TEXT PRIMARY KEY, window INTEGER NOT NULL, attempts INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_clock_receipts (
            member INTEGER NOT NULL,
            key TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            saved_at INTEGER NOT NULL,
            PRIMARY KEY(member,key)
        );
        CREATE TABLE IF NOT EXISTS team_sessions (
            digest TEXT PRIMARY KEY,
            member INTEGER NOT NULL REFERENCES team_members(id),
            expires INTEGER NOT NULL,
            kiosk INTEGER NOT NULL,
            completed_key TEXT
        );
        CREATE TABLE IF NOT EXISTS team_badges (
            id INTEGER PRIMARY KEY,
            member INTEGER NOT NULL REFERENCES team_members(id),
            kind TEXT NOT NULL CHECK(kind IN ('NFC','QR','Legacy')),
            digest TEXT NOT NULL UNIQUE,
            qr_token TEXT,
            issued INTEGER NOT NULL,
            last_used INTEGER,
            status TEXT NOT NULL,
            retired INTEGER
        );
        CREATE UNIQUE INDEX IF NOT EXISTS team_active_badge ON team_badges(member,kind) WHERE status='Active';
        CREATE TABLE IF NOT EXISTS team_badge_events (
            id INTEGER PRIMARY KEY, badge INTEGER NOT NULL REFERENCES team_badges(id),
            at INTEGER NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_invitations (
            member INTEGER PRIMARY KEY REFERENCES team_members(id),
            digest TEXT NOT NULL UNIQUE,
            expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_tip_history (
            id INTEGER PRIMARY KEY,
            shift INTEGER NOT NULL REFERENCES team_shifts(id),
            at INTEGER NOT NULL,
            status TEXT NOT NULL,
            previous_total INTEGER NOT NULL,
            total INTEGER NOT NULL,
            reason TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS team_tip_history_shift ON team_tip_history(shift,id);
        CREATE TABLE IF NOT EXISTS team_tip_review_notes (
            id INTEGER PRIMARY KEY,
            shift INTEGER NOT NULL REFERENCES team_shifts(id),
            at INTEGER NOT NULL,
            note TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_barback_allocations (
            id INTEGER PRIMARY KEY,
            source INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            recipient INTEGER NOT NULL,
            cents INTEGER NOT NULL,
            recorded_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_tip_visibility (
            id INTEGER PRIMARY KEY CHECK(id=1), visible INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_manager_policy (
            id INTEGER PRIMARY KEY CHECK(id=1), approve INTEGER NOT NULL, correct_time INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_tip_policy (
            id INTEGER PRIMARY KEY CHECK(id=1), barback_percent INTEGER NOT NULL CHECK(barback_percent BETWEEN 0 AND 100)
        );
        CREATE TABLE IF NOT EXISTS team_tip_policy_history (
            id INTEGER PRIMARY KEY, effective_at INTEGER NOT NULL, barback_percent INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_shift_tip_policy (
            shift INTEGER PRIMARY KEY REFERENCES team_shifts(id), barback_percent INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_tip_details (
            shift INTEGER PRIMARY KEY REFERENCES team_shifts(id),
            cash INTEGER,
            card INTEGER,
            digital INTEGER,
            notes TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_correction_requests (
            id INTEGER PRIMARY KEY,
            shift INTEGER NOT NULL REFERENCES team_shifts(id),
            member INTEGER NOT NULL REFERENCES team_members(id),
            requested_at INTEGER NOT NULL,
            reason TEXT NOT NULL,
            resolved_at INTEGER,
            resolution TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS team_open_correction
            ON team_correction_requests(shift) WHERE resolved_at IS NULL;
        CREATE TABLE IF NOT EXISTS team_time_history (
            id INTEGER PRIMARY KEY,
            shift INTEGER NOT NULL REFERENCES team_shifts(id),
            at INTEGER NOT NULL,
            previous_start INTEGER NOT NULL,
            previous_end INTEGER,
            corrected_start INTEGER NOT NULL,
            corrected_end INTEGER NOT NULL,
            reason TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS team_time_history_shift ON team_time_history(shift,id);
        CREATE TABLE IF NOT EXISTS team_tip_exceptions (
            shift INTEGER PRIMARY KEY REFERENCES team_shifts(id),
            reason TEXT NOT NULL,
            approved_at INTEGER NOT NULL,
            used_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS team_manual_shifts (
            shift INTEGER PRIMARY KEY REFERENCES team_shifts(id),
            recorded_at INTEGER NOT NULL,
            reason TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_break_history (
            id INTEGER PRIMARY KEY,
            shift INTEGER NOT NULL REFERENCES team_shifts(id),
            break_id INTEGER NOT NULL REFERENCES team_breaks(id),
            at INTEGER NOT NULL,
            previous_start INTEGER,
            previous_end INTEGER,
            corrected_start INTEGER NOT NULL,
            corrected_end INTEGER NOT NULL,
            reason TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_time_acknowledgments (
            shift INTEGER NOT NULL, clock_revision INTEGER NOT NULL, break_revision INTEGER NOT NULL,
            acknowledged_at INTEGER NOT NULL,
            PRIMARY KEY(shift,clock_revision,break_revision)
        );
        CREATE TABLE IF NOT EXISTS team_shift_reassignments (
            id INTEGER PRIMARY KEY, shift INTEGER NOT NULL REFERENCES team_shifts(id),
            previous_member INTEGER NOT NULL, new_member INTEGER NOT NULL,
            at INTEGER NOT NULL, reason TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS team_breaks_shift ON team_breaks(shift);
        CREATE INDEX IF NOT EXISTS team_break_history_shift ON team_break_history(shift);
        CREATE INDEX IF NOT EXISTS team_shift_reassignments_shift ON team_shift_reassignments(shift);
        CREATE TABLE IF NOT EXISTS team_timecard_reviews (
            shift INTEGER NOT NULL REFERENCES team_shifts(id),
            version TEXT NOT NULL,
            reviewed_at INTEGER NOT NULL,
            PRIMARY KEY(shift, version)
        );
        CREATE VIEW IF NOT EXISTS team_timecard_versions AS
            SELECT s.id AS shift,
                COALESCE((SELECT MAX(id) FROM team_time_history WHERE shift=s.id),0) || ':' ||
                COALESCE((SELECT MAX(id) FROM team_break_history WHERE shift=s.id),0) || ':' ||
                COALESCE((SELECT MAX(id) FROM team_shift_reassignments WHERE shift=s.id),0) AS version
            FROM team_shifts s;
        """)
        conn.execute('BEGIN IMMEDIATE')
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='team_late_tip_entries'").fetchone():
            conn.execute("""CREATE TABLE team_late_tip_entries (
                shift INTEGER PRIMARY KEY REFERENCES team_shifts(id),
                at INTEGER NOT NULL, reason TEXT NOT NULL
            )""")
            prefix = 'Owner record-missing-tip: shift '
            for entry in conn.execute('SELECT at, action FROM team_audit WHERE action GLOB ? ORDER BY rowid',
                                      (prefix + '*',)):
                shift_id, delimiter, reason = entry['action'][len(prefix):].partition(' · ')
                if delimiter and shift_id.isascii() and shift_id.isdigit():
                    conn.execute("""INSERT OR IGNORE INTO team_late_tip_entries
                        SELECT id,?,? FROM team_shifts WHERE id=? AND tips IS NOT NULL""",
                                 (entry['at'], reason, shift_id))
        if 'adjustment' not in {row['name'] for row in conn.execute('PRAGMA table_info(team_tip_details)')}:
            conn.execute('ALTER TABLE team_tip_details ADD COLUMN adjustment INTEGER')
        for table in ('team_tip_history', 'team_time_history', 'team_break_history'):
            if 'actor' not in {row['name'] for row in conn.execute(f'PRAGMA table_info({table})')}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN actor TEXT NOT NULL DEFAULT 'Owner'")
        for table in ('team_sessions', 'team_shifts'):
            columns = {row['name'] for row in conn.execute(f'PRAGMA table_info({table})')}
            if 'identification' not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN identification TEXT NOT NULL DEFAULT 'Unknown'")
            if 'station' not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN station TEXT NOT NULL DEFAULT ''")
        if 'employee_name' not in {row['name'] for row in conn.execute('PRAGMA table_info(team_shifts)')}:
            conn.execute('ALTER TABLE team_shifts ADD COLUMN employee_name TEXT')
            conn.execute("""UPDATE team_shifts SET employee_name=(
                SELECT name FROM team_members WHERE id=team_shifts.member)""")
        member_columns = {row['name'] for row in conn.execute('PRAGMA table_info(team_members)')}
        if 'created_at' not in member_columns:
            conn.execute('ALTER TABLE team_members ADD COLUMN created_at INTEGER')
            conn.execute("""UPDATE team_members SET created_at=(
                SELECT MIN(at) FROM team_audit WHERE member=team_members.id AND action='Employee added by owner')""")
        if 'deactivated_at' not in member_columns:
            conn.execute('ALTER TABLE team_members ADD COLUMN deactivated_at INTEGER')
            conn.execute("""UPDATE team_members SET deactivated_at=(
                SELECT MAX(at) FROM team_audit WHERE member=team_members.id AND action='disable')
                WHERE active=0""")
        session_columns = {row['name'] for row in conn.execute('PRAGMA table_info(team_sessions)')}
        if 'created_at' not in session_columns:
            conn.execute('ALTER TABLE team_sessions ADD COLUMN created_at INTEGER')
        if 'badge' not in session_columns:
            conn.execute('ALTER TABLE team_sessions ADD COLUMN badge INTEGER REFERENCES team_badges(id)')
            conn.execute("DELETE FROM team_sessions WHERE identification IN ('NFC badge','QR badge','Legacy badge')")
        if 'replaced_by' not in {row['name'] for row in conn.execute('PRAGMA table_info(team_badges)')}:
            conn.execute('ALTER TABLE team_badges ADD COLUMN replaced_by INTEGER REFERENCES team_badges(id)')
        conn.execute("""INSERT INTO team_tip_policy_history(effective_at,barback_percent)
                     SELECT ?,barback_percent FROM team_tip_policy
                     WHERE NOT EXISTS(SELECT 1 FROM team_tip_policy_history)""", (int(time.time()),))
        for member in conn.execute('SELECT id,card FROM team_members WHERE card IS NOT NULL').fetchall():
            conn.execute("""INSERT OR IGNORE INTO team_badges(member,kind,digest,qr_token,issued,status)
                          VALUES (?,?,?,?,?,'Active')""",
                         (member['id'], 'Legacy', badge_digest(member['card']), member['card'], int(time.time())))
            conn.execute('UPDATE team_members SET card=NULL WHERE id=?', (member['id'],))

    def timestamp(value):
        return datetime.fromtimestamp(value, PACIFIC).strftime('%b %d, %Y · %I:%M %p %Z') if value is not None else '—'

    def money(value):
        if value is None:
            return '—'
        cents = abs(value)
        sign = '-' if value < 0 else ''
        return f'{sign}${cents // 100:,}.{cents % 100:02d}'

    def csv_text(value):
        value = value or ''
        if value.lstrip().startswith(('=', '+', '-', '@', '＝', '＋', '－', '＠')) or value.startswith(('\t', '\r', '\n')):
            return "'" + value
        return value

    def report_filters():
        keys = ('from', 'through', 'employee', 'role', 'status', 'shift', 'approval', 'tip_report', 'shift_state',
                'timecard_review')
        filters = {key: request.args[key] for key in keys if request.args.get(key)}
        try:
            first = date.fromisoformat(filters['from']) if 'from' in filters else date.min
            last = date.fromisoformat(filters['through']) if 'through' in filters else date.max
        except ValueError:
            abort(400)
        if first > last:
            abort(400)
        return filters, first, last

    def report_presets(now, filters):
        today = datetime.fromtimestamp(now, PACIFIC).date()
        monday = today - timedelta(days=today.weekday())
        yesterday = today - timedelta(days=1)
        ranges = (
            ('Today', today, today),
            ('Yesterday', yesterday, yesterday),
            ('This week', monday, monday + timedelta(days=6)),
            ('Last week', monday - timedelta(days=7), monday - timedelta(days=1)),
        )
        selection = {key: value for key, value in filters.items() if key not in ('from', 'through', 'shift')}
        return [
            (label, url_for('team.owner', **selection, **{'from': start.isoformat(), 'through': end.isoformat()}))
            for label, start, end in ranges
        ]

    def filter_records(history, filters, first, last):
        for row in history:
            work_date = datetime.fromtimestamp(row['started'], PACIFIC).date()
            if not first <= work_date <= last:
                continue
            if filters.get('employee', str(row['member'])) != str(row['member']):
                continue
            if filters.get('shift', str(row['id'])) != str(row['id']):
                continue
            if filters.get('role', row['role']) != row['role']:
                continue
            timecard_review = filters.get('timecard_review')
            if timecard_review and (row['ended'] is None or timecard_review != (
                    'reviewed' if row['timecard_reviewed'] is not None else 'pending')):
                continue
            approval = filters.get('approval')
            if approval and (row['tips'] is None or approval != (
                    'approved' if row['tip_status'] in ('Approved', 'Locked') else 'unapproved')):
                continue
            tip_report = filters.get('tip_report')
            if tip_report == 'present' and row['tips'] is None:
                continue
            if tip_report == 'missing' and row['tip_status'] != 'Missing tip report':
                continue
            if filters.get('shift_state', 'completed' if row['ended'] is not None else 'open') != (
                    'completed' if row['ended'] is not None else 'open'):
                continue
            status = ('On break' if row['on_break'] else 'Clocked in') if row['ended'] is None else (
                row['tip_status'] if row['role'] == 'Bartender' else 'Completed')
            if filters.get('status', status) == status:
                yield row

    def closing_summary(history, day, now):
        current = [row for row in history if row['ended'] is None]
        day_rows = [row for row in history if datetime.fromtimestamp(row['started'], PACIFIC).date() == day]
        reports = [row for row in day_rows if row['tips'] is not None]
        completed = [row for row in day_rows if row['ended'] is not None]
        pending_timecards = [row for row in history if row['ended'] is not None and row['timecard_reviewed'] is None]
        return {
            'current': current,
            'timecards_to_review': pending_timecards[:5],
            'pending_timecard_count': len(pending_timecards),
            'long_shifts': [row for row in current if now - row['started'] >= 12 * 3600],
            'missing': [row for row in history if row['tip_status'] == 'Missing tip report'],
            'awaiting_review': [row for row in history if row['tips'] is not None
                                and row['tip_status'] in ('Submitted', 'Owner reviewed')],
            'tip_followup': [row for row in history if row['tip_status'] == 'Needs correction'],
            'correction_queue': db().execute("""SELECT r.shift, m.name FROM team_correction_requests r
                                              JOIN team_members m ON m.id=r.member
                                              WHERE r.resolved_at IS NULL ORDER BY r.requested_at""").fetchall(),
            'recent_corrections': db().execute("""
                SELECT c.shift,c.at,c.kind,c.actor,m.name FROM (
                    SELECT shift,at,id,'Clock correction' AS kind,actor FROM team_time_history
                    UNION ALL
                    SELECT shift,at,id,'Break correction',actor FROM team_break_history
                    UNION ALL
                    SELECT shift,at,id,'Tip correction',actor FROM team_tip_history WHERE status='Submitted'
                ) c JOIN team_shifts s ON s.id=c.shift JOIN team_members m ON m.id=s.member
                ORDER BY c.at DESC,c.id DESC,c.kind LIMIT 5
                """).fetchall(),
            'day_label': day.strftime('%B %d, %Y'),
            'total': sum(row['tips'] for row in reports),
            'barback': sum(row['barback'] for row in reports),
            'report_count': len(reports),
            'completed_count': len(completed),
            'worked_minutes': sum(row['ended'] - row['started'] - row['breaks'] for row in completed) // 60,
        }

    def records(member=None):
        query = """SELECT s.id, s.member, s.role, s.started, s.ended, s.station,
                   COALESCE(s.employee_name,m.name) AS name, v.version AS timecard_version,
                   tr.reviewed_at AS timecard_reviewed,
                   COALESCE(manual.recorded_at, original.previous_start, s.started) AS created_at,
                   MAX(COALESCE(manual.recorded_at, original.previous_start, s.started),
                       COALESCE(original.previous_end, s.ended, 0),
                       COALESCE((SELECT MAX(COALESCE(ended,started)) FROM team_breaks WHERE shift=s.id),0),
                       COALESCE((SELECT MAX(at) FROM team_time_history WHERE shift=s.id),0),
                       COALESCE((SELECT MAX(at) FROM team_break_history WHERE shift=s.id),0),
                       COALESCE((SELECT MAX(at) FROM team_shift_reassignments WHERE shift=s.id),0),
                       COALESCE(h.at,0), COALESCE(e.approved_at,0), COALESCE(late.at,0)) AS updated_at,
                   late.at AS late_tip_at, late.reason AS late_tip_reason,
                   CASE WHEN manual.shift IS NOT NULL THEN 'Owner entry' ELSE s.identification END AS identification,
                   COALESCE(h.total,s.tips) AS tips,
                   CASE WHEN h.id IS NULL THEN s.barback ELSE (h.total*COALESCE(p.barback_percent,20)+50)/100 END AS barback,
                   COALESCE(p.barback_percent,20) AS barback_percent,
                   CASE WHEN s.tips IS NULL AND s.ended IS NOT NULL AND s.role='Bartender'
                        THEN 'Missing tip report' ELSE COALESCE(h.status,'Submitted') END AS tip_status,
                   e.reason AS exception_reason, e.used_at AS exception_used, h.reason AS tip_review_reason,
                   h.id AS tip_revision, h.actor AS tip_latest_actor,
                   (SELECT actor FROM team_tip_history
                    WHERE shift=s.id AND status='Owner reviewed' ORDER BY id DESC LIMIT 1) AS tip_reviewer,
                   (SELECT actor FROM team_tip_history WHERE shift=s.id AND status='Approved' ORDER BY id DESC LIMIT 1) AS tip_approver,
                   d.cash AS cash_tips, d.card AS card_tips, d.digital AS digital_tips,
                   d.adjustment AS tip_adjustment, d.notes AS tip_notes,
                   s.tips AS original_tips,
                   manual.reason AS manual_reason, manual.recorded_at AS manual_recorded_at,
                   (SELECT COALESCE(SUM(ended-started),0) FROM team_breaks WHERE shift=s.id) AS breaks,
                   EXISTS(SELECT 1 FROM team_breaks WHERE shift=s.id AND ended IS NULL) AS on_break
                   FROM team_shifts s JOIN team_members m ON m.id=s.member
                   JOIN team_timecard_versions v ON v.shift=s.id
                   LEFT JOIN team_timecard_reviews tr ON tr.shift=s.id AND tr.version=v.version
                   LEFT JOIN team_tip_exceptions e ON e.shift=s.id
                   LEFT JOIN team_late_tip_entries late ON late.shift=s.id
                   LEFT JOIN team_tip_details d ON d.shift=s.id
                   LEFT JOIN team_shift_tip_policy p ON p.shift=s.id
                   LEFT JOIN team_manual_shifts manual ON manual.shift=s.id
                   LEFT JOIN team_time_history original ON original.id=(
                       SELECT MIN(id) FROM team_time_history WHERE shift=s.id)
                   LEFT JOIN team_tip_history h ON h.id=(
                       SELECT MAX(id) FROM team_tip_history WHERE shift=s.id)"""
        return db().execute(query + (' WHERE s.member=?' if member else '') + ' ORDER BY s.started DESC',
                            (member,) if member else ()).fetchall()

    def allocation_totals(member=None):
        if member is not None and not db().execute('SELECT 1 FROM team_tip_visibility WHERE visible=1').fetchone():
            return {}
        rows = db().execute("""
                SELECT a.recipient, SUM(a.cents) AS total FROM team_barback_allocations a
                JOIN team_shifts s ON s.id=a.recipient
                JOIN team_tip_history h ON h.id=a.revision
                WHERE (? IS NULL OR s.member=?) AND s.role='Barback' AND h.status='Locked'
                AND h.id=(SELECT MAX(id) FROM team_tip_history WHERE shift=a.source)
                AND a.id=(SELECT MAX(id) FROM team_barback_allocations
                          WHERE source=a.source AND revision=a.revision AND recipient=a.recipient)
                GROUP BY a.recipient""", (member, member))
        return {row['recipient']: row['total'] for row in rows}

    def employee_csv(member, history, selected):
        allocations = allocation_totals(member['id'])
        show_tips = any(row['role'] == 'Bartender' for row in history)
        show_allocations = any(row['id'] in allocations for row in history)
        output = io.StringIO()
        writer = csv.writer(output)
        columns = ['Employee ID', 'Employee', 'Role', 'Clock in', 'Clock out', 'Break minutes', 'Hours']
        if show_tips:
            columns += ['Reported tips', 'Bartender share', 'Barback pool', 'Tip status']
        if show_allocations:
            columns.append('Recorded barback allocation')
        writer.writerow(columns)
        for row in history:
            ended = row['ended']
            fields = [f"TB-{row['member']:04d}", csv_text(row['name']), row['role'],
                      timestamp(row['started']), timestamp(ended) if ended is not None else '',
                      row['breaks'] // 60, round((ended - row['started'] - row['breaks']) / 3600, 2) if ended is not None else '']
            if show_tips:
                tips = row['tips']
                fields += [money(tips), money(tips - row['barback']) if tips is not None else '',
                           money(row['barback']), row['tip_status'] if row['role'] == 'Bartender' and ended is not None else '']
            if show_allocations:
                fields.append(money(allocations.get(row['id'])))
            writer.writerow(fields)
        suffix = f'shift-{selected}' if selected else 'shifts'
        return output.getvalue(), 200, {'Content-Type': 'text/csv; charset=utf-8',
                                        'Content-Disposition': f'attachment; filename=trunks-{suffix}.csv'}

    def current_tip_percent(conn):
        row = conn.execute('SELECT barback_percent FROM team_tip_policy WHERE id=1').fetchone()
        return row[0] if row else 20

    def tip_percent_at(conn, started):
        row = conn.execute("""SELECT barback_percent FROM team_tip_policy_history WHERE effective_at<=?
                           ORDER BY effective_at DESC,id DESC LIMIT 1""", (started,)).fetchone()
        return row[0] if row else 20

    def shift_tip_percent(conn, shift):
        row = conn.execute('SELECT barback_percent FROM team_shift_tip_policy WHERE shift=?', (shift,)).fetchone()
        return row[0] if row else 20

    def barback_cents(total, percent):
        return (total * percent + 50) // 100

    def page(**kwargs):
        member = kwargs.get('member')
        if member and not kwargs.get('kiosk'):
            kwargs['barback_allocations'] = allocation_totals(member['id'])
        history = kwargs.get('history') or []
        ids = {row['id'] for row in history}
        completed = [row for row in history if row['ended'] is not None]
        if completed:
            kwargs['report_totals'] = {
                'completed': len(completed),
                'worked_minutes': sum(row['ended'] - row['started'] - row['breaks'] for row in completed) // 60,
                'break_minutes': sum(row['breaks'] for row in completed) // 60,
            }
        if kwargs.get('owner') and len(history) > 1:
            tip_reports = [row for row in completed if row['tips'] is not None]
            missing_tips = sum(row['tip_status'] == 'Missing tip report' for row in completed)
            if tip_reports or missing_tips:
                kwargs['report_tip_totals'] = {
                    'count': len(tip_reports),
                    'missing': missing_tips,
                    'reported': sum(row['tips'] for row in tip_reports),
                    'pool': sum(row['barback'] for row in tip_reports),
                }
        related = [('break_records', 'team_breaks'), ('break_history', 'team_break_history'),
                           ('correction_requests', 'team_correction_requests'),
                           ('time_acknowledgments', 'team_time_acknowledgments')]
        if kwargs.get('owner'):
            related.append(('tip_review_notes', 'team_tip_review_notes'))
            related.append(('shift_reassignments', 'team_shift_reassignments'))
        for key, table in related:
            grouped = {}
            if ids:
                for row in db().execute(f'SELECT * FROM {table} ORDER BY rowid'):
                    if row['shift'] in ids:
                        grouped.setdefault(row['shift'], []).append(row)
            kwargs[key] = grouped
        return render_template('team_clock.html', timestamp=timestamp, money=money,
                               local_input=local_input, **kwargs)

    def local_input(value):
        return datetime.fromtimestamp(value, PACIFIC).strftime('%Y-%m-%dT%H:%M:%S') if value is not None else ''

    def correction_time(field, original):
        value = request.form.get(field, '')
        occurrence = request.form.get(f'{field}_occurrence', '')
        if not occurrence and value == local_input(original):
            return original
        try:
            local = datetime.fromisoformat(value)
            if local.tzinfo is not None:
                return None
            candidates = sorted({
                int(candidate.timestamp()) for candidate in
                (local.replace(tzinfo=PACIFIC, fold=0), local.replace(tzinfo=PACIFIC, fold=1))
                if datetime.fromtimestamp(candidate.timestamp(), PACIFIC).replace(tzinfo=None) == local
            })
            if len(candidates) == 1 and not occurrence:
                return candidates[0]
            if len(candidates) == 2 and occurrence in ('first', 'second'):
                return candidates[occurrence == 'second']
        except (ValueError, OverflowError, OSError):
            pass
        return None

    def correct_break(conn, manager=None):
        reason = request.form.get('reason', '').strip()
        if not 1 <= len(reason) <= 500:
            return 'Enter a break correction reason of up to 500 characters.'
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            if manager and (not signed_in_manager(conn) or not manager_policy(conn)[1]):
                abort(403)
            shift = conn.execute('SELECT * FROM team_shifts WHERE id=?',
                                 (request.form.get('shift', ''),)).fetchone()
            if not shift:
                abort(404)
            break_id = request.form.get('break_id', '')
            previous_start = previous_end = None
            if break_id:
                existing = conn.execute('SELECT * FROM team_breaks WHERE id=? AND shift=?',
                                        (break_id, shift['id'])).fetchone()
                if not existing:
                    abort(404)
                previous_start, previous_end = existing['started'], existing['ended']
                if request.form.get('version') != f'{previous_start}:{previous_end or ""}':
                    return 'This break changed. Review its current times.'
            start = correction_time('started', previous_start)
            end = correction_time('ended', previous_end)
            now = int(time.time())
            if start is None or end is None or not shift['started'] <= start < end <= (shift['ended'] or now):
                return 'Enter valid Pacific break times within the shift.'
            if (start, end) == (previous_start, previous_end):
                return 'Change at least one break time.'
            if conn.execute("""SELECT 1 FROM team_breaks WHERE shift=? AND id<>? AND started<?
                            AND (ended IS NULL OR ended>?)""",
                            (shift['id'], break_id or 0, end, start)).fetchone():
                return 'These times overlap another break on this shift.'
            if break_id:
                conn.execute('UPDATE team_breaks SET started=?, ended=? WHERE id=?', (start, end, break_id))
            else:
                break_id = conn.execute('INSERT INTO team_breaks(shift,started,ended) VALUES (?,?,?)',
                                        (shift['id'], start, end)).lastrowid
            actor = 'Owner' if manager is None else f'Manager TB-{manager["id"]:04d}'
            conn.execute("""INSERT INTO team_break_history
                          (shift,break_id,at,previous_start,previous_end,corrected_start,corrected_end,reason,actor)
                          VALUES (?,?,?,?,?,?,?,?,?)""",
                         (shift['id'], break_id, now, previous_start, previous_end, start, end, reason, actor))
            audit(conn, shift['member'], f'{actor} corrected break: shift {shift["id"]}')
        return None

    def record_missed_shift(conn):
        reason = request.form.get('reason', '').strip()
        started = correction_time('started', None)
        ended = correction_time('ended', None)
        now = int(time.time())
        if not reason or len(reason) > 500 or started is None or ended is None or not 0 < started < ended <= now:
            return 'Enter a reason and valid Pacific clock times for a completed shift.'
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            employee = conn.execute('SELECT id,name,role FROM team_members WHERE id=?',
                                    (request.form.get('member', ''),)).fetchone()
            if not employee:
                return 'Select an employee.'
            if conn.execute("""SELECT 1 FROM team_shifts WHERE member=?
                            AND started<? AND (ended IS NULL OR ended>?)""",
                            (employee['id'], ended, started)).fetchone():
                return 'These times overlap another shift for this employee.'
            shift = conn.execute('INSERT INTO team_shifts(member,role,started,ended,employee_name) VALUES (?,?,?,?,?)',
                                 (employee['id'], employee['role'], started, ended, employee['name'])).lastrowid
            conn.execute('INSERT INTO team_manual_shifts VALUES (?,?,?)', (shift, now, reason))
            if employee['role'] == 'Bartender':
                conn.execute('INSERT INTO team_shift_tip_policy VALUES (?,?)',
                             (shift, tip_percent_at(conn, started)))
            audit(conn, employee['id'], f'Owner recorded missed shift: shift {shift}')
        return None

    def reassign_timecard(conn):
        reason = request.form.get('reason', '').strip()
        if not 1 <= len(reason) <= 500:
            return 'Enter a reason for reassigning this timecard.'
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            shift = conn.execute('SELECT * FROM team_shifts WHERE id=?', (request.form.get('shift', ''),)).fetchone()
            if not shift:
                abort(404)
            if str(shift['member']) != request.form.get('previous_member'):
                return 'The employee assignment changed. Review the current timecard.'
            target = conn.execute('SELECT id,name,role FROM team_members WHERE id=? AND active=1',
                                  (request.form.get('recipient', ''),)).fetchone()
            if not target or target['role'] != shift['role'] or target['id'] == shift['member']:
                return 'Select a different active employee with the role recorded on this shift.'
            if shift['ended'] is None or shift['tips'] is not None or conn.execute('''
                SELECT 1 FROM team_correction_requests WHERE shift=?
                UNION ALL SELECT 1 FROM team_time_acknowledgments WHERE shift=?
                UNION ALL SELECT 1 FROM team_tip_exceptions WHERE shift=?
                UNION ALL SELECT 1 FROM team_barback_allocations WHERE recipient=? OR source=?
                ''', (shift['id'],) * 5).fetchone():
                return 'Close the shift first. Timecards with tip activity or employee submissions require a separate review.'
            if conn.execute("""SELECT 1 FROM team_shifts WHERE member=? AND started<?
                            AND (ended IS NULL OR ended>?)""",
                            (target['id'], shift['ended'], shift['started'])).fetchone():
                return 'This shift overlaps an existing shift for the selected employee.'
            conn.execute('INSERT INTO team_shift_reassignments(shift,previous_member,new_member,at,reason) VALUES (?,?,?,?,?)',
                         (shift['id'], shift['member'], target['id'], int(time.time()), reason))
            conn.execute('UPDATE team_shifts SET member=?, employee_name=? WHERE id=?',
                         (target['id'], target['name'], shift['id']))
            audit(conn, shift['member'], f'Owner reassigned shift {shift["id"]} to TB-{target["id"]:04d}')
            audit(conn, target['id'], f'Owner reassigned shift {shift["id"]} from TB-{shift["member"]:04d}')
        return None

    def correct_timecard(conn, manager=None):
        shift_id = request.form.get('shift', '')
        reason = request.form.get('reason', '').strip()
        if not 1 <= len(reason) <= 500:
            return 'Enter a correction reason of up to 500 characters.'
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            if manager and (not signed_in_manager(conn) or not manager_policy(conn)[1]):
                abort(403)
            shift = conn.execute('SELECT * FROM team_shifts WHERE id=?', (shift_id,)).fetchone()
            if not shift:
                abort(404)
            version = conn.execute('SELECT COALESCE(MAX(id),0) FROM team_time_history WHERE shift=?',
                                   (shift_id,)).fetchone()[0]
            expected = f"{version}:{shift['started']}:{shift['ended'] or ''}"
            if request.form.get('version') != expected:
                return 'This timecard changed. Review the current times before trying again.'
            started = correction_time('started', shift['started'])
            ended = correction_time('ended', shift['ended'])
            now = int(time.time())
            if started is None or ended is None or not 0 < started < ended <= now:
                return 'Enter valid Pacific clock times in order. Repeated or skipped daylight-saving times need an unambiguous entry.'
            if started == shift['started'] and ended == shift['ended']:
                return 'Change at least one clock time.'
            if conn.execute("""SELECT 1 FROM team_breaks WHERE shift=?
                            AND (started<? OR ended>? OR ended IS NULL)""", (shift_id, started, ended)).fetchone():
                return 'The corrected times must contain every completed break. Resolve open breaks first.'
            if conn.execute("""SELECT 1 FROM team_shifts WHERE member=? AND id<>?
                            AND started<? AND (ended IS NULL OR ended>?)""",
                            (shift['member'], shift_id, ended, started)).fetchone():
                return 'These times overlap another shift for this employee.'
            if conn.execute("""SELECT 1 FROM team_barback_allocations a
                JOIN team_tip_history h ON h.id=a.revision AND h.status='Locked'
                JOIN team_shifts other ON other.id=CASE WHEN a.source=? THEN a.recipient ELSE a.source END
                WHERE (a.source=? OR a.recipient=?) AND a.cents>0
                AND h.id=(SELECT MAX(id) FROM team_tip_history WHERE shift=a.source)
                AND a.id=(SELECT MAX(id) FROM team_barback_allocations
                          WHERE source=a.source AND revision=a.revision AND recipient=a.recipient)
                AND (other.ended<=? OR other.started>=?)""",
                            (shift_id, shift_id, shift_id, started, ended)).fetchone():
                return 'These times remove the overlap for a recorded barback allocation. Set that allocation to $0 on the bartender’s report before correcting the times.'
            actor = 'Owner' if manager is None else f'Manager TB-{manager["id"]:04d}'
            conn.execute("""INSERT INTO team_time_history
                         (shift,at,previous_start,previous_end,corrected_start,corrected_end,reason,actor)
                         VALUES (?,?,?,?,?,?,?,?)""",
                         (shift_id, now, shift['started'], shift['ended'], started, ended, reason, actor))
            conn.execute('UPDATE team_shifts SET started=?, ended=? WHERE id=?', (started, ended, shift_id))
            audit(conn, shift['member'], f'{actor} corrected clock times: shift {shift_id}')
        return None

    def time_changes(member=None):
        query = 'SELECT h.* FROM team_time_history h JOIN team_shifts s ON s.id=h.shift'
        changes = {}
        for row in db().execute(query + (' WHERE s.member=?' if member else '') + ' ORDER BY h.id',
                                (member,) if member else ()):
            changes.setdefault(row['shift'], []).append(row)
        return changes

    def review_timecard(conn):
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("""SELECT s.id,s.member,s.ended,v.version FROM team_shifts s
                JOIN team_timecard_versions v ON v.shift=s.id WHERE s.id=?""",
                               (request.form.get('shift', ''),)).fetchone()
            if not row:
                abort(404)
            if row['ended'] is None or row['version'] != request.form.get('version'):
                return 'Open the latest completed timecard before marking it reviewed.'
            inserted = conn.execute('INSERT OR IGNORE INTO team_timecard_reviews VALUES (?,?,?)',
                                    (row['id'], row['version'], int(time.time()))).rowcount
            if inserted:
                audit(conn, row['member'], f'Owner reviewed timecard: shift {row["id"]}')
        return None

    def audit(conn, member, action):
        conn.execute('INSERT INTO team_audit VALUES (?,?,?)', (int(time.time()), member, action))

    def audit_policy(conn, action):
        conn.execute('INSERT INTO team_policy_audit(at,action) VALUES (?,?)', (int(time.time()), action))

    @team.get('/owner/team/emergency-sheet')
    def emergency_sheet():
        require_owner()
        if not session.get('staff'):
            abort(403)
        return render_template('team_emergency_sheet.html')

    @team.get('/owner/team/audit')
    def audit_history():
        require_owner()
        if not session.get('staff'):
            abort(403)
        before = request.args.get('before', type=int)
        employee = request.args.get('employee', type=int)
        policy = request.args.get('scope') == 'settings'
        if policy:
            entries = db().execute("""SELECT id AS event_id,at,action FROM team_policy_audit
                                      WHERE (? IS NULL OR id<?) ORDER BY id DESC LIMIT 51""",
                                   (before, before)).fetchall()
        else:
            entries = db().execute("""SELECT a.rowid AS event_id, a.at, a.action, a.member, m.name
                               FROM team_audit a JOIN team_members m ON m.id=a.member
                               WHERE (? IS NULL OR a.rowid<?) AND (? IS NULL OR a.member=?)
                               ORDER BY a.rowid DESC LIMIT 51""",
                              (before, before, employee, employee)).fetchall()
        labels = {'in': 'Clocked in', 'out': 'Clocked out', 'break': 'Started break',
                  'resume': 'Ended break', 'card': 'Owner issued badge', 'lost': 'Owner marked badge lost',
                  'revoke': 'Owner disabled badge', 'enable-badge': 'Owner re-enabled badge',
                  'disable': 'Owner deactivated employee'}
        return render_template('team_audit.html', entries=entries[:50], more=len(entries) > 50,
                               employee=employee, labels=labels, timestamp=timestamp, policy=policy)

    def issue_setup_code(conn, member):
        code = secrets.token_urlsafe(32)
        conn.execute("""INSERT INTO team_invitations VALUES (?,?,?)
                     ON CONFLICT(member) DO UPDATE SET digest=excluded.digest, expires=excluded.expires""",
                     (member, hashlib.sha256(code.encode()).hexdigest(), int(time.time()) + 86400))
        return code

    def tip_changes(member=None):
        changes = {}
        query = 'SELECT h.* FROM team_tip_history h JOIN team_shifts s ON s.id=h.shift'
        for row in db().execute(query + (' WHERE s.member=?' if member is not None else '') + ' ORDER BY h.id',
                                (member,) if member is not None else ()):
            changes.setdefault(row['shift'], []).append(row)
        return changes

    def parse_tips(value):
        if not re.fullmatch(r'[0-9]{1,7}(?:\.[0-9]{1,2})?', value):
            return None
        dollars, _, cents = value.partition('.')
        return int(dollars) * 100 + int(cents.ljust(2, '0'))

    def handle_missing_tip(conn, action):
        reason = request.form.get('reason', '').strip()
        if not 1 <= len(reason) <= 500:
            return 'Enter a reason of up to 500 characters.'
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            shift = conn.execute('SELECT * FROM team_shifts WHERE id=? AND role=?',
                                 (request.form.get('shift', ''), 'Bartender')).fetchone()
            if not shift:
                abort(404)
            now = int(time.time())
            if action == 'allow-tip-exception':
                if shift['ended'] is not None:
                    return 'Only open bartender shifts can receive an exception.'
                changed = conn.execute('INSERT OR IGNORE INTO team_tip_exceptions VALUES (?,?,?,NULL)',
                                       (shift['id'], reason, now)).rowcount
            else:
                total = parse_tips(request.form.get('total', '').strip())
                if shift['ended'] is None or total is None:
                    return 'Enter a valid tip total for a completed shift.'
                changed = conn.execute('UPDATE team_shifts SET tips=?, barback=? WHERE id=? AND tips IS NULL',
                                       (total, barback_cents(total, shift_tip_percent(conn, shift['id'])), shift['id'])).rowcount
            if not changed:
                return 'This shift already has a record for that action.'
            if action == 'record-missing-tip':
                conn.execute('INSERT INTO team_late_tip_entries VALUES (?,?,?)', (shift['id'], now, reason))
            audit(conn, shift['member'], f'Owner {action}: shift {shift["id"]} · {reason}')
        return None

    def add_tip_review_note(conn):
        note = request.form.get('note', '').strip()
        if not 1 <= len(note) <= 500:
            return 'Enter a review note of up to 500 characters.'
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            shift = conn.execute('SELECT id,member FROM team_shifts WHERE id=? AND tips IS NOT NULL',
                                 (request.form.get('shift', ''),)).fetchone()
            if not shift:
                abort(404)
            conn.execute('INSERT INTO team_tip_review_notes(shift,at,note) VALUES (?,?,?)',
                         (shift['id'], int(time.time()), note))
            audit(conn, shift['member'], f'Owner added a tip review note: shift {shift["id"]}')
        return None

    def review_tip(conn, employee=None, session_digest=None, manager=None):
        shift_id = request.form.get('shift', '')
        version = request.form.get('version', '')
        action = request.form['action']
        reason = request.form.get('reason', '').strip()
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            if manager and (not signed_in_manager(conn) or (action == 'approve' and not manager_policy(conn)[0])):
                abort(403)
            shift = conn.execute('SELECT * FROM team_shifts WHERE id=? AND tips IS NOT NULL', (shift_id,)).fetchone()
            if not shift:
                abort(404)
            if employee is not None:
                if shift['member'] != employee:
                    abort(404)
                if not conn.execute("""SELECT 1 FROM team_sessions t JOIN team_members m ON m.id=t.member
                                    WHERE t.digest=? AND t.member=? AND t.expires>? AND t.kiosk=0
                                    AND t.completed_key IS NULL AND m.active=1""",
                                    (session_digest, employee, int(time.time()))).fetchone():
                    abort(403)
            last = conn.execute('SELECT * FROM team_tip_history WHERE shift=? ORDER BY id DESC LIMIT 1',
                                (shift_id,)).fetchone()
            if str(last['id'] if last else 0) != version:
                return 'This report changed. Review the latest values before trying again.'
            status = last['status'] if last else 'Submitted'
            previous = last['total'] if last else shift['tips']
            transitions = {
                'review': ('Submitted', 'Owner reviewed'),
                'approve': ('Owner reviewed', 'Approved'),
                'lock': ('Approved', 'Locked'),
            }
            if action in ('correct-tip', 'resubmit-tip'):
                if action == 'resubmit-tip' and status != 'Needs correction':
                    return 'Only a report returned for correction can be resubmitted.'
                total = parse_tips(request.form.get('total', '').strip())
                if total is None or not 1 <= len(reason) <= 500:
                    return 'Enter a corrected total and a reason of up to 500 characters.'
                next_status = 'Submitted'
            elif action == 'request-tip-correction':
                if status not in ('Submitted', 'Owner reviewed'):
                    return 'Only reports awaiting review or approval can be returned for correction.'
                if not 1 <= len(reason) <= 500:
                    return 'Explain what needs correction in up to 500 characters.'
                total = previous
                next_status = 'Needs correction'
            else:
                required, next_status = transitions[action]
                if status != required:
                    return 'This report cannot move to that status.'
                total = previous
                reason = ''
            if manager:
                actor = f'Manager TB-{manager["id"]:04d}'
            elif employee is not None:
                actor = f'Employee TB-{employee:04d}'
            else:
                actor = 'Owner'
            conn.execute("""INSERT INTO team_tip_history(shift,at,status,previous_total,total,reason,actor)
                          VALUES (?,?,?,?,?,?,?)""",
                         (shift_id, int(time.time()), next_status, previous, total, reason, actor))
            audit(conn, shift['member'], f'{actor} {action}: shift {shift_id}')
        return None

    def manager_policy(conn):
        return conn.execute('SELECT approve,correct_time FROM team_manager_policy WHERE id=1').fetchone() or (0, 0)

    def signed_in_manager(conn):
        token = session.get('team_session', '')
        if not token:
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        return conn.execute("""SELECT m.id,m.name FROM team_members m JOIN team_sessions t ON t.member=m.id
            WHERE t.digest=? AND t.expires>? AND t.kiosk=0 AND t.completed_key IS NULL
            AND m.active=1 AND m.role='Manager'""", (digest, int(time.time()))).fetchone()

    @team.route('/team-manager', methods=['GET', 'POST'])
    def manager_console():
        conn = db()
        manager = signed_in_manager(conn)
        if not manager:
            abort(403)
        can_approve, can_correct = manager_policy(conn)
        error = None
        if request.method == 'POST':
            action = request.form.get('action')
            if action in ('review', 'request-tip-correction') or (action == 'approve' and can_approve):
                error = review_tip(conn, manager=manager)
            elif action == 'correct-time' and can_correct:
                error = correct_timecard(conn, manager=manager)
            elif action == 'correct-break' and can_correct:
                error = correct_break(conn, manager=manager)
            else:
                abort(403)
            if not error:
                return redirect(url_for('team.manager_console', shift=request.form.get('shift')), 303)
        filters, first, last = report_filters()
        all_shifts = records()
        history = list(filter_records(all_shifts, filters, first, last))
        if 'shift' in filters and not history:
            abort(404)
        return page(manager=manager, history=history, time_changes=time_changes(), error=error,
                    filters=filters, can_approve=can_approve, can_correct=can_correct,
                    current_shifts=[row for row in all_shifts if row['ended'] is None],
                    off_shift=conn.execute("""SELECT m.id,m.name,m.role FROM team_members m
                        WHERE m.active=1 AND NOT EXISTS(
                            SELECT 1 FROM team_shifts WHERE member=m.id AND ended IS NULL)
                        ORDER BY m.name,m.id""").fetchall())

    def allocate_barback_tip(conn):
        source = request.form.get('shift', '')
        recipient = request.form.get('recipient', '')
        cents = parse_tips(request.form.get('total', '').strip())
        if cents is None:
            return 'Enter a valid recorded allocation in dollars.'
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            eligible = conn.execute("""
                SELECT h.id AS revision, h.total, b.member FROM team_shifts s
                JOIN team_tip_history h ON h.shift=s.id
                JOIN team_shifts b ON b.id=? AND b.role='Barback'
                WHERE s.id=? AND s.role='Bartender' AND b.started<s.ended AND b.ended>s.started
                AND h.status='Locked' AND h.id=(SELECT MAX(id) FROM team_tip_history WHERE shift=s.id)
                """, (recipient, source)).fetchone()
            if not eligible or str(eligible['revision']) != request.form.get('version'):
                return 'Choose an overlapping completed barback shift and a current locked tip report.'
            latest = conn.execute("""SELECT COALESCE(MAX(id),0) FROM team_barback_allocations
                WHERE source=? AND revision=?""", (source, eligible['revision'])).fetchone()[0]
            if str(latest) != request.form.get('allocation_version'):
                return 'The barback allocations changed. Review the latest amounts before saving again.'
            assigned = conn.execute("""SELECT COALESCE(SUM(a.cents),0) FROM team_barback_allocations a
                WHERE a.source=? AND a.revision=? AND a.recipient<>?
                AND a.id=(SELECT MAX(id) FROM team_barback_allocations
                          WHERE source=a.source AND revision=a.revision AND recipient=a.recipient)""",
                                    (source, eligible['revision'], recipient)).fetchone()[0]
            if assigned + cents > barback_cents(eligible['total'], shift_tip_percent(conn, source)):
                return 'The recorded allocations exceed this report’s barback pool.'
            conn.execute('INSERT INTO team_barback_allocations(source,revision,recipient,cents,recorded_at) VALUES (?,?,?,?,?)',
                         (source, eligible['revision'], recipient, cents, int(time.time())))
            audit(conn, eligible['member'], f'Owner recorded barback allocation {money(cents)}: shift {recipient}')
        return None

    def split_barback_pool(conn):
        source = request.form.get('shift', '')
        method = request.form.get('method')
        if method not in ('equal', 'hours'):
            return 'Choose an allocation method.'
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            report = conn.execute("""SELECT s.started,s.ended,h.id,h.total FROM team_shifts s
                JOIN team_tip_history h ON h.shift=s.id WHERE s.id=? AND s.role='Bartender'
                AND h.status='Locked' AND h.id=(SELECT MAX(id) FROM team_tip_history WHERE shift=s.id)""",
                                  (source,)).fetchone()
            if not report or str(report['id']) != request.form.get('version'):
                return 'Open the current locked tip report before splitting its pool.'
            if conn.execute('SELECT 1 FROM team_barback_allocations WHERE source=? AND revision=?',
                            (source, report['id'])).fetchone():
                return 'Allocations already exist for this report. Review or update them individually.'
            recipients = conn.execute("""SELECT id,member,started,ended FROM team_shifts
                WHERE role='Barback' AND started<? AND ended>? ORDER BY id""",
                                      (report['ended'], report['started'])).fetchall()
            weights = []
            for row in recipients:
                start = max(row['started'], report['started'])
                end = min(row['ended'], report['ended'])
                breaks = conn.execute("""SELECT COALESCE(SUM(MIN(ended,?) - MAX(started,?)),0)
                    FROM team_breaks WHERE shift=? AND started<? AND ended>?""",
                                      (end, start, row['id'], end, start)).fetchone()[0]
                worked = end - start - breaks
                if worked > 0:
                    weights.append((row, worked if method == 'hours' else 1))
            denominator = sum(weight for _, weight in weights)
            if not denominator:
                return 'No completed barback shifts have recorded work during this bartender shift.'
            pool = barback_cents(report['total'], shift_tip_percent(conn, source))
            portions = [divmod(pool * weight, denominator) for _, weight in weights]
            remainder = pool - sum(amount for amount, _ in portions)
            extra = set(sorted(range(len(portions)), key=lambda i: (-portions[i][1], weights[i][0]['id']))[:remainder])
            now = int(time.time())
            for i, (row, _) in enumerate(weights):
                cents = portions[i][0] + (i in extra)
                conn.execute('INSERT INTO team_barback_allocations(source,revision,recipient,cents,recorded_at) VALUES (?,?,?,?,?)',
                             (source, report['id'], row['id'], cents, now))
                audit(conn, row['member'], f'Owner recorded {method} barback allocation {money(cents)}: shift {row["id"]}')
        return None

    @team.after_request
    def privacy(response):
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['X-Robots-Tag'] = 'noindex'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response

    @team.route('/team-setup', methods=['GET', 'POST'])
    def setup():
        error = None
        if request.method == 'POST':
            code = request.form.get('code', '')
            pin = request.form.get('pin', '')
            if not re.fullmatch(r'[0-9]{6,12}', pin) or pin != request.form.get('confirm'):
                error = 'Enter and confirm a personal PIN of 6–12 digits.'
            elif re.fullmatch(r'[A-Za-z0-9_-]{43}', code):
                conn = db()
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    invite = conn.execute("""SELECT i.member FROM team_invitations i
                        JOIN team_members m ON m.id=i.member
                        WHERE digest=? AND expires>? AND m.active=1""",
                        (hashlib.sha256(code.encode()).hexdigest(), int(time.time()))).fetchone()
                    if invite:
                        conn.execute('UPDATE team_members SET pin=? WHERE id=?',
                                     (generate_password_hash(pin), invite['member']))
                        conn.execute('DELETE FROM team_invitations WHERE member=?', (invite['member'],))
                        issue_first_qr_badge(conn, invite['member'])
                        audit(conn, invite['member'], 'Employee completed account setup')
                        return page(setup_complete=f"TB-{invite['member']:04d}")
            error = error or 'This setup code is invalid, expired, or already used.'
        return page(setup=True, error=error)

    def issue_first_qr_badge(conn, member):
        if conn.execute("SELECT 1 FROM team_badges WHERE member=? AND kind='QR'", (member,)).fetchone():
            return
        credential = secrets.token_urlsafe(24)
        now = int(time.time())
        badge = conn.execute("""INSERT INTO team_badges(member,kind,digest,qr_token,issued,status)
            VALUES (?,'QR',?,?,?,'Active')""", (member, badge_digest(credential), credential, now)).lastrowid
        conn.execute("""INSERT INTO team_badge_events(badge,at,status,note)
            VALUES (?,?,'Issued','Employee setup')""", (badge, now))

    def consume_pin_attempt(conn, key, now):
        with conn:
            attempts = conn.execute("""INSERT INTO team_attempts VALUES (?, ?, 1)
                ON CONFLICT(client) DO UPDATE SET attempts=CASE WHEN window=excluded.window
                THEN attempts+1 ELSE 1 END, window=excluded.window RETURNING attempts""",
                (key, now // 900)).fetchone()[0]
        return attempts <= 15

    @team.route('/team-clock', methods=['GET', 'POST'])
    def clock():
        conn = db()
        now = int(time.time())
        token = session.get('team_session', '')
        digest = hashlib.sha256(token.encode()).hexdigest()
        login = conn.execute('SELECT * FROM team_sessions WHERE digest=? AND expires>?',
                             (digest, now)).fetchone() if token else None
        member = conn.execute('SELECT * FROM team_members WHERE id=? AND active=1',
                              (login['member'],)).fetchone() if login else None
        error = None
        action = request.form.get('action')
        status_code = 200
        kiosk = bool(login['kiosk']) if login and action != 'login' else request.values.get('kiosk') == '1'
        station = login['station'] if login and action != 'login' else request.values.get('station', '').strip()
        if not kiosk or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,39}', station):
            station = ''
        kiosk_args = {'kiosk': '1'} if kiosk else {}
        if station:
            kiosk_args['station'] = station
        destination = url_for('team.clock', **kiosk_args)
        if login and login['completed_key'] is not None:
            if not action or request.form.get('submission') != login['completed_key']:
                member = None
        if action == 'signout':
            with conn:
                conn.execute('DELETE FROM team_sessions WHERE digest=?', (digest,))
            session.pop('team_session', None)
            session['csrf'] = secrets.token_urlsafe(24)
            return redirect(destination, 303)
        if action == 'login' and not member:
            credential = request.form.get('credential', '').strip()
            pin = request.form.get('pin', '')
            client = request.remote_addr or 'unknown'
            if not consume_pin_attempt(conn, client, now):
                return page(error='Too many attempts. Try again shortly.', kiosk=kiosk, station=station), 429
            manual = re.fullmatch(r'TB-([0-9]{1,12})', credential.upper())
            badge = None if manual else conn.execute(
                "SELECT * FROM team_badges WHERE digest=? AND status='Active'",
                (badge_digest(credential),)).fetchone()
            candidate = conn.execute('SELECT * FROM team_members WHERE id=? AND active=1',
                                     (int(manual[1]) if manual else badge['member'] if badge else None,)).fetchone()
            if candidate and len(pin) <= 72 and check_password_hash(candidate['pin'], pin):
                token = secrets.token_urlsafe(32)
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    current = conn.execute('SELECT active,pin FROM team_members WHERE id=?',
                                           (candidate['id'],)).fetchone()
                    if not current['active'] or current['pin'] != candidate['pin']:
                        abort(403)
                    if badge and not conn.execute(
                            "UPDATE team_badges SET last_used=? WHERE id=? AND status='Active'",
                            (now, badge['id'])).rowcount:
                        abort(403)
                    conn.execute('DELETE FROM team_sessions WHERE expires<=? OR digest=?', (now, digest))
                    conn.execute("""INSERT INTO team_sessions(digest,member,expires,kiosk,identification,station,badge,created_at)
                                 VALUES (?,?,?,?,?,?,?,?)""",
                                 (hashlib.sha256(token.encode()).hexdigest(), candidate['id'], now + 180, kiosk,
                                  {'NFC': 'NFC badge', 'QR': 'QR badge', 'Legacy': 'Legacy badge'}[badge['kind']]
                                  if badge else 'Employee ID', station, badge['id'] if badge else None, now))
                    conn.execute("""UPDATE team_attempts SET attempts=MAX(attempts-1,0)
                                 WHERE client=? AND window=?""", (client, now // 900))
                session['team_session'] = token
                session['csrf'] = secrets.token_urlsafe(24)
                return redirect(destination, 303)
            error = 'Check your employee ID or card and PIN.'
        elif action == 'change-pin':
            if not member or kiosk:
                abort(403)
            current_pin = request.form.get('current_pin', '')
            new_pin = request.form.get('new_pin', '')
            if not re.fullmatch(r'[0-9]{6,12}', new_pin) or new_pin != request.form.get('confirm_pin'):
                error = 'Enter and confirm a new PIN of 6–12 digits.'
            elif not consume_pin_attempt(conn, f'pin-change:{member["id"]}', now):
                error = 'Too many PIN change attempts. Try again shortly.'
                status_code = 429
            elif not re.fullmatch(r'[0-9]{6,12}', current_pin) or not check_password_hash(member['pin'], current_pin):
                error = 'Your current PIN did not match.'
            else:
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    authorized = conn.execute("""SELECT 1 FROM team_sessions WHERE digest=? AND member=?
                                              AND expires>? AND completed_key IS NULL AND kiosk=0""",
                                              (digest, member['id'], now)).fetchone()
                    if not authorized or not conn.execute("""UPDATE team_members SET pin=?
                        WHERE id=? AND pin=? AND active=1""",
                        (generate_password_hash(new_pin), member['id'], member['pin'])).rowcount:
                        abort(403)
                    conn.execute('DELETE FROM team_sessions WHERE member=? AND digest<>?', (member['id'], digest))
                    conn.execute('DELETE FROM team_invitations WHERE member=?', (member['id'],))
                    audit(conn, member['id'], 'Employee changed personal PIN')
                session['team_saved'] = timestamp(now)
                return redirect(destination, 303)
        elif action == 'resubmit-tip':
            if not member or kiosk:
                abort(403)
            error = review_tip(conn, employee=member['id'], session_digest=digest)
            if not error:
                session['team_saved'] = timestamp(now)
                return redirect(url_for('team.clock', record=request.form['shift'], _anchor='team-reports'), 303)
        elif action == 'acknowledge-time':
            if not member or kiosk:
                abort(403)
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                shift = conn.execute("""SELECT s.id,
                    (SELECT COALESCE(MAX(id),0) FROM team_time_history WHERE shift=s.id) AS clock_revision,
                    (SELECT COALESCE(MAX(id),0) FROM team_break_history WHERE shift=s.id) AS break_revision
                    FROM team_shifts s JOIN team_members m ON m.id=s.member
                    JOIN team_sessions t ON t.member=m.id
                    WHERE s.id=? AND m.active=1 AND t.digest=? AND t.expires>? AND t.kiosk=0
                    AND t.completed_key IS NULL""",
                    (request.form.get('shift', ''), digest, now)).fetchone()
                if not shift:
                    abort(404)
                clock_revision, break_revision = shift['clock_revision'], shift['break_revision']
                if (clock_revision or break_revision) and request.form.get('version') == f'{clock_revision}:{break_revision}':
                    if conn.execute('INSERT OR IGNORE INTO team_time_acknowledgments VALUES (?,?,?,?)',
                                    (shift['id'], clock_revision, break_revision, now)).rowcount:
                        audit(conn, member['id'], f'Employee acknowledged time corrections: shift {shift["id"]}')
                else:
                    error = 'This timecard changed. Review the current corrections before acknowledging.'
            if not error:
                session['team_saved'] = timestamp(now)
                return redirect(destination, 303)
        elif action == 'request-correction':
            if not member or kiosk:
                abort(403)
            reason = request.form.get('reason', '').strip()
            if not 1 <= len(reason) <= 500:
                error = 'Describe the correction in up to 500 characters.'
            else:
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    if not conn.execute("""SELECT 1 FROM team_sessions t JOIN team_members m ON m.id=t.member
                                        WHERE t.digest=? AND t.expires>? AND m.active=1
                                        AND t.completed_key IS NULL AND t.kiosk=0""", (digest, now)).fetchone():
                        abort(403)
                    shift = conn.execute('SELECT id FROM team_shifts WHERE id=? AND member=?',
                                         (request.form.get('shift', ''), member['id'])).fetchone()
                    if not shift:
                        abort(404)
                    if not conn.execute("""INSERT OR IGNORE INTO team_correction_requests
                                        (shift,member,requested_at,reason) VALUES (?,?,?,?)""",
                                        (shift['id'], member['id'], now, reason)).rowcount:
                        error = 'This shift already has a pending correction request.'
                    else:
                        audit(conn, member['id'], f'Employee requested correction: shift {shift["id"]}')
                if not error:
                    session['team_saved'] = timestamp(now)
                    return redirect(destination, 303)
        elif action:
            if not member:
                abort(403)
            key = request.form.get('submission', '')
            if key and not re.fullmatch(r'[A-Za-z0-9_-]{24,64}', key):
                abort(400)
            fields = ('action', 'shift', 'tips', 'use_exception', 'cash_tips', 'card_tips', 'digital_tips', 'tip_notes')
            values = tuple(request.form.get(field, '') for field in fields)
            adjustment_raw = request.form.get('tip_adjustment', '').strip()
            fingerprint_values = (*values, adjustment_raw) if adjustment_raw else values if any(values[4:]) else values[:4]
            fingerprint = hashlib.sha256(repr(fingerprint_values).encode()).hexdigest()
            wants_json = request.accept_mimetypes.best == 'application/json'
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                active = conn.execute('SELECT active,role,name FROM team_members WHERE id=?', (member['id'],)).fetchone()
                if not active['active']:
                    abort(403)
                current = conn.execute('SELECT * FROM team_sessions WHERE digest=? AND expires>?',
                                       (digest, now)).fetchone()
                if not current or (current['completed_key'] is not None and current['completed_key'] != key):
                    abort(403)
                receipt = conn.execute('SELECT * FROM team_clock_receipts WHERE member=? AND key=?',
                                       (member['id'], key)).fetchone() if key else None
                if receipt:
                    if not secrets.compare_digest(receipt['fingerprint'], fingerprint):
                        abort(409)
                    session['team_saved'] = timestamp(receipt['saved_at'])
                    return {'saved': True, 'destination': destination} if wants_json else redirect(destination, 303)
                if current['completed_key'] is not None:
                    abort(403)
                shift = next((row for row in records(member['id']) if row['ended'] is None), None)
                expected = str(shift['id']) if shift else ''
                if action not in ('in', 'break', 'resume', 'out') or request.form.get('shift', '') != expected:
                    error = 'This shift changed. Review its current status.'
                elif action == 'in' and not shift:
                    shift_id = conn.execute("""INSERT INTO team_shifts(member,role,started,identification,station,employee_name)
                                            VALUES (?,?,?,?,?,?)""",
                                            (member['id'], active['role'], now, current['identification'],
                                             current['station'], active['name'])).lastrowid
                    if active['role'] == 'Bartender':
                        conn.execute('INSERT INTO team_shift_tip_policy VALUES (?,?)',
                                     (shift_id, current_tip_percent(conn)))
                elif action == 'break' and shift and not shift['on_break']:
                    conn.execute('INSERT INTO team_breaks(shift,started) VALUES (?,?)', (shift['id'], now))
                elif action == 'resume' and shift and shift['on_break']:
                    conn.execute('UPDATE team_breaks SET ended=? WHERE shift=? AND ended IS NULL', (now, shift['id']))
                elif action == 'out' and shift and not shift['on_break']:
                    total = request.form.get('tips', '').strip()
                    tips = None
                    use_exception = False
                    breakdown = None
                    if shift['role'] == 'Bartender':
                        tips = parse_tips(total)
                        raw = [request.form.get(field, '').strip() for field in fields[4:7]]
                        amounts = [parse_tips(value) if value else None for value in raw]
                        adjustment = parse_tips(adjustment_raw.removeprefix('-')) if adjustment_raw else None
                        if adjustment is not None and adjustment_raw.startswith('-'):
                            adjustment = -adjustment
                        notes = request.form.get('tip_notes', '').strip()
                        requested_exception = request.form.get('use_exception') == 'yes'
                        use_exception = (not total and requested_exception
                                         and shift['exception_reason'] and shift['exception_used'] is None)
                        if total and requested_exception:
                            error = 'Enter a tip total or select the exception. Leave the total blank when using the exception.'
                        elif tips is None and not use_exception:
                            error = 'Enter reported tips in dollars, including 0 if there were none, or select an approved exception.'
                        elif (adjustment_raw and adjustment is None) or any(
                                value and amount is None for value, amount in zip(raw, amounts)):
                            error = 'Enter valid dollar amounts for the tip breakdown.'
                        elif (any(raw) or adjustment_raw) and (
                                tips is None or sum(amount or 0 for amount in amounts) + (adjustment or 0) != tips):
                            error = 'The cash, card, digital and adjustment amounts must add up to the reported total.'
                        elif len(notes) > 500:
                            error = 'Keep tip notes to 500 characters or fewer.'
                        elif any(raw) or adjustment_raw or notes:
                            breakdown = (*amounts, notes, adjustment)
                    if not error:
                        conn.execute('UPDATE team_shifts SET ended=?, tips=?, barback=? WHERE id=?',
                                     (now, tips, barback_cents(tips, shift['barback_percent']) if tips is not None else None, shift['id']))
                        if breakdown:
                            conn.execute('INSERT INTO team_tip_details(shift,cash,card,digital,notes,adjustment) VALUES (?,?,?,?,?,?)',
                                         (shift['id'], *breakdown))
                        if use_exception:
                            conn.execute('UPDATE team_tip_exceptions SET used_at=? WHERE shift=?', (now, shift['id']))
                            audit(conn, member['id'], f'Used approved tip exception: shift {shift["id"]}')
                else:
                    error = 'That action is unavailable for your current shift.'
                if not error:
                    audit(conn, member['id'], action)
                    if key:
                        conn.execute('INSERT INTO team_clock_receipts VALUES (?,?,?,?)',
                                     (member['id'], key, fingerprint, now))
                    conn.execute('UPDATE team_sessions SET expires=?, completed_key=? WHERE digest=?',
                                 (now + 180, key if kiosk else None, digest))
            if not error:
                session['team_saved'] = timestamp(now)
                return {'saved': True, 'destination': destination} if wants_json else redirect(destination, 303)
            if wants_json:
                return {'error': error}, 422
        history = records(member['id']) if member else []
        selected = request.args.get('record')
        if selected is not None:
            if not member or kiosk:
                abort(403)
            history = [row for row in history if str(row['id']) == selected]
            if not history:
                abort(404)
        if request.method == 'GET' and request.args.get('format') == 'csv':
            if not member or kiosk:
                abort(403)
            return employee_csv(member, history, selected)
        return page(member=member, history=history, error=error, saved=session.pop('team_saved', None),
                    kiosk=kiosk, station=station, clock_destination=destination,
                    draft_scope=digest if member else '',
                    session_seconds=max(0, login['expires'] - now) if login and member else 0,
                    selected_record=selected, report_date=timestamp(now) if selected else None,
                    clock_snapshot=now,
                    time_changes=time_changes(member['id']) if member else {},
                    changes=tip_changes(member['id']) if member and selected else {},
                    shift=next((row for row in history if row['ended'] is None), None) if not selected else None,
                    credential=request.args.get('card', '')[:128],
                    submission_keys={action: secrets.token_urlsafe(24) for action in ('in','break','resume','out')}), status_code

    def active_printable_badge(member_id):
        require_owner()
        if not session.get('staff'):
            abort(403)
        badge = db().execute("""SELECT b.qr_token, b.issued, m.name, m.role, m.id AS member
                              FROM team_badges b JOIN team_members m ON m.id=b.member
                              WHERE b.member=? AND m.active=1 AND b.status='Active' AND b.qr_token IS NOT NULL
                              ORDER BY CASE WHEN b.kind='QR' THEN 0 ELSE 1 END LIMIT 1""", (member_id,)).fetchone()
        if not badge:
            abort(404)
        return badge

    @team.get('/owner/team/card/<int:member_id>')
    def printable_card(member_id):
        return render_template('team_badge.html', badge=active_printable_badge(member_id),
                               clock_address=public_link(url_for('team.clock')))

    @team.get('/owner/team/card/<int:member_id>.png')
    def card_image(member_id):
        badge = active_printable_badge(member_id)
        output = io.BytesIO()
        qrcode.make(public_link(url_for('team.clock', card=badge['qr_token']))).save(output, 'PNG')
        output.seek(0)
        return send_file(output, mimetype='image/png')

    def normalize_employee_photo(photo):
        if len(photo.stream.read(2 * 1024 * 1024 + 1)) > 2 * 1024 * 1024:
            return None, ('Choose a photo no larger than 2 MB.', 413)
        photo.stream.seek(0)
        try:
            with Image.open(photo.stream, formats=['JPEG', 'PNG', 'WEBP']) as source:
                if source.width * source.height > 12_000_000:
                    return None, ('Choose a smaller photo.', 413)
                image = ImageOps.exif_transpose(source)
                image.thumbnail((512, 512))
                clean = Image.new('RGB', image.size)
                clean.paste(image.convert('RGB'))
                output = io.BytesIO()
                clean.save(output, 'JPEG', quality=85)
                image_bytes = output.getvalue()
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError, ValueError):
            return None, ('Choose a valid JPEG, PNG, or WebP photo.', 400)
        return image_bytes, None

    @team.route('/owner/team/photo/<int:member_id>', methods=['GET', 'POST'])
    def employee_photo(member_id):
        require_owner()
        if not session.get('staff'):
            abort(403)
        conn = db()
        if request.method == 'GET':
            photo = conn.execute('SELECT jpeg FROM team_member_photos WHERE member=?', (member_id,)).fetchone()
            if not photo:
                abort(404)
            return send_file(io.BytesIO(photo['jpeg']), mimetype='image/jpeg')
        action = request.form.get('action')
        if action not in ('upload', 'remove'):
            abort(400)
        image_bytes = None
        if action == 'upload':
            photo = request.files.get('photo')
            if not photo or not photo.filename:
                return 'Choose a JPEG, PNG, or WebP photo.', 400
            image_bytes, photo_error = normalize_employee_photo(photo)
            if photo_error:
                return photo_error
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            if not conn.execute('SELECT 1 FROM team_members WHERE id=?', (member_id,)).fetchone():
                abort(404)
            if image_bytes is None:
                conn.execute('DELETE FROM team_member_photos WHERE member=?', (member_id,))
                audit(conn, member_id, 'Owner removed employee photo')
            else:
                conn.execute('INSERT OR REPLACE INTO team_member_photos VALUES (?,?)', (member_id, image_bytes))
                audit(conn, member_id, 'Owner updated employee photo')
        return redirect(url_for('team.owner', _anchor=f'employee-{member_id}'), 303)

    @team.route('/owner/team', methods=['GET', 'POST'])
    def owner():
        require_owner()
        if not session.get('staff'):
            return redirect('/staff')
        conn = db()
        error = None
        invitation = None
        invite_name = None
        filters, first, last = report_filters()
        team_shift = request.args.get('team_shift')
        if request.method == 'POST':
            action = request.form.get('action')
            name = request.form.get('name', '').strip()
            role = request.form.get('role')
            pin = request.form.get('pin', '')
            contact = tuple(request.form.get(field, '').strip() for field in ('email','phone','hire_date'))
            email, phone, hire_date = contact
            try:
                contact_valid = (
                    (not email or (len(email) <= 254 and re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)))
                    and (not phone or re.fullmatch(r'[0-9+(). xX-]{3,40}', phone))
                    and (not hire_date or date.fromisoformat(hire_date).isoformat() == hire_date)
                )
            except ValueError:
                contact_valid = False
            if action in ('add','edit-employee') and not contact_valid:
                error = 'Enter a valid email address, phone number, and hire date, or leave them blank.'
            elif action == 'manager-policy':
                updated = (request.form.get('approve') == 'yes', request.form.get('correct_time') == 'yes')
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    previous = tuple(manager_policy(conn))
                    if previous != updated:
                        conn.execute('INSERT OR REPLACE INTO team_manager_policy VALUES (1,?,?)', updated)
                        audit_policy(conn, 'Owner updated manager permissions. '
                                     f'Tip approval: {"allowed" if updated[0] else "disabled"}. '
                                     f'Time corrections: {"allowed" if updated[1] else "disabled"}.')
            elif action == 'split-barback':
                error = split_barback_pool(conn)
            elif action == 'allocate-barback':
                error = allocate_barback_tip(conn)
            elif action == 'tip-policy':
                value = request.form.get('barback_percent', '')
                if not re.fullmatch(r'[0-9]{1,3}', value) or int(value) > 100:
                    error = 'Enter a whole percentage from 0 to 100.'
                else:
                    with conn:
                        conn.execute('BEGIN IMMEDIATE')
                        previous = current_tip_percent(conn)
                        if previous != int(value):
                            conn.execute('INSERT OR REPLACE INTO team_tip_policy VALUES (1,?)', (int(value),))
                            conn.execute('INSERT INTO team_tip_policy_history(effective_at,barback_percent) VALUES (?,?)',
                                         (int(time.time()), int(value)))
                            audit_policy(conn, f'Owner changed the barback share for new shifts from {previous}% to {int(value)}%.')
            elif action == 'barback-visibility':
                visible = request.form.get('visible') == 'yes'
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    previous = bool(conn.execute('SELECT 1 FROM team_tip_visibility WHERE visible=1').fetchone())
                    if previous != visible:
                        conn.execute('INSERT OR REPLACE INTO team_tip_visibility VALUES (1,?)', (visible,))
                        audit_policy(conn, 'Owner ' + ('enabled' if visible else 'disabled') + ' barback access to their own recorded allocations.')
            elif action == 'edit-employee':
                if not 0 < len(name) <= 100 or role not in ROLES:
                    error = 'Enter a valid name and employee role.'
                else:
                    with conn:
                        conn.execute('BEGIN IMMEDIATE')
                        employee = conn.execute('SELECT id,name,role FROM team_members WHERE id=? AND active=1',
                                                (request.form.get('member', ''),)).fetchone()
                        if not employee:
                            abort(404)
                        profile = conn.execute('SELECT * FROM team_member_profiles WHERE member=?',
                                               (employee['id'],)).fetchone()
                        profile_version = str(profile['revision']) if profile else '0'
                        prior_contact = (profile['email'], profile['phone'], profile['hire_date']) if profile else ('', '', '')
                        if (employee['name'], employee['role']) != (
                                request.form.get('previous_name'), request.form.get('previous_role')) or (
                                request.form.get('profile_version', '0') != profile_version):
                            error = 'This profile changed. Review the current values before saving.'
                        elif (employee['name'], employee['role']) != (name, role) or contact != prior_contact:
                            conn.execute('UPDATE team_members SET name=?,role=? WHERE id=?',
                                         (name, role, employee['id']))
                            conn.execute("""INSERT INTO team_member_profiles(member,email,phone,hire_date)
                                         VALUES (?,?,?,?) ON CONFLICT(member) DO UPDATE SET email=excluded.email,
                                         phone=excluded.phone,hire_date=excluded.hire_date,revision=revision+1""",
                                         (employee['id'], *contact))
                            audit(conn, employee['id'],
                                  f'Owner edited employee: {employee["name"]} ({employee["role"]}) → {name} ({role})')
            elif action == 'resolve-correction':
                note = request.form.get('resolution', '').strip()
                if not 1 <= len(note) <= 500:
                    error = 'Enter a resolution of up to 500 characters.'
                else:
                    with conn:
                        entry = conn.execute("""UPDATE team_correction_requests SET resolved_at=?,resolution=?
                                             WHERE id=? AND resolved_at IS NULL RETURNING member,shift""",
                                             (int(time.time()), note, request.form.get('correction_id', ''))).fetchone()
                        if not entry:
                            error = 'This request has already been resolved or does not exist.'
                        else:
                            audit(conn, entry['member'], f'Owner resolved correction request: shift {entry["shift"]}')
            elif action == 'reset-pin':
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    employee = conn.execute('SELECT id,name FROM team_members WHERE id=? AND active=1',
                                            (request.form.get('member', ''),)).fetchone()
                    if not employee:
                        abort(404)
                    member = employee['id']
                    conn.execute('UPDATE team_members SET pin=? WHERE id=?',
                                 (generate_password_hash(secrets.token_urlsafe(32)), member))
                    conn.execute('DELETE FROM team_sessions WHERE member=?', (member,))
                    invitation = issue_setup_code(conn, member)
                    invite_name = employee['name']
                    audit(conn, member, 'Owner reset employee PIN')
            elif action == 'correct-break':
                error = correct_break(conn)
            elif action == 'record-missed-shift':
                error = record_missed_shift(conn)
            elif action in ('allow-tip-exception', 'record-missing-tip'):
                error = handle_missing_tip(conn, action)
            elif action == 'reassign-time':
                error = reassign_timecard(conn)
            elif action == 'correct-time':
                error = correct_timecard(conn)
            elif action == 'review-timecard':
                error = review_timecard(conn)
            elif action == 'add-tip-note':
                error = add_tip_review_note(conn)
            elif action in ('review', 'approve', 'lock', 'correct-tip', 'request-tip-correction'):
                error = review_tip(conn)
            elif action == 'add' and 0 < len(name) <= 100 and role in ROLES and (
                    not pin or re.fullmatch(r'[0-9]{6,12}', pin)):
                photo = request.files.get('photo')
                image_bytes, photo_error = normalize_employee_photo(photo) if photo else (None, None)
                if photo_error:
                    return photo_error
                with conn:
                    member = conn.execute('INSERT INTO team_members(name,role,pin,created_at) VALUES (?,?,?,?)',
                                          (name, role, generate_password_hash(pin or secrets.token_urlsafe(32)),
                                           int(time.time()))).lastrowid
                    if any(contact):
                        conn.execute('INSERT INTO team_member_profiles(member,email,phone,hire_date) VALUES (?,?,?,?)',
                                     (member, *contact))
                    if image_bytes is not None:
                        conn.execute('INSERT INTO team_member_photos VALUES (?,?)', (member, image_bytes))
                    if not pin:
                        invitation = issue_setup_code(conn, member)
                        invite_name = name
                    else:
                        issue_first_qr_badge(conn, member)
                    audit(conn, member, 'Employee added by owner')
            elif action in ('disable', 'card', 'revoke', 'lost', 'enable-badge') and request.form.get('member', '').isdigit():
                member = int(request.form['member'][:12])
                note = request.form.get('badge_note', '').strip()
                if len(note) > 300:
                    return 'Keep badge notes to 300 characters or fewer.', 400
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    employee = conn.execute('SELECT active FROM team_members WHERE id=?', (member,)).fetchone()
                    if not employee or not employee['active']:
                        abort(404)
                    now = int(time.time())
                    badge_events = []
                    if action == 'disable':
                        conn.execute('UPDATE team_members SET active=0,deactivated_at=? WHERE id=?', (now, member))
                        conn.execute('DELETE FROM team_sessions WHERE member=?', (member,))
                        conn.execute('DELETE FROM team_invitations WHERE member=?', (member,))
                        retired = conn.execute("""UPDATE team_badges SET status='Disabled',retired=?
                                                 WHERE member=? AND status='Active' RETURNING id""",
                                               (now, member)).fetchall()
                        badge_events.extend((row['id'], 'Disabled', 'Employee deactivated') for row in retired)
                    elif action == 'card':
                        card = request.form.get('card', '').strip()
                        kind = 'NFC' if card else 'QR'
                        card = card or secrets.token_urlsafe(24)
                        if not re.fullmatch(r'[A-Za-z0-9_-]{4,128}', card) or re.fullmatch(r'TB-[0-9]+', card.upper()):
                            return 'Invalid card identifier', 400
                        if conn.execute('SELECT 1 FROM team_badges WHERE digest=?', (badge_digest(card),)).fetchone():
                            return 'This badge was already issued. Use a fresh badge.', 409
                        replaced = conn.execute("""UPDATE team_badges SET status='Replaced',retired=? WHERE member=?
                                     AND kind IN (?, 'Legacy') AND status='Active' RETURNING id""", (now, member, kind)).fetchall()
                        issued = conn.execute("""INSERT INTO team_badges(member,kind,digest,qr_token,issued,status)
                                     VALUES (?,?,?,?,?,'Active')""",
                                     (member, kind, badge_digest(card), card if kind == 'QR' else None, now)).lastrowid
                        conn.executemany('UPDATE team_badges SET replaced_by=? WHERE id=?',
                                         ((issued, row['id']) for row in replaced))
                        badge_events.extend((row['id'], 'Replaced', '') for row in replaced)
                        badge_events.append((issued, 'Issued', note))
                    elif action == 'enable-badge':
                        badge = conn.execute("""SELECT id,kind FROM team_badges
                                              WHERE id=? AND member=? AND status='Disabled'""",
                                             (request.form.get('badge', ''), member)).fetchone()
                        if not badge:
                            return 'Only a disabled badge belonging to this employee can be re-enabled.', 409
                        if conn.execute("""SELECT 1 FROM team_badges WHERE member=? AND status='Active'
                                         AND (kind=? OR kind='Legacy' OR ?='Legacy')""",
                                        (member, badge['kind'], badge['kind'])).fetchone():
                            return 'Disable the current badge of this type before re-enabling another.', 409
                        conn.execute("UPDATE team_badges SET status='Active',retired=NULL WHERE id=?", (badge['id'],))
                        badge_events.append((badge['id'], 'Re-enabled', note))
                    else:
                        status = 'Lost' if action == 'lost' else 'Disabled'
                        retired = conn.execute("""UPDATE team_badges SET status=?,retired=?
                                                 WHERE id=? AND member=? AND status='Active' RETURNING id""",
                                               (status, now, request.form.get('badge',''), member)).fetchone()
                        if not retired:
                            return 'Badge is already retired or does not belong to this employee.', 409
                        badge_events.append((retired['id'], status, note))
                    conn.executemany('INSERT INTO team_badge_events(badge,at,status,note) VALUES (?,?,?,?)',
                                     ((badge_id, now, status, event_note) for badge_id, status, event_note in badge_events))
                    conn.executemany('DELETE FROM team_sessions WHERE badge=?',
                                     ((badge_id,) for badge_id, status, _ in badge_events
                                      if status in ('Replaced', 'Lost', 'Disabled')))
                    audit(conn, member, action)
            else:
                error = 'Enter a name, role and a personal PIN of 6–12 digits.'
            if not error and not invitation:
                if 'shift' in filters:
                    return redirect(url_for('team.owner', shift=filters['shift'], _anchor='team-reports'), 303)
                if filters or team_shift:
                    return redirect(url_for('team.owner', team_shift=team_shift, _anchor='team-reports', **filters), 303)
                return redirect(url_for('team.owner'), 303)
        all_shifts = records()
        team_window = None
        if team_shift is not None:
            team_window = next((row for row in all_shifts if str(row['id']) == team_shift and row['ended'] is not None), None)
            if team_window is None:
                abort(404)
        history = list(filter_records(all_shifts, filters, first, last))
        if team_window is not None:
            history = [row for row in history if row['started'] < team_window['ended']
                       and (row['ended'] is None or row['ended'] > team_window['started'])]
        if 'shift' in filters and not history:
            abort(404)
        corrections = time_changes()
        tips = tip_changes()
        if request.args.get('format') == 'csv':
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(['Employee ID', 'Employee', 'Role', 'Clock in', 'Clock out', 'Break minutes',
                             'Hours', 'Reported tips', 'Bartender share', 'Barback share', 'Tip status',
                             'Pacific work date', 'Clock corrections', 'Tip corrections', 'Break corrections',
                             'Correction count', 'Shift status', 'Approved by', 'Recorded barback allocation',
                             'Original reported tips', 'Original cash tips', 'Original card tips',
                             'Original digital tips', 'Tip notes', 'Used tip exception', 'Clock-in identification', 'Clock-in station',
                             'Original POS adjustment', 'Assignment corrections', 'Late tip entry time', 'Late tip entry reason',
                             'Timecard review', 'Timecard reviewed at'])
            break_counts = {row['shift']: row['total'] for row in conn.execute(
                'SELECT shift, COUNT(*) AS total FROM team_break_history GROUP BY shift')}
            assignment_counts = {row['shift']: row['total'] for row in conn.execute(
                'SELECT shift, COUNT(*) AS total FROM team_shift_reassignments GROUP BY shift')}
            allocations = allocation_totals()
            for row in history:
                clock_count = len(corrections.get(row['id'], []))
                tip_count = sum(change['status'] == 'Submitted' for change in tips.get(row['id'], []))
                break_count = break_counts.get(row['id'], 0)
                assignment_count = assignment_counts.get(row['id'], 0)
                writer.writerow([f"TB-{row['member']:04d}", csv_text(row['name']), row['role'],
                                 timestamp(row['started']), timestamp(row['ended']), row['breaks'] // 60,
                                 round((row['ended'] - row['started'] - row['breaks']) / 3600, 2) if row['ended'] else '',
                                 money(row['tips']), money(row['tips'] - row['barback']) if row['tips'] is not None else '',
                                 money(row['barback']), row['tip_status'] if row['role'] == 'Bartender' and row['ended'] else '',
                                 datetime.fromtimestamp(row['started'], PACIFIC).strftime('%b %d, %Y'),
                                 clock_count, tip_count, break_count, clock_count + tip_count + break_count + assignment_count,
                                 'Completed' if row['ended'] is not None else 'On break' if row['on_break'] else 'Clocked in',
                                 (row['tip_approver'] or 'Owner') if row['tip_status'] in ('Approved', 'Locked') else '',
                                 money(allocations[row['id']]) if row['id'] in allocations else '',
                                 *(money(row[field]) if row[field] is not None else '' for field in
                                   ('original_tips', 'cash_tips', 'card_tips', 'digital_tips')),
                                 csv_text(row['tip_notes']),
                                 csv_text(row['exception_reason']) if row['exception_used'] else '', row['identification'],
                                 csv_text(row['station']),
                                 money(row['tip_adjustment']) if row['tip_adjustment'] is not None else '', assignment_count,
                                 timestamp(row['late_tip_at']) if row['late_tip_at'] is not None else '',
                                 csv_text(row['late_tip_reason']),
                                 ('Reviewed' if row['timecard_reviewed'] is not None else 'Awaiting review')
                                 if row['ended'] is not None else '',
                                 timestamp(row['timecard_reviewed']) if row['timecard_reviewed'] is not None else ''])
            return output.getvalue(), 200, {'Content-Type': 'text/csv; charset=utf-8',
                                            'Content-Disposition': 'attachment; filename=trunks-shifts.csv'}
        badges = {}
        for badge in conn.execute('SELECT * FROM team_badges ORDER BY id DESC'):
            badges.setdefault(badge['member'], []).append(badge)
        badge_events = {}
        for entry in conn.execute('SELECT * FROM team_badge_events ORDER BY id'):
            badge_events.setdefault(entry['badge'], []).append(entry)
        now = int(time.time())
        summary_date = datetime.fromtimestamp(now, PACIFIC).date()
        return page(owner=True, history=history, roles=ROLES, error=error, invitation=invitation, changes=tips,
                    invite_name=invite_name, barback_allocations=allocation_totals(), manager_policy=manager_policy(conn),
                    barback_shifts=[row for row in all_shifts if row['role'] == 'Barback' and row['ended']],
                    recorded_allocations=conn.execute("""SELECT a.*, m.name FROM team_barback_allocations a
                        JOIN team_shifts s ON s.id=a.recipient JOIN team_members m ON m.id=s.member
                        WHERE a.id=(SELECT MAX(id) FROM team_barback_allocations
                                    WHERE source=a.source AND revision=a.revision AND recipient=a.recipient)
                        ORDER BY m.name""").fetchall(),
                    barback_visible=bool(conn.execute('SELECT 1 FROM team_tip_visibility WHERE visible=1').fetchone()),
                    current_tip_percent=current_tip_percent(conn),
                    badges=badges, badge_events=badge_events,
                    closing=closing_summary(all_shifts, summary_date, now),
                    time_changes=corrections, filters=filters,
                    report_presets=report_presets(now, filters),
                    csv_url=url_for('team.owner', format='csv', team_shift=team_shift, **filters),
                    team_window=team_window,
                    report_date=timestamp(int(time.time())),
                    period_start=first.strftime('%b %d, %Y') if 'from' in filters else None,
                    period_end=last.strftime('%b %d, %Y') if 'through' in filters else None,
                    employees=conn.execute("""SELECT m.*,p.email,p.phone,p.hire_date,COALESCE(p.revision,0) AS profile_version,
                                              EXISTS(SELECT 1 FROM team_member_photos WHERE member=m.id) AS has_photo
                                            FROM team_members m LEFT JOIN team_member_profiles p ON p.member=m.id
                                            ORDER BY m.name""").fetchall())

    app.register_blueprint(team)

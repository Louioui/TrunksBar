"""Private employee timekeeping and reported tip records."""
import csv
import hashlib
import hmac
import io
import json
import re
import secrets
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

ROLES = ('Bartender', 'Barback', 'Security', 'Manager')
PACIFIC = ZoneInfo('America/Los_Angeles')
DEMO_NFC_BADGES = ('DEMO-NFC-CARD', 'DEMO-NFC-KEYFOB')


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
        CREATE TABLE IF NOT EXISTS team_pin_lookup (
            tag BLOB PRIMARY KEY, member INTEGER NOT NULL REFERENCES team_members(id), verifier TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_retired_legacy_pins (
            verifier TEXT PRIMARY KEY
        );
        CREATE TRIGGER IF NOT EXISTS team_preserve_legacy_pin BEFORE UPDATE OF pin ON team_members
        WHEN OLD.pin<>NEW.pin AND NOT EXISTS
            (SELECT 1 FROM team_pin_lookup WHERE member=OLD.id AND verifier=OLD.pin)
        BEGIN
            INSERT OR IGNORE INTO team_retired_legacy_pins VALUES (OLD.pin);
        END;
        CREATE TABLE IF NOT EXISTS team_member_profiles (
            member INTEGER PRIMARY KEY REFERENCES team_members(id),
            email TEXT NOT NULL, phone TEXT NOT NULL, hire_date TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS team_member_photos (
            member INTEGER PRIMARY KEY REFERENCES team_members(id), jpeg BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_scheduled_shifts (
            id INTEGER PRIMARY KEY, member INTEGER NOT NULL REFERENCES team_members(id),
            role TEXT NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL,
            version INTEGER NOT NULL DEFAULT 1, canceled INTEGER NOT NULL DEFAULT 0,
            CHECK (ends > starts)
        );
        CREATE TABLE IF NOT EXISTS team_schedule_notices (
            id INTEGER PRIMARY KEY, scheduled_shift INTEGER NOT NULL REFERENCES team_scheduled_shifts(id),
            member INTEGER NOT NULL REFERENCES team_members(id), action TEXT NOT NULL,
            role TEXT NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL,
            created_at INTEGER NOT NULL, read_at INTEGER
        );
        CREATE INDEX IF NOT EXISTS team_schedule_notices_member ON team_schedule_notices(member, id);
        CREATE TABLE IF NOT EXISTS team_shift_coverage (
            id INTEGER PRIMARY KEY, shift INTEGER NOT NULL REFERENCES team_scheduled_shifts(id),
            original INTEGER NOT NULL REFERENCES team_members(id),
            replacement INTEGER NOT NULL REFERENCES team_members(id),
            version INTEGER NOT NULL, role TEXT NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL,
            status TEXT NOT NULL, owner_seen INTEGER NOT NULL DEFAULT 0
        );
        CREATE UNIQUE INDEX IF NOT EXISTS team_shift_coverage_pending ON team_shift_coverage(shift)
            WHERE status IN ('Offered','Accepted');
        CREATE TABLE IF NOT EXISTS team_shifts (
            id INTEGER PRIMARY KEY, member INTEGER NOT NULL, role TEXT NOT NULL,
            started INTEGER NOT NULL, ended INTEGER, tips INTEGER, barback INTEGER
        );
        CREATE TABLE IF NOT EXISTS team_shift_schedule_snapshots (
            shift INTEGER PRIMARY KEY REFERENCES team_shifts(id),
            scheduled_shift INTEGER NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL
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
        CREATE TABLE IF NOT EXISTS team_owner_updates (
            id INTEGER PRIMARY KEY, at INTEGER NOT NULL, message TEXT NOT NULL,
            member INTEGER, shift INTEGER, scheduled_shift INTEGER, incident_key TEXT UNIQUE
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
            confirmation TEXT,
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
        if 'confirmation' not in {row['name'] for row in conn.execute('PRAGMA table_info(team_clock_receipts)')}:
            conn.execute('ALTER TABLE team_clock_receipts ADD COLUMN confirmation TEXT')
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

    def punch_confirmation(action, name, role, used_exception):
        note = ''
        if action == 'out' and used_exception:
            note = 'Clock-out saved with an approved exception. Your earnings report still needs to be recorded.'
        elif action == 'out' and role == 'Bartender':
            note = 'Your bartender tip report was submitted with your clock-out.'
        elif action == 'out' and role == 'Barback':
            note = 'Your barback earnings report was submitted with your clock-out.'
        elif action == 'in' and role in ('Bartender', 'Barback'):
            note = 'Enter your reported earnings when you clock out.'
        return {
            'label': {'in': 'Clocked in', 'out': 'Clocked out', 'break': 'On break', 'resume': 'Back from break'}[action],
            'first_name': next(iter(name.split(maxsplit=1)), ''), 'role': role, 'note': note,
        }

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
            if tip_report == 'missing' and row['tip_status'] not in ('Missing tip report', 'Missing earnings report'):
                continue
            if filters.get('shift_state', 'completed' if row['ended'] is not None else 'open') != (
                    'completed' if row['ended'] is not None else 'open'):
                continue
            status = ('On break' if row['on_break'] else 'Clocked in') if row['ended'] is None else (
                row['tip_status'] if row['role'] in ('Bartender', 'Barback') else 'Completed')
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
            'missing': [row for row in history if row['tip_status'] in ('Missing tip report', 'Missing earnings report')],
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
            'barback': sum(row['barback'] or 0 for row in reports),
            'report_count': len(reports),
            'completed_count': len(completed),
            'completed': sorted(completed, key=lambda row: row['ended'], reverse=True),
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
                   s.barback AS barback,
                   CASE WHEN s.tips IS NULL AND s.ended IS NOT NULL AND s.role='Bartender' THEN 'Missing tip report'
                        WHEN s.tips IS NULL AND s.ended IS NOT NULL AND s.role='Barback' THEN 'Missing earnings report'
                        ELSE COALESCE(h.status,'Submitted') END AS tip_status,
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
        output = io.StringIO()
        writer = csv.writer(output)
        show_earnings = any(row['role'] in ('Bartender', 'Barback') for row in history)
        columns = ['Bar', 'Address', 'Employee ID', 'Employee', 'Role', 'Pacific work date',
                   'Scheduled start', 'Scheduled end', 'Clock in', 'Clock out', 'Break minutes', 'Hours']
        if show_earnings:
            columns += ['Reported bartender tips', 'Reported POS tips', 'Reported cash tips',
                        'Reported barback earnings', 'Earnings report status']
        columns += ['Review status', 'Correction history', 'Employee timestamp', 'Owner timestamp']
        writer.writerow(columns)
        conn = db()
        snapshots = schedule_snapshots(conn)
        schedules = conn.execute('SELECT member,role,starts,ends FROM team_scheduled_shifts WHERE member=? ORDER BY starts',
                                 (member['id'],)).fetchall()
        clock_changes = time_changes(member['id'])
        earnings_changes = tip_changes(member['id'])
        break_changes = {}
        for change in db().execute("""SELECT h.* FROM team_break_history h JOIN team_shifts s ON s.id=h.shift
                                    WHERE s.member=? ORDER BY h.at,h.id""", (member['id'],)):
            break_changes.setdefault(change['shift'], []).append(change)
        conn.commit()
        for row in history:
            ended = row['ended']
            work_date = datetime.fromtimestamp(row['started'], PACIFIC).date()
            scheduled = snapshots.get(row['id']) or schedule_for_record(schedules, row)
            changes = [f"Clock: {item['reason']} ({timestamp(item['at'])})" for item in clock_changes.get(row['id'], [])]
            changes += [f"Earnings: {item['reason']} ({timestamp(item['at'])})" for item in earnings_changes.get(row['id'], [])
                        if item['status'] == 'Submitted' and item['reason']]
            changes += [f"Break: {item['reason']} ({timestamp(item['at'])})" for item in break_changes.get(row['id'], [])]
            if row['manual_recorded_at'] is not None:
                changes.append(f"Owner recorded missed shift: {row['manual_reason']} "
                               f"({timestamp(row['manual_recorded_at'])})")
            if row['late_tip_at'] is not None:
                changes.append(f"Owner entered missing earnings: {money(row['tips'])}; "
                               f"{row['late_tip_reason']} ({timestamp(row['late_tip_at'])})")
            owner_at = latest_owner_action(row, clock_changes.get(row['id'], []),
                                           earnings_changes.get(row['id'], []), break_changes.get(row['id'], []))
            fields = ['Trunks Bar', '8809 Santa Monica Blvd, West Hollywood, CA 90069',
                      f"TB-{row['member']:04d}", csv_text(row['name']), row['role'],
                      work_date.strftime('%b %d, %Y'),
                      timestamp(scheduled['starts']) if scheduled else '',
                      timestamp(scheduled['ends']) if scheduled else '',
                      timestamp(row['started']), timestamp(ended) if ended is not None else '',
                      row['breaks'] // 60,
                      round((ended - row['started'] - row['breaks']) / 3600, 2) if ended is not None else '']
            if show_earnings:
                fields += [money(row['tips']) if row['role'] == 'Bartender' and row['tips'] is not None else '',
                           money(row['card_tips']) if row['role'] == 'Bartender' and row['card_tips'] is not None else '',
                           money(row['cash_tips']) if row['role'] == 'Bartender' and row['cash_tips'] is not None else '',
                           money(row['tips']) if row['role'] == 'Barback' and row['tips'] is not None else '',
                           ('Reviewed' if row['tip_status'] == 'Owner reviewed' else row['tip_status'])
                           if row['role'] in ('Bartender', 'Barback') and ended else '']
            fields += ['Reviewed' if row['timecard_reviewed'] is not None else 'Needs review' if ended else 'In progress',
                       csv_text('; '.join(changes)), timestamp(row['created_at']),
                       timestamp(owner_at) if owner_at is not None else '']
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

    def schedule_for_record(schedules, record):
        """Match a timecard to the closest assignment for that employee."""
        candidates = [item for item in schedules if item['member'] == record['member']
                      and item['role'] == record['role']]
        started = record['started']
        overlapping = [item for item in candidates if item['starts'] <= started < item['ends']]
        if overlapping:
            return min(overlapping, key=lambda item: abs(item['starts'] - started))
        work_date = datetime.fromtimestamp(started, PACIFIC).date()
        same_day = [item for item in candidates
                    if datetime.fromtimestamp(item['starts'], PACIFIC).date() == work_date]
        return min(same_day, key=lambda item: abs(item['starts'] - started)) if same_day else None

    def capture_schedule_snapshot(conn, shift, member, role, started):
        schedules = conn.execute("""SELECT id,member,role,starts,ends FROM team_scheduled_shifts
                                    WHERE member=? AND canceled=0""", (member,)).fetchall()
        assigned = schedule_for_record(schedules, {'member': member, 'role': role, 'started': started})
        conn.execute('DELETE FROM team_shift_schedule_snapshots WHERE shift=?', (shift,))
        if assigned is not None:
            conn.execute("""INSERT INTO team_shift_schedule_snapshots(shift,scheduled_shift,starts,ends)
                            VALUES (?,?,?,?)""", (shift, assigned['id'], assigned['starts'], assigned['ends']))

    def schedule_snapshots(conn):
        return {row['shift']: row for row in conn.execute(
            'SELECT shift,starts,ends FROM team_shift_schedule_snapshots')}

    def latest_owner_action(record, clocks=(), earnings=(), breaks=()):
        times = [record[key] for key in ('manual_recorded_at', 'late_tip_at', 'timecard_reviewed')
                 if record[key] is not None]
        times.extend(item['at'] for item in (*clocks, *earnings, *breaks) if item['actor'] == 'Owner')
        return max(times) if times else None

    def page(**kwargs):
        kwargs['report_date'] = timestamp(int(time.time()))
        kwargs['demo_nfc_badges'] = DEMO_NFC_BADGES if app.config.get('OWNER_DEMO') else ()
        member = kwargs.get('member')
        if member and not kwargs.get('selected_record'):
            now_local = datetime.now(PACIFIC)
            today_start = datetime.combine(now_local.date(), datetime.min.time(), PACIFIC)
            tomorrow_start = today_start + timedelta(days=1)
            kwargs['today_schedule'] = db().execute("""SELECT role,starts,ends FROM team_scheduled_shifts
                WHERE member=? AND canceled=0 AND starts<? AND ends>?
                ORDER BY CASE WHEN starts<=? AND ends>? THEN 0 ELSE 1 END,
                    ABS(starts-?) LIMIT 1""",
                (member['id'], int(tomorrow_start.timestamp()), int(today_start.timestamp()),
                 int(now_local.timestamp()), int(now_local.timestamp()), int(now_local.timestamp()))).fetchone()
        if member and not kwargs.get('kiosk'):
            if not kwargs.get('selected_record'):
                kwargs['upcoming_shifts'] = db().execute("""SELECT id,role,starts,ends,version,starts>? AS can_offer FROM team_scheduled_shifts
                    WHERE member=? AND canceled=0 AND ends>? ORDER BY starts,id""",
                    (int(time.time()), member['id'], int(time.time()))).fetchall()
                kwargs['coverage_requests'] = coverage_requests(member['id'])
                kwargs['schedule_notices'] = db().execute("""SELECT * FROM team_schedule_notices
                    WHERE member=? ORDER BY (read_at IS NULL) DESC,id DESC LIMIT 30""", (member['id'],)).fetchall()
        if kwargs.get('owner') and not kwargs.get('filters', {}).get('shift'):
            kwargs['coverage_requests'] = coverage_requests()
            kwargs['scheduled_shifts'] = db().execute("""SELECT s.*,m.name,m.active FROM team_scheduled_shifts s
                JOIN team_members m ON m.id=s.member WHERE s.canceled=0 AND s.ends>? ORDER BY s.starts,s.id""",
                (int(time.time()),)).fetchall()
            kwargs['owner_updates'] = db().execute("""SELECT n.*,m.name FROM team_owner_updates n
                LEFT JOIN team_members m ON m.id=n.member ORDER BY n.id DESC LIMIT 20""").fetchall()
        history = kwargs.get('history') or []
        completed = [row for row in history if row['ended'] is not None]
        if completed:
            kwargs['report_totals'] = {
                'completed': len(completed),
                'worked_minutes': sum(row['ended'] - row['started'] - row['breaks'] for row in completed) // 60,
                'break_minutes': sum(row['breaks'] for row in completed) // 60,
            }
        if kwargs.get('owner') and len(history) > 1:
            tip_reports = [row for row in completed if row['tips'] is not None]
            missing_tips = sum(row['tip_status'] in ('Missing tip report', 'Missing earnings report') for row in completed)
            if tip_reports or missing_tips:
                kwargs['report_tip_totals'] = {
                    'count': len(tip_reports),
                    'missing': missing_tips,
                    'reported': sum(row['tips'] for row in tip_reports),
                }
        if kwargs.get('owner') and len(history) > 50:
            report_args = dict(kwargs['filters'])
            if kwargs.get('team_window'):
                report_args['team_shift'] = kwargs['team_window']['id']
            if request.args.get('print_all') == '1' and request.method == 'GET':
                kwargs['report_back_url'] = url_for('team.owner', **report_args, _anchor='team-reports')
            else:
                pages = (len(history) + 49) // 50
                page_number = max(1, min(pages, request.args.get('report_page', 1, type=int)))
                start = (page_number - 1) * 50
                kwargs['report_page_info'] = {
                    'first': start + 1, 'last': min(start + 50, len(history)), 'total': len(history),
                    'previous': url_for('team.owner', **report_args, report_page=page_number - 1, _anchor='team-reports')
                    if page_number > 1 else None,
                    'next': url_for('team.owner', **report_args, report_page=page_number + 1, _anchor='team-reports')
                    if page_number < pages else None,
                    'print_all': url_for('team.owner', **report_args, print_all=1, _anchor='team-print'),
                }
                kwargs['history'] = history = history[start:start + 50]
        scheduled_by_shift = {}
        if history:
            conn = db()
            snapshots = schedule_snapshots(conn)
            schedules = conn.execute('SELECT member,role,starts,ends FROM team_scheduled_shifts ORDER BY starts').fetchall()
            for row in history:
                scheduled_by_shift[row['id']] = snapshots.get(row['id']) or schedule_for_record(schedules, row)
        kwargs['scheduled_by_shift'] = scheduled_by_shift
        ids = {row['id'] for row in history}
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
        kwargs['owner_action_by_shift'] = {
            row['id']: latest_owner_action(row,
                kwargs.get('time_changes', {}).get(row['id'], []),
                kwargs.get('changes', {}).get(row['id'], []),
                kwargs['break_history'].get(row['id'], []))
            for row in history
        }
        return render_template('team_clock.html', timestamp=timestamp, money=money,
                               local_input=local_input, pacific_candidates=pacific_candidates, **kwargs)

    def local_input(value):
        return datetime.fromtimestamp(value, PACIFIC).strftime('%Y-%m-%dT%H:%M:%S') if value is not None else ''

    def pacific_candidates(value):
        try:
            local = datetime.fromisoformat(value)
            if local.tzinfo is not None:
                return None
            return sorted({
                int(candidate.timestamp()) for candidate in
                (local.replace(tzinfo=PACIFIC, fold=0), local.replace(tzinfo=PACIFIC, fold=1))
                if datetime.fromtimestamp(candidate.timestamp(), PACIFIC).replace(tzinfo=None) == local
            })
        except (ValueError, OverflowError, OSError):
            return None

    def correction_time(field, original):
        candidates = pacific_candidates(request.form.get(field, ''))
        occurrence = request.form.get(f'{field}_occurrence', '')
        if not candidates or occurrence not in ('', 'first', 'second'):
            return None
        if len(candidates) == 1:
            return candidates[0]
        if occurrence:
            return candidates[occurrence == 'second']
        if original in candidates:
            return original
        return None

    def coverage_requests(member=None):
        query = """SELECT c.*, a.name AS original_name, b.name AS replacement_name,
            CASE WHEN c.status IN ('Offered','Accepted') AND c.starts<=? THEN 'Expired'
                ELSE c.status END AS display_status
            FROM team_shift_coverage c JOIN team_members a ON a.id=c.original
            JOIN team_members b ON b.id=c.replacement"""
        params = [int(time.time())]
        if member is not None:
            query += ' WHERE c.original=? OR c.replacement=?'
            params.extend((member, member))
        return db().execute(query + """ ORDER BY
            (display_status IN ('Offered','Accepted')) DESC, c.owner_seen ASC, c.id DESC""", params).fetchall()

    def coverage_notice(conn, shift, member, action, now):
        conn.execute("""INSERT INTO team_schedule_notices(scheduled_shift,member,action,role,starts,ends,created_at)
            VALUES (?,?,?,?,?,?,?)""",
            (shift['id'], member, action, shift['role'], shift['starts'], shift['ends'], now))

    def update_coverage(conn, action, employee=None, digest=None):
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            now = int(time.time())
            if employee is not None and not conn.execute("""SELECT 1 FROM team_sessions t
                JOIN team_members m ON m.id=t.member WHERE t.digest=? AND t.member=? AND t.kiosk=0
                AND t.expires>? AND t.completed_key IS NULL AND m.active=1""", (digest, employee, now)).fetchone():
                abort(403)

            if action == 'coverage-offer':
                shift = conn.execute("""SELECT * FROM team_scheduled_shifts WHERE id=? AND member=?
                    AND canceled=0 AND starts>?""", (request.form.get('scheduled_shift'), employee, now)).fetchone()
                if not shift or str(shift['version']) != request.form.get('version'):
                    return 'Choose an upcoming shift from your current schedule.'
                badge = re.fullmatch(r'(?:TB-)?([0-9]{1,12})', request.form.get('replacement', '').strip().upper())
                replacement = int(badge[1]) if badge else None
                if replacement == employee or not conn.execute(
                    'SELECT 1 FROM team_members WHERE id=? AND active=1', (replacement,)
                ).fetchone():
                    return 'Enter the employee ID of another active teammate.'
                if conn.execute("""SELECT 1 FROM team_shift_coverage WHERE shift=?
                    AND status IN ('Offered','Accepted')""", (shift['id'],)).fetchone():
                    return 'There is already a coverage request for this shift.'
                conn.execute("""INSERT INTO team_shift_coverage(shift,original,replacement,version,role,starts,ends,status)
                    VALUES (?,?,?,?,?,?,?,'Offered')""",
                    (shift['id'], employee, replacement, shift['version'], shift['role'], shift['starts'], shift['ends']))
                coverage_notice(conn, shift, replacement, 'coverage offered to you', now)
                return None

            offer = conn.execute('SELECT * FROM team_shift_coverage WHERE id=?',
                                 (request.form.get('coverage'),)).fetchone()
            if not offer or (employee is not None and employee != offer['replacement']):
                abort(404)
            if action == 'coverage-seen':
                conn.execute('UPDATE team_shift_coverage SET owner_seen=1 WHERE id=? AND status=?',
                             (offer['id'], request.form.get('status')))
                return None
            shift = conn.execute("""SELECT * FROM team_scheduled_shifts WHERE id=? AND version=? AND member=?
                AND canceled=0 AND starts>?""", (offer['shift'], offer['version'], offer['original'], now)).fetchone()
            allowed = ('Offered',) if employee is not None else ('Offered', 'Accepted')
            if not shift or offer['status'] not in allowed:
                return 'This coverage request is no longer open. Review the latest schedule.'
            status = {
                'coverage-accept': 'Accepted', 'coverage-decline': 'Declined',
                'coverage-approve': 'Approved', 'coverage-deny': 'Denied',
            }[action]
            if employee is None and offer['status'] != request.form.get('status'):
                return 'The teammate responded since you opened this request. Review their response first.'
            if status == 'Approved':
                replacement = offer['replacement']
                if not conn.execute('SELECT 1 FROM team_members WHERE id=? AND active=1', (replacement,)).fetchone():
                    return 'The teammate is no longer active. Choose another teammate.'
                if scheduled_overlap(conn, replacement, shift['starts'], shift['ends']):
                    return 'This teammate already has a shift during that time.'
                conn.execute('UPDATE team_scheduled_shifts SET member=?,version=version+1 WHERE id=?',
                             (replacement, shift['id']))
                audit(conn, replacement, f'Owner approved coverage for scheduled shift {shift["id"]}')
            conn.execute('UPDATE team_shift_coverage SET status=?,owner_seen=? WHERE id=?',
                         (status, int(employee is None), offer['id']))
            notice = 'coverage accepted, awaiting owner approval' if status == 'Accepted' else f'coverage {status.lower()}'
            coverage_notice(conn, shift, offer['original'], notice, now)
            if employee is None:
                coverage_notice(conn, shift, offer['replacement'], notice, now)
        return None

    def scheduled_overlap(conn, member, starts, ends, exclude_shift=0):
        return conn.execute("""SELECT role,starts,ends FROM team_scheduled_shifts
                            WHERE member=? AND canceled=0 AND id<>? AND starts<? AND ends>?
                            ORDER BY starts,id LIMIT 1""", (member, exclude_shift, ends, starts)).fetchone()

    def save_scheduled_shift(conn, action):
        now = int(time.time())
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            scheduled = None
            if action != 'schedule-add':
                scheduled = conn.execute('SELECT * FROM team_scheduled_shifts WHERE id=? AND canceled=0',
                                         (request.form.get('scheduled_shift', ''),)).fetchone()
                if not scheduled or str(scheduled['version']) != request.form.get('version'):
                    return 'This scheduled shift changed. Review the latest schedule before saving.'
            if action == 'schedule-cancel':
                member = scheduled['member']
                shift_id = scheduled['id']
                role, starts, ends = scheduled['role'], scheduled['starts'], scheduled['ends']
                conn.execute('UPDATE team_scheduled_shifts SET canceled=1,version=version+1 WHERE id=?', (shift_id,))
                notice = 'Canceled'
            else:
                employee = conn.execute('SELECT id FROM team_members WHERE id=? AND active=1', (
                    scheduled['member'] if scheduled else request.form.get('member', ''),
                )).fetchone()
                role = request.form.get('role')
                starts = correction_time('started', scheduled['starts'] if scheduled else None)
                ends = correction_time('ended', scheduled['ends'] if scheduled else None)
                if not employee or role not in ROLES or starts is None or ends is None or starts >= ends or ends <= now:
                    return 'Choose an active employee and role, then enter valid Pacific shift times with a future end.'
                member = employee['id']
                if scheduled and (role, starts, ends) == (scheduled['role'], scheduled['starts'], scheduled['ends']):
                    return None
                conflict = scheduled_overlap(conn, member, starts, ends, scheduled['id'] if scheduled else 0)
                if conflict:
                    return (f"This employee already has a {conflict['role']} shift from "
                            f"{timestamp(conflict['starts'])} to {timestamp(conflict['ends'])}. Choose non-overlapping times.")
                if scheduled:
                    shift_id = scheduled['id']
                    conn.execute("""UPDATE team_scheduled_shifts SET role=?,starts=?,ends=?,version=version+1
                        WHERE id=?""", (role, starts, ends, shift_id))
                    notice = 'Changed'
                else:
                    shift_id = conn.execute("""INSERT INTO team_scheduled_shifts(member,role,starts,ends)
                        VALUES (?,?,?,?)""", (member, role, starts, ends)).lastrowid
                    notice = 'Assigned'
            if scheduled:
                pending = conn.execute("""UPDATE team_shift_coverage SET status='Closed by schedule change',owner_seen=1
                    WHERE shift=? AND status IN ('Offered','Accepted') RETURNING replacement""", (shift_id,)).fetchone()
                if pending:
                    coverage_notice(conn, scheduled, pending['replacement'], 'coverage closed after a schedule change', now)
            conn.execute("""INSERT INTO team_schedule_notices(scheduled_shift,member,action,role,starts,ends,created_at)
                VALUES (?,?,?,?,?,?,?)""", (shift_id, member, notice, role, starts, ends, now))
            audit(conn, member, f'Owner {notice.lower()} scheduled shift {shift_id}')
            owner_update(conn, f'Shift {notice.lower()}', member=member, scheduled_shift=shift_id)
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
            audit(conn, shift['member'], f'{actor} corrected break: shift {shift["id"]} · '
                  f'{timestamp(start)} to {timestamp(end)} · {reason}')
            owner_update(conn, 'Break times corrected', member=shift['member'], shift=shift['id'])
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
            capture_schedule_snapshot(conn, shift, employee['id'], employee['role'], started)
            conn.execute('INSERT INTO team_manual_shifts VALUES (?,?,?)', (shift, now, reason))
            audit(conn, employee['id'], f'Owner recorded missed shift: shift {shift} · '
                  f'{timestamp(started)} to {timestamp(ended)} · {reason}')
            owner_update(conn, 'Missed shift recorded', member=employee['id'], shift=shift)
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
            capture_schedule_snapshot(conn, shift['id'], target['id'], shift['role'], shift['started'])
            audit(conn, shift['member'], f'Owner reassigned shift {shift["id"]} to TB-{target["id"]:04d} · {reason}')
            audit(conn, target['id'], f'Owner reassigned shift {shift["id"]} from TB-{shift["member"]:04d} · {reason}')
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
                return 'Enter valid Pacific clock times in order.'
            if started == shift['started'] and ended == shift['ended']:
                return 'Change at least one clock time.'
            if conn.execute("""SELECT 1 FROM team_breaks WHERE shift=?
                            AND (started<? OR ended>? OR ended IS NULL)""", (shift_id, started, ended)).fetchone():
                return 'The corrected times must contain every completed break. Resolve open breaks first.'
            if conn.execute("""SELECT 1 FROM team_shifts WHERE member=? AND id<>?
                            AND started<? AND (ended IS NULL OR ended>?)""",
                            (shift['member'], shift_id, ended, started)).fetchone():
                return 'These times overlap another shift for this employee.'
            actor = 'Owner' if manager is None else f'Manager TB-{manager["id"]:04d}'
            conn.execute("""INSERT INTO team_time_history
                         (shift,at,previous_start,previous_end,corrected_start,corrected_end,reason,actor)
                         VALUES (?,?,?,?,?,?,?,?)""",
                         (shift_id, now, shift['started'], shift['ended'], started, ended, reason, actor))
            conn.execute('UPDATE team_shifts SET started=?, ended=? WHERE id=?', (started, ended, shift_id))
            audit(conn, shift['member'], f'{actor} corrected clock times: shift {shift_id} · '
                  f'{timestamp(started)} to {timestamp(ended)} · {reason}')
            owner_update(conn, 'Timecard corrected', member=shift['member'], shift=shift_id)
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

    def owner_update(conn, message, *, member=None, shift=None, scheduled_shift=None, incident=False):
        now = int(time.time())
        key = f'{message}:{member or 0}:{now // 3600}' if incident else None
        conn.execute("""INSERT INTO team_owner_updates(at,message,member,shift,scheduled_shift,incident_key)
                     VALUES (?,?,?,?,?,?) ON CONFLICT(incident_key) DO UPDATE SET at=excluded.at""",
                     (now, message, member, shift, scheduled_shift, key))

    @team.post('/team-clock/reader-unavailable')
    def reader_unavailable():
        conn = db()
        with conn:
            owner_update(conn, 'NFC reader unavailable', incident=True)
        return '', 204

    @team.get('/owner/team/qr/<int:member_id>.png')
    def owner_qr_badge(member_id):
        require_owner()
        if not session.get('staff'):
            abort(403)
        row = db().execute("""SELECT qr_token FROM team_badges WHERE member=? AND kind='QR' AND status='Active'""",
                           (member_id,)).fetchone()
        if not row or not row['qr_token']:
            abort(404)
        import qrcode
        picture = io.BytesIO()
        qrcode.make(row['qr_token']).save(picture, format='PNG')
        picture.seek(0)
        response = send_file(picture, mimetype='image/png', download_name=f'trunks-employee-{member_id}-qr.png',
                             as_attachment=True, max_age=0)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response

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
            shift = conn.execute("SELECT * FROM team_shifts WHERE id=? AND role IN ('Bartender','Barback')",
                                 (request.form.get('shift', ''),)).fetchone()
            if not shift:
                abort(404)
            now = int(time.time())
            if action == 'allow-tip-exception':
                if shift['role'] != 'Bartender' or shift['ended'] is not None:
                    return 'Only open bartender shifts can receive an exception.'
                changed = conn.execute('INSERT OR IGNORE INTO team_tip_exceptions VALUES (?,?,?,NULL)',
                                       (shift['id'], reason, now)).rowcount
            else:
                total = parse_tips(request.form.get('total', '').strip())
                if shift['ended'] is None or total is None:
                    return 'Enter a valid reported amount for a completed shift.'
                changed = conn.execute('UPDATE team_shifts SET tips=?, barback=NULL WHERE id=? AND tips IS NULL',
                                       (total, shift['id'])).rowcount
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
            detail = f' · {money(total)} · {reason}' if action in ('correct-tip', 'resubmit-tip') else (
                f' · {reason}' if action == 'request-tip-correction' else '')
            audit(conn, shift['member'], f'{actor} {action}: shift {shift_id}{detail}')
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
        can_approve, can_correct = False, False
        error = None
        if request.method == 'POST':
            abort(403)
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

    def pin_tag(pin):
        return hmac.digest(app.secret_key.encode(), b'team-clock:pin:' + pin.encode(), 'sha256')

    def register_personal_pin(conn, member_id, pin, verifier):
        tag = pin_tag(pin)
        previous = conn.execute('SELECT member FROM team_pin_lookup WHERE tag=?', (tag,)).fetchone()
        if previous and previous['member'] != member_id:
            return False
        # Salted PINs on older installations have no lookup entry until their first verified sign-in.
        verifiers = conn.execute("""SELECT pin FROM team_members WHERE id<>?
            UNION SELECT verifier FROM team_retired_legacy_pins""", (member_id,))
        if any(check_password_hash(row['pin'], pin) for row in verifiers):
            return False
        conn.execute('INSERT OR REPLACE INTO team_pin_lookup VALUES (?,?,?)', (tag, member_id, verifier))
        return True

    class PinUnavailable(Exception):
        pass

    @team.errorhandler(PinUnavailable)
    def unavailable_pin(_error):
        return page(error='Choose a different personal PIN and try again.',
                    setup=request.endpoint == 'team.setup', pin_return=request.path), 400

    def set_personal_pin(conn, member_id, pin):
        verifier = generate_password_hash(pin)
        if not register_personal_pin(conn, member_id, pin, verifier):
            raise PinUnavailable()
        conn.execute('UPDATE team_members SET pin=? WHERE id=?', (verifier, member_id))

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
                        set_personal_pin(conn, invite['member'], pin)
                        conn.execute('DELETE FROM team_invitations WHERE member=?', (invite['member'],))
                        audit(conn, invite['member'], 'Employee completed account setup')
                        return page(setup_complete=f"TB-{invite['member']:04d}")
            error = error or 'This setup code is invalid, expired, or already used.'
        return page(setup=True, error=error)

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
        if request.method == 'GET' and token and not login:
            session.pop('team_session', None)
            error = 'Your session ended. Sign in again to use Team Clock.'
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
            session.pop('team_punch_confirmation', None)
            session['csrf'] = secrets.token_urlsafe(24)
            session['team_saved'] = timestamp(now)
            session['team_punch_label'] = 'Signed out'
            return redirect(destination, 303)
        if action == 'login' and not member:
            for flash in ('team_punch_confirmation', 'team_saved', 'team_punch_label'):
                session.pop(flash, None)
            credential = request.form.get('credential', '').strip()
            pin = request.form.get('pin', '')
            client = request.remote_addr or 'unknown'
            if not consume_pin_attempt(conn, client, now):
                return page(error='Too many attempts. Try again shortly.', kiosk=kiosk, station=station), 429
            manual = re.fullmatch(r'TB-([0-9]{1,12})', credential.upper())
            eligible_badge = credential and not manual and (
                not credential.startswith('DEMO-NFC-') or app.config.get('OWNER_DEMO'))
            registered_badge = conn.execute('SELECT * FROM team_badges WHERE digest=?',
                                            (badge_digest(credential),)).fetchone() if eligible_badge else None
            badge = registered_badge if registered_badge and registered_badge['status'] == 'Active' else None
            candidate = conn.execute('SELECT * FROM team_members WHERE id=? AND active=1',
                                     (int(manual[1]) if manual else badge['member'] if badge else None,)).fetchone()
            pin_only = not credential
            if pin_only and re.fullmatch(r'[0-9]{6,12}', pin):
                candidate = conn.execute("""SELECT m.* FROM team_pin_lookup p JOIN team_members m
                    ON m.id=p.member AND m.pin=p.verifier WHERE p.tag=? AND m.active=1""", (pin_tag(pin),)).fetchone()
            badge_only = bool(badge and not pin)
            if candidate and (badge_only or (len(pin) <= 72 and check_password_hash(candidate['pin'], pin))):
                token = secrets.token_urlsafe(32)
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    current = conn.execute('SELECT active,pin FROM team_members WHERE id=?',
                                           (candidate['id'],)).fetchone()
                    if not current['active'] or current['pin'] != candidate['pin']:
                        abort(403)
                    if not pin_only and pin and not conn.execute(
                            'SELECT 1 FROM team_pin_lookup WHERE member=? AND verifier=? AND tag=?',
                            (candidate['id'], candidate['pin'], pin_tag(pin))).fetchone():
                        if not register_personal_pin(conn, candidate['id'], pin, candidate['pin']):
                            session['team_pin_notice'] = True
                    if badge and not conn.execute(
                            "UPDATE team_badges SET last_used=? WHERE id=? AND status='Active'",
                            (now, badge['id'])).rowcount:
                        abort(403)
                    conn.execute('DELETE FROM team_sessions WHERE expires<=? OR digest=?', (now, digest))
                    conn.execute("""INSERT INTO team_sessions(digest,member,expires,kiosk,identification,station,badge,created_at)
                                 VALUES (?,?,?,?,?,?,?,?)""",
                                 (hashlib.sha256(token.encode()).hexdigest(), candidate['id'], now + 180, kiosk,
                                  {'NFC': 'NFC badge', 'QR': 'QR badge', 'Legacy': 'Legacy badge'}[badge['kind']]
                                  if badge else ('Personal PIN' if pin_only else 'Employee ID'), station, badge['id'] if badge else None, now))
                    conn.execute("""UPDATE team_attempts SET attempts=MAX(attempts-1,0)
                                 WHERE client=? AND window=?""", (client, now // 900))
                session['team_session'] = token
                session['csrf'] = secrets.token_urlsafe(24)
                return redirect(destination, 303)
            if not credential or pin:
                error = 'Check your PIN. Try again or ask the owner for help.'
            elif registered_badge and registered_badge['status'] == 'Disabled':
                error = 'Badge disabled. Use your personal PIN or ask the owner for help.'
            elif request.form.get('credential_kind') == 'QR':
                error = 'QR code not recognized. Use another sign-in option or ask the owner to issue a badge.'
            else:
                error = 'Card not recognized. Use another sign-in option or ask the owner to register it.'
            if credential and not pin and not manual:
                with conn:
                    if registered_badge and registered_badge['status'] == 'Disabled':
                        owner_update(conn, 'Disabled badge scanned', member=registered_badge['member'], incident=True)
                    elif not registered_badge:
                        owner_update(conn, 'Unknown badge scanned', incident=True)
        elif action in ('coverage-offer', 'coverage-accept', 'coverage-decline'):
            if not member or kiosk:
                abort(403)
            error = update_coverage(conn, action, member['id'], digest)
            if not error:
                return redirect(url_for('team.clock', _anchor='shift-coverage'), 303)
        elif action == 'read-schedule-notice':
            if not member or kiosk:
                abort(403)
            with conn:
                if not conn.execute("""UPDATE team_schedule_notices SET read_at=COALESCE(read_at,?)
                    WHERE id=? AND member=? AND EXISTS (
                        SELECT 1 FROM team_sessions t JOIN team_members m ON m.id=t.member
                        WHERE t.digest=? AND t.member=team_schedule_notices.member AND t.kiosk=0
                        AND t.expires>? AND t.completed_key IS NULL AND m.active=1)""",
                        (now, request.form.get('notice', ''), member['id'], digest, now)).rowcount:
                    abort(404)
            return redirect(url_for('team.clock', _anchor='my-schedule'), 303)
        elif action == 'change-pin':
            abort(404)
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
            fields = ('action', 'shift', 'tips', 'card_tips', 'cash_tips', 'use_exception')
            values = tuple(request.form.get(field, '') for field in fields)
            fingerprint = hashlib.sha256(repr(values).encode()).hexdigest()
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
                    session['team_punch_confirmation'] = json.loads(receipt['confirmation']) if receipt['confirmation'] else None
                    return {'saved': True, 'destination': destination} if wants_json else redirect(destination, 303)
                if current['completed_key'] is not None:
                    abort(403)
                shift = next((row for row in records(member['id']) if row['ended'] is None), None)
                expected = str(shift['id']) if shift else ''
                use_exception = False
                if action not in ('in', 'break', 'resume', 'out') or request.form.get('shift', '') != expected:
                    error = 'This shift changed. Review its current status.'
                elif action == 'in' and not shift:
                    shift_id = conn.execute("""INSERT INTO team_shifts(member,role,started,identification,station,employee_name)
                                            VALUES (?,?,?,?,?,?)""",
                                            (member['id'], active['role'], now, current['identification'],
                                             current['station'], active['name'])).lastrowid
                    capture_schedule_snapshot(conn, shift_id, member['id'], active['role'], now)
                elif action == 'break' and shift and not shift['on_break']:
                    conn.execute('INSERT INTO team_breaks(shift,started) VALUES (?,?)', (shift['id'], now))
                elif action == 'resume' and shift and shift['on_break']:
                    conn.execute('UPDATE team_breaks SET ended=? WHERE shift=? AND ended IS NULL', (now, shift['id']))
                elif action == 'out' and shift and not shift['on_break']:
                    total = request.form.get('tips', '').strip()
                    tips = None
                    pos_tips = cash_tips = None
                    if shift['role'] in ('Bartender', 'Barback'):
                        requested_exception = request.form.get('use_exception') == 'yes'
                        pos_value = request.form.get('card_tips', '').strip()
                        cash_value = request.form.get('cash_tips', '').strip()
                        use_exception = (not any((total, pos_value, cash_value)) and requested_exception
                                         and shift['exception_reason'] and shift['exception_used'] is None)
                        if any(request.form.get(field, '').strip() for field in
                               ('digital_tips', 'tip_adjustment', 'tip_notes')):
                            error = 'This clock-out form is out of date. Refresh the page and enter the requested amounts.'
                        elif requested_exception and any((total, pos_value, cash_value)):
                            error = 'Enter reported amounts or select the exception. Leave amounts blank when using the exception.'
                        elif shift['role'] == 'Bartender':
                            pos_tips, cash_tips = parse_tips(pos_value), parse_tips(cash_value)
                            if total or (not use_exception and (pos_tips is None or cash_tips is None)):
                                error = 'Enter POS tips and cash tips separately, including 0 if there were none.'
                            elif not use_exception:
                                tips = pos_tips + cash_tips
                        else:
                            tips = parse_tips(total)
                            if pos_value or cash_value or (tips is None and not use_exception):
                                error = 'Enter your reported barback earnings, including 0 if there were none.'
                    if not error:
                        conn.execute('UPDATE team_shifts SET ended=?, tips=?, barback=? WHERE id=?',
                                     (now, tips, None, shift['id']))
                        if shift['role'] == 'Bartender' and not use_exception:
                            conn.execute('INSERT OR REPLACE INTO team_tip_details(shift,cash,card,digital,notes) VALUES (?,?,?,NULL,?)',
                                         (shift['id'], cash_tips, pos_tips, ''))
                        if use_exception:
                            conn.execute('UPDATE team_tip_exceptions SET used_at=? WHERE shift=?', (now, shift['id']))
                            audit(conn, member['id'], f'Used approved tip exception: shift {shift["id"]}')
                            owner_update(conn, 'Clocked out without an earnings report', member=member['id'], shift=shift['id'])
                        elif shift['role'] in ('Bartender', 'Barback'):
                            label = 'Tip report submitted' if shift['role'] == 'Bartender' else 'Barback earnings submitted'
                            owner_update(conn, label, member=member['id'], shift=shift['id'])
                else:
                    error = 'That action is unavailable for your current shift.'
                if not error:
                    audit(conn, member['id'], action)
                    confirmation = punch_confirmation(action, active['name'], shift['role'] if shift else active['role'], use_exception)
                    if key:
                        conn.execute('''INSERT INTO team_clock_receipts(member,key,fingerprint,saved_at,confirmation)
                                        VALUES (?,?,?,?,?)''', (member['id'], key, fingerprint, now, json.dumps(confirmation)))
                    conn.execute('UPDATE team_sessions SET expires=?, completed_key=? WHERE digest=?',
                                 (now + 180, key if kiosk else None, digest))
            if not error:
                session['team_saved'] = timestamp(now)
                session['team_punch_confirmation'] = confirmation
                return {'saved': True, 'destination': destination} if wants_json else redirect(destination, 303)
            if wants_json:
                return {'error': error}, 422
        export_csv = request.method == 'GET' and request.args.get('format') == 'csv'
        if export_csv:
            if not member or kiosk:
                abort(403)
            # Keep the punches and their revision history in one read snapshot.
            conn.execute('BEGIN')
        history = records(member['id']) if member else []
        selected = request.args.get('record')
        if selected is not None:
            if not member or kiosk:
                abort(403)
            history = [row for row in history if str(row['id']) == selected]
            if not history:
                abort(404)
        if export_csv:
            return employee_csv(member, history, selected)
        return page(member=member, history=history, error=error, saved=session.pop('team_saved', None), punch_label=session.pop('team_punch_label', None),
                    punch_confirmation=session.pop('team_punch_confirmation', None),
                    pin_setup_needed=session.pop('team_pin_notice', False),
                    kiosk=kiosk, station=station, clock_destination=destination,
                    draft_scope=digest if member else '',
                    session_seconds=max(0, login['expires'] - now) if login and member else 0,
                    selected_record=selected,
                    clock_snapshot=now,
                    time_changes=time_changes(member['id']) if member else {},
                    changes=tip_changes(member['id']) if member else {},
                    shift=next((row for row in history if row['ended'] is None), None) if not selected else None,
                    submission_keys={action: secrets.token_urlsafe(24) for action in ('in','break','resume','out')}), status_code

    @team.get('/owner/team/card/<int:member_id>')
    def printable_card(member_id):
        require_owner()
        if not session.get('staff'):
            abort(403)
        abort(404)

    @team.get('/owner/team/card/<int:member_id>.png')
    def card_image(member_id):
        require_owner()
        if not session.get('staff'):
            abort(403)
        abort(404)

    @team.route('/owner/team', methods=['GET', 'POST'])
    def owner():
        require_owner()
        if not session.get('staff'):
            return redirect('/staff')
        conn = db()
        error = None
        employee_pin_error = False
        invitation = None
        invite_name = None
        filters, first, last = report_filters()
        team_shift = request.args.get('team_shift')
        if request.method == 'POST':
            action = request.form.get('action')
            if action == 'clear-owner-updates':
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    conn.execute('DELETE FROM team_owner_updates')
                session['owner_team_notice'] = 'Recent team updates cleared. Audit history is still available.'
                return redirect(url_for('team.owner', _anchor='team-updates'), 303)
            elif action == 'add' and request.files.get('photo'):
                return 'Employee photos are no longer supported.', 400
            if action in ('manager-policy', 'split-barback', 'allocate-barback', 'tip-policy',
                          'barback-visibility', 'card', 'revoke', 'lost', 'enable-badge'):
                abort(404)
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
            elif action in ('issue-qr', 'register-nfc', 'disable-credential'):
                member_id = request.form.get('member', '')
                if not member_id.isdigit():
                    abort(400)
                member_id = int(member_id)
                employee = conn.execute('SELECT id,active FROM team_members WHERE id=?', (member_id,)).fetchone()
                if not employee or not employee['active']:
                    abort(404)
                kind = 'QR' if action == 'issue-qr' else 'NFC' if action == 'register-nfc' else request.form.get('kind')
                if kind not in ('QR', 'NFC'):
                    abort(400)
                credential = secrets.token_urlsafe(32) if kind == 'QR' and action == 'issue-qr' else request.form.get('credential', '').strip()
                demo_badge = app.config.get('OWNER_DEMO') and credential in DEMO_NFC_BADGES
                if action == 'register-nfc' and not demo_badge and not re.fullmatch(r'ACR122U-[0-9A-F]{8,20}', credential):
                    error = 'Tap a card on the Mac reader before saving.'
                else:
                    with conn:
                        conn.execute('BEGIN IMMEDIATE')
                        existing = conn.execute("SELECT id FROM team_badges WHERE digest=? AND member<>?",
                                                (badge_digest(credential), member_id)).fetchone() if credential else None
                        if existing:
                            error = 'This card is already assigned. Use another card.'
                        else:
                            now_badge = int(time.time())
                            retired = conn.execute("""UPDATE team_badges SET status='Disabled',retired=?
                                WHERE member=? AND kind=? AND status='Active' RETURNING id""",
                                (now_badge, member_id, kind)).fetchall()
                            conn.executemany('DELETE FROM team_sessions WHERE badge=?',
                                             ((row['id'],) for row in retired))
                            conn.executemany('INSERT INTO team_badge_events(badge,at,status,note) VALUES (?,?,?,?)',
                                ((row['id'], now_badge, 'Disabled', 'Owner replaced or disabled credential') for row in retired))
                            if action != 'disable-credential':
                                conn.execute("""INSERT INTO team_badges(member,kind,digest,qr_token,issued,status)
                                    VALUES (?,?,?,?,?,'Active')
                                    ON CONFLICT(digest) DO UPDATE SET status='Active',retired=NULL,issued=excluded.issued""",
                                    (member_id, kind, badge_digest(credential), credential if kind == 'QR' else None, now_badge))
                            audit(conn, member_id, f'Owner {"disabled" if action == "disable-credential" else "replaced" if retired else "issued"} {kind} credential')
                            verb = 'disabled' if action == 'disable-credential' else 'replaced' if retired else 'assigned'
                            if action != 'disable-credential' or retired:
                                owner_update(conn, f'{kind} badge {verb}', member=member_id)
                    if not error:
                        session['owner_team_notice'] = (
                            'Badge disabled. The employee can still sign in with their personal PIN.'
                            if action == 'disable-credential' else
                            'Replacement saved. Only the saved badge can sign in. The personal PIN is unchanged.'
                            if retired else
                            'QR badge issued. Download it from the employee’s sign-in options.'
                            if kind == 'QR' else 'Card saved. The employee can now tap it to sign in.')
                        return redirect(url_for('team.owner', _anchor=f'employee-{member_id}'), 303)
            elif action in ('coverage-approve', 'coverage-deny', 'coverage-seen'):
                error = update_coverage(conn, action)
                if not error:
                    return redirect(url_for('team.owner', _anchor='owner-coverage'), 303)
            elif action in ('schedule-add', 'schedule-edit', 'schedule-cancel'):
                error = save_scheduled_shift(conn, action)
                if not error:
                    session['owner_team_notice'] = 'Schedule updated. The employee can see the update in Team Clock.'
                    return redirect(url_for('team.owner', _anchor='team-schedule'), 303)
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
                    owner_update(conn, 'Personal PIN reset', member=member)
            elif action == 'activate':
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    employee = conn.execute('SELECT id,name FROM team_members WHERE id=? AND active=0',
                                            (request.form.get('member', ''),)).fetchone()
                    if not employee:
                        abort(404)
                    member = employee['id']
                    conn.execute('UPDATE team_members SET active=1,deactivated_at=NULL,pin=? WHERE id=?',
                                 (generate_password_hash(secrets.token_urlsafe(32)), member))
                    conn.execute('DELETE FROM team_sessions WHERE member=?', (member,))
                    invitation = issue_setup_code(conn, member)
                    invite_name = employee['name']
                    audit(conn, member, 'Owner reactivated employee and issued PIN setup code')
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
                try:
                    with conn:
                        verifier = generate_password_hash(pin or secrets.token_urlsafe(32))
                        member = conn.execute('INSERT INTO team_members(name,role,pin,created_at) VALUES (?,?,?,?)',
                                              (name, role, verifier, int(time.time()))).lastrowid
                        if pin and not register_personal_pin(conn, member, pin, verifier):
                            raise PinUnavailable()
                        if any(contact):
                            conn.execute('INSERT INTO team_member_profiles(member,email,phone,hire_date) VALUES (?,?,?,?)',
                                         (member, *contact))
                        if not pin:
                            invitation = issue_setup_code(conn, member)
                            invite_name = name
                        audit(conn, member, 'Employee added by owner')
                        owner_update(conn, 'Employee added', member=member)
                except PinUnavailable:
                    employee_pin_error = True
                    error = 'Choose a different personal PIN and try again.'
            elif action == 'disable' and request.form.get('member', '').isdigit():
                member = int(request.form['member'][:12])
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    employee = conn.execute('SELECT active FROM team_members WHERE id=?', (member,)).fetchone()
                    if not employee or not employee['active']:
                        abort(404)
                    now = int(time.time())
                    conn.execute('UPDATE team_members SET active=0,deactivated_at=? WHERE id=?', (now, member))
                    conn.execute('DELETE FROM team_sessions WHERE member=?', (member,))
                    conn.execute('DELETE FROM team_invitations WHERE member=?', (member,))
                    retired = conn.execute("""UPDATE team_badges SET status='Disabled',retired=?
                                             WHERE member=? AND status='Active' RETURNING id""",
                                           (now, member)).fetchall()
                    conn.executemany('INSERT INTO team_badge_events(badge,at,status,note) VALUES (?,?,?,?)',
                                     ((row['id'], now, 'Disabled', 'Employee deactivated') for row in retired))
                    audit(conn, member, 'Owner deactivated employee')
            else:
                error = 'Enter a name, role and a personal PIN of 6–12 digits.'
            if not error and not invitation:
                if action in ('correct-time', 'correct-break', 'record-missed-shift'):
                    session['owner_team_notice'] = 'Correction saved. The change and reason are recorded in Audit history.'
                elif action == 'add':
                    session['owner_team_notice'] = 'Employee added. They can sign in with their personal PIN.'
                elif action in ('edit-employee', 'disable', 'reassign-time', 'resolve-correction',
                                'record-missing-tip', 'allow-tip-exception', 'add-tip-note', 'correct-tip',
                                'request-tip-correction'):
                    session['owner_team_notice'] = {
                        'edit-employee': 'Employee profile saved.',
                        'disable': 'Employee deactivated. Their timecards stay on file.',
                        'reassign-time': 'Timecard reassigned. The change is recorded in Audit history.',
                        'resolve-correction': 'Correction request resolved.',
                        'record-missing-tip': 'Reported earnings saved for review.',
                        'allow-tip-exception': 'Clock-out exception approved.',
                        'add-tip-note': 'Review note saved.',
                        'correct-tip': 'Earnings correction saved for review.',
                        'request-tip-correction': 'Report marked as needing correction.',
                    }[action]
                if 'shift' in filters:
                    return redirect(url_for('team.owner', shift=filters['shift'], _anchor='team-reports'), 303)
                report_page = request.args.get('report_page', type=int)
                if filters or team_shift or report_page:
                    return redirect(url_for('team.owner', team_shift=team_shift, report_page=report_page,
                                            _anchor='team-reports', **filters), 303)
                return redirect(url_for('team.owner'), 303)
        export_csv = request.args.get('format') == 'csv' and not employee_pin_error
        if export_csv:
            # A correction can land between reads. Capture all report data before releasing the snapshot.
            conn.execute('BEGIN')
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
        if export_csv:
            snapshots = schedule_snapshots(conn)
            schedules = conn.execute('SELECT member,role,starts,ends FROM team_scheduled_shifts ORDER BY starts').fetchall()
            break_changes = {}
            for change in conn.execute('SELECT * FROM team_break_history ORDER BY at,id'):
                break_changes.setdefault(change['shift'], []).append(change)
            conn.commit()
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(['Bar', 'Address', 'Employee ID', 'Employee', 'Role', 'Pacific work date',
                             'Scheduled start', 'Scheduled end', 'Clock in', 'Clock out',
                             'Break minutes', 'Hours', 'Reported bartender tips', 'Reported POS tips',
                             'Reported cash tips', 'Reported barback earnings',
                             'Earnings report status',
                             'Review status', 'Correction history', 'Employee timestamp', 'Owner timestamp',
                             'Clock-in identification', 'Clock-in station', 'Shift status',
                             'Timecard review', 'Timecard reviewed at', 'Approved by'])
            for row in history:
                work_date = datetime.fromtimestamp(row['started'], PACIFIC).date()
                scheduled = snapshots.get(row['id']) or schedule_for_record(schedules, row)
                correction_history = [
                    f"Clock: {timestamp(item['corrected_start'])} to {timestamp(item['corrected_end'])}; "
                    f"{item['reason']} ({item['actor']}, {timestamp(item['at'])})"
                    for item in corrections.get(row['id'], [])
                ] + [
                    f"Earnings: {money(item['total'])}; {item['reason']} ({item['actor']}, {timestamp(item['at'])})"
                    for item in tips.get(row['id'], [])
                    if item['status'] == 'Submitted' and item['reason']
                ] + [
                    f"Break: {timestamp(item['corrected_start'])} to {timestamp(item['corrected_end'])}; "
                    f"{item['reason']} ({item['actor']}, {timestamp(item['at'])})"
                    for item in break_changes.get(row['id'], [])
                ]
                if row['manual_recorded_at'] is not None:
                    correction_history.append(f"Owner recorded missed shift: {row['manual_reason']} "
                                              f"({timestamp(row['manual_recorded_at'])})")
                if row['late_tip_at'] is not None:
                    correction_history.append(f"Owner entered missing earnings: {money(row['tips'])}; "
                                              f"{row['late_tip_reason']} ({timestamp(row['late_tip_at'])})")
                owner_at = latest_owner_action(row, corrections.get(row['id'], []),
                                               tips.get(row['id'], []), break_changes.get(row['id'], []))
                writer.writerow(['Trunks Bar', '8809 Santa Monica Blvd, West Hollywood, CA 90069',
                                 f"TB-{row['member']:04d}", csv_text(row['name']), row['role'],
                                 work_date.strftime('%b %d, %Y'),
                                 timestamp(scheduled['starts']) if scheduled else '',
                                 timestamp(scheduled['ends']) if scheduled else '',
                                 timestamp(row['started']), timestamp(row['ended']) if row['ended'] else '',
                                 row['breaks'] // 60,
                                 round((row['ended'] - row['started'] - row['breaks']) / 3600, 2) if row['ended'] else '',
                                 money(row['tips']) if row['role'] == 'Bartender' and row['tips'] is not None else '',
                                 money(row['card_tips']) if row['role'] == 'Bartender' and row['card_tips'] is not None else '',
                                 money(row['cash_tips']) if row['role'] == 'Bartender' and row['cash_tips'] is not None else '',
                                 money(row['tips']) if row['role'] == 'Barback' and row['tips'] is not None else '',
                                 ('Reviewed' if row['tip_status'] == 'Owner reviewed' else row['tip_status'])
                                 if row['role'] in ('Bartender', 'Barback') and row['ended'] else '',
                                 ('Reviewed' if row['timecard_reviewed'] is not None else 'Needs review')
                                 if row['ended'] else 'In progress',
                                 csv_text('; '.join(correction_history)),
                                 timestamp(row['created_at']),
                                 timestamp(owner_at) if owner_at is not None else '',
                                 row['identification'], csv_text(row['station']),
                                 'Completed' if row['ended'] else 'On break' if row['on_break'] else 'Clocked in',
                                 'Reviewed' if row['timecard_reviewed'] is not None else 'Awaiting review' if row['ended'] else '',
                                 timestamp(row['timecard_reviewed']) if row['timecard_reviewed'] is not None else '',
                                 (row['tip_approver'] or '') if row['tip_status'] in ('Approved', 'Locked') else ''])
            return output.getvalue(), 200, {'Content-Type': 'text/csv; charset=utf-8',
                                            'Content-Disposition': 'attachment; filename=trunks-shifts.csv'}
        now = int(time.time())
        summary_date = datetime.fromtimestamp(now, PACIFIC).date()
        employee_draft = {}
        if error and request.form.get('action') == 'add':
            employee_draft = {field: request.form.get(field, '')[:limit] for field, limit in
                              (('name', 100), ('role', 20), ('email', 254), ('phone', 40), ('hire_date', 10))}
        return page(owner=True, history=history, roles=ROLES, error=error, invitation=invitation, changes=tips,
                    employee_draft=employee_draft, employee_pin_error=employee_pin_error,
                    invite_name=invite_name, owner_notice=session.pop('owner_team_notice', None),
                    closing=closing_summary(all_shifts, summary_date, now),
                    time_changes=corrections, filters=filters,
                    report_presets=report_presets(now, filters),
                    csv_url=url_for('team.owner', format='csv', team_shift=team_shift, **filters),
                    team_window=team_window,
                    period_start=first.strftime('%b %d, %Y') if 'from' in filters else None,
                    period_end=last.strftime('%b %d, %Y') if 'through' in filters else None,
                    badges={row['member']: row for row in conn.execute("""SELECT member,
                        MAX(CASE WHEN kind='NFC' AND status='Active' THEN 1 ELSE 0 END) AS nfc,
                        MAX(CASE WHEN kind='QR' AND status='Active' THEN 1 ELSE 0 END) AS qr,
                        MAX(CASE WHEN kind='NFC' AND status='Disabled' THEN 1 ELSE 0 END) AS nfc_disabled,
                        MAX(CASE WHEN kind='QR' AND status='Disabled' THEN 1 ELSE 0 END) AS qr_disabled
                        FROM team_badges GROUP BY member""")},
                    employees=conn.execute("""SELECT m.*,p.email,p.phone,p.hire_date,COALESCE(p.revision,0) AS profile_version
                                            FROM team_members m LEFT JOIN team_member_profiles p ON p.member=m.id
                                            ORDER BY m.name""").fetchall()), 400 if employee_pin_error else 200

    app.register_blueprint(team)

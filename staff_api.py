"""Private JSON routes for the PostgreSQL staff backend."""

import json
import re
import secrets
import hashlib
import hmac
import os
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from flask import Blueprint, Response, current_app, g, jsonify, render_template, request
from psycopg import Error as DatabaseError
from psycopg.errors import UniqueViolation

from staff_auth import OWNER_PIN, OWNER_SESSION, OwnerAuthRateLimited, OwnerAuthUnavailable
from staff_repository import (
    ClockInSessionStale, CoverageOfferChanged, CoverageOfferUnavailable, DemoBadgeDisabled,
    EarningsReportUnconfirmed, EmployeeAccessChanged, GroupInquiryConflict,
    GroupInquiryRateLimited, NfcBadgeAlreadyAssigned,
    NfcBadgeDisabled, NfcBadgeRateLimited, SETUP_ALPHABET,
)
from staff_reports import (
    PACIFIC, list_weekly_archives, list_weekly_export_jobs, previous_week, read_weekly_archive,
    report_filename, retry_weekly_csv, timecards_csv, WeeklyExportBusy,
)
from website_content import (SECTIONS, current_event_occurrence, default_website_content, event_scene,
                             validate_group_inquiry, validate_website_content)


def json_log(request_id, endpoint, status):
    return json.dumps({
        "event": "staff_request_failed", "request_id": request_id,
        "endpoint": endpoint, "status": status,
    })


def public_event_nonce():
    if not hasattr(g, 'script_nonce'):
        g.script_nonce = secrets.token_urlsafe(24)
    return g.script_nonce


def owner_bearer():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return token if scheme == "Bearer" and OWNER_SESSION.fullmatch(token) else None


def parse_shift_time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is not None:
        return parsed
    pacific = ZoneInfo("America/Los_Angeles")
    candidates = {
        candidate.astimezone(timezone.utc)
        for fold in (0, 1)
        if (candidate := parsed.replace(tzinfo=pacific, fold=fold))
        .astimezone(timezone.utc).astimezone(pacific).replace(tzinfo=None) == parsed
    }
    if len(candidates) != 1:
        raise ValueError("Pacific time is ambiguous or does not exist.")
    return candidates.pop()


def staff_api(owner_auth, repository, *, enable_simulation=False, weekly_archive_dir=None,
              owner_pin_only=False, public_owner_id=None):
    api = Blueprint("supabase_staff", __name__, url_prefix="/api/staff")

    @api.before_request
    def identify_request():
        g.staff_request_id = str(uuid4())

    @api.after_request
    def private_response(response):
        public_event = request.endpoint == 'supabase_staff.public_event_page' and response.status_code == 200
        response.headers['Cache-Control'] = 'public, max-age=60' if public_event else 'private, no-store'
        if not public_event:
            response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        request_id = getattr(g, "staff_request_id", None)
        if request_id is not None:
            response.headers["X-Request-ID"] = request_id
            if response.status_code >= 500:
                current_app.logger.warning(
                    json_log(request_id, request.endpoint, response.status_code)
                )
        return response

    @api.get("/team/clock")
    def team_clock_page():
        return render_template("supabase_clock.html", enable_simulation=enable_simulation)

    @api.get('/public/website/<section>')
    def public_website_section(section):
        if section not in SECTIONS:
            return jsonify(error='Unknown website section.'), 404
        if public_owner_id is None:
            return jsonify(error='Website content unavailable.'), 503
        try:
            row = repository.published_website_section(public_owner_id, section)
        except DatabaseError:
            return jsonify(error='Website content unavailable.'), 503
        if row is None:
            return jsonify(section=section, version=0, content={})
        content = row[0]
        if section == 'events':
            content = {'items': [{**current_event_occurrence(item), 'scene': event_scene(item)}
                                 for item in content['items']]}
        return jsonify(section=section, version=row[1], content=content,
                       published_at=row[2].isoformat())

    @api.post('/public/group-inquiries')
    def public_group_inquiry():
        if public_owner_id is None or os.environ.get('TRUNKS_GROUP_INQUIRIES_ENABLED') != '1':
            return jsonify(error='Group inquiries are unavailable. Please call the bar.'), 503
        if request.content_length is not None and request.content_length > 8000:
            return jsonify(error='The inquiry is too large.'), 413
        try:
            inquiry = validate_group_inquiry(request.get_json(silent=True))
            key = str(current_app.secret_key).encode()
            address = (request.remote_addr or 'unknown').encode()
            fingerprint = hmac.new(key, address, hashlib.sha256).hexdigest()
            saved = repository.submit_group_inquiry(public_owner_id, inquiry, fingerprint)
            if saved is None:
                return jsonify(error='Group inquiries are unavailable. Please call the bar.'), 503
        except ValueError as error:
            return jsonify(error=str(error)), 400
        except GroupInquiryConflict:
            return jsonify(error='This inquiry was already sent with different details. Reload the page to start again.'), 409
        except GroupInquiryRateLimited:
            return jsonify(error='Too many inquiries were sent recently. Please call the bar.'), 429, {'Retry-After': '3600'}
        except DatabaseError:
            return jsonify(error='Could not send your inquiry. Please try again or call the bar.'), 503
        return jsonify(received=True), 201

    def guest_event(event_id):
        if public_owner_id is None:
            return None
        row = repository.published_website_section(public_owner_id, 'events')
        from photography import PHOTOS
        content = row[0] if row else default_website_content('events', photos=PHOTOS)
        events = validate_website_content(
            'events', content, artwork=current_app.config.get('WEBSITE_ARTWORK', {}),
        )['items']
        return next(({**current_event_occurrence(item), 'scene': event_scene(item)} for item in events
                     if item['id'] == str(event_id) and item['visible']), None)

    @api.get('/public/events/<int:event_id>')
    def public_event_page(event_id):
        try:
            event = guest_event(event_id)
            if event is None:
                return 'Event not found.', 404
            artwork = current_app.config.get('WEBSITE_ARTWORK', {}).get(event['art'])
            image = artwork[1] if artwork and artwork[1] else 'bar.jpg'
            return render_template('public_event.html', event=event, artwork_image=image,
                                   nonce=public_event_nonce(),
                                   canonical=f'https://trunksbar.dev/events/{event_id}')
        except (ValueError, DatabaseError):
            return 'Event temporarily unavailable.', 503

    @api.get('/public/events/<int:event_id>/calendar.ics')
    def public_event_calendar(event_id):
        try:
            event = guest_event(event_id)
            if event is None:
                return 'Event not found.', 404
            def ics(value):
                return value.replace('\\', '\\\\').replace('\r', '').replace('\n', '\\n').replace(',', '\\,').replace(';', '\\;')
            start = datetime.fromisoformat(event['starts_at']).astimezone(timezone.utc)
            end = datetime.fromisoformat(event['ends_at']).astimezone(timezone.utc)
            body = '\r\n'.join([
                'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Trunks Bar//Events//EN',
                'BEGIN:VEVENT', f'UID:trunks-event-{event_id}@trunksbar.dev',
                f'DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}',
                f'DTSTART:{start:%Y%m%dT%H%M%SZ}', f'DTEND:{end:%Y%m%dT%H%M%SZ}',
                f'SUMMARY:{ics(event["title"])}', f'DESCRIPTION:{ics(event["description"])}',
                'LOCATION:Trunks Bar\\, 8809 Santa Monica Blvd\\, West Hollywood\\, CA 90069',
                f'URL:https://trunksbar.dev/events/{event_id}', 'END:VEVENT', 'END:VCALENDAR', '',
            ])
            return Response(body, mimetype='text/calendar')
        except (ValueError, DatabaseError):
            return 'Calendar temporarily unavailable.', 503

    @api.get("/owner/console")
    def owner_console_page():
        from photography import PHOTOS
        return render_template("supabase_owner.html", weekly_archive_enabled=bool(weekly_archive_dir),
                               owner_pin_only=owner_pin_only,
                               website_artwork=current_app.config.get('WEBSITE_ARTWORK', {}),
                               website_artwork_library=current_app.config.get('WEBSITE_ARTWORK_LIBRARY', {}),
                               website_photos=PHOTOS)

    @api.post("/owner/sign-in")
    def owner_sign_in():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            data = {}
        try:
            if owner_pin_only:
                pin = data.get("pin")
                if set(data) != {"pin"} or not isinstance(pin, str) or not OWNER_PIN.fullmatch(pin):
                    return jsonify(error="Enter your 7- to 12-digit owner PIN."), 400
                token = owner_auth.sign_in_with_pin(pin)
            else:
                email, password = data.get("email"), data.get("password")
                if (not isinstance(email, str) or not 1 <= len(email.strip()) <= 254
                        or not isinstance(password, str) or not 1 <= len(password) <= 1024):
                    return jsonify(error="Enter your owner email and password."), 400
                token = owner_auth.sign_in(email.strip(), password)
        except OwnerAuthRateLimited:
            return jsonify(error="Too many sign-in attempts. Wait a moment before trying again."), 429
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="Owner sign-in is temporarily unavailable."), 503
        if token is None:
            return jsonify(error="Unable to sign in with those details."), 401
        return jsonify(token=token)

    @api.post("/owner/sign-out")
    def owner_sign_out():
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner_auth.sign_out(token)
        except DatabaseError:
            return jsonify(error="Server sign-out could not be confirmed."), 503
        return jsonify(signed_out=True)

    @api.get("/owner/overview")
    def owner_overview():
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            return jsonify(**repository.owner_overview(owner[0]), owner={
                'id': str(owner[0]), 'organization_id': str(owner[1]),
            })
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="We could not load the owner overview yet. Try again."), 503

    @api.route('/owner/website/<section>', methods=['GET', 'PUT'])
    def owner_website_section(section):
        if section not in SECTIONS:
            return jsonify(error='Unknown website section.'), 404
        token = owner_bearer()
        if token is None:
            return jsonify(error='Owner sign-in required.'), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error='Owner sign-in required.'), 401
            if request.method == 'GET':
                row = repository.website_section(owner[0], section)
                from photography import PHOTOS
                initial = default_website_content(section, photos=PHOTOS) if row is None else None
                return jsonify(section=section, draft=row[0] if row else initial,
                               draft_version=row[1] if row else 0,
                               published=row[2] if row else {},
                               published_version=row[3] if row else 0,
                               published_at=row[4].isoformat() if row and row[4] else None)
            data = request.get_json(silent=True)
            if (not isinstance(data, dict) or set(data) != {'content', 'expected_version'}
                    or type(data['expected_version']) is not int or data['expected_version'] < 0):
                return jsonify(error='Refresh the website editor and try again.'), 400
            from photography import PHOTOS
            content = validate_website_content(
                section, data['content'], artwork=current_app.config.get('WEBSITE_ARTWORK', {}),
                photos={photo[0] for photo in PHOTOS},
            )
            version = repository.save_website_draft(owner[0], section, content, data['expected_version'])
            if version is None:
                return jsonify(error='Website draft changed in another tab. Refresh before saving.'), 409
            return jsonify(section=section, draft_version=version)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error='Website settings are temporarily unavailable.'), 503

    @api.post('/owner/website/<section>/publish')
    def owner_website_publish(section):
        if section not in SECTIONS:
            return jsonify(error='Unknown website section.'), 404
        token = owner_bearer()
        if token is None:
            return jsonify(error='Owner sign-in required.'), 401
        data = request.get_json(silent=True)
        if (not isinstance(data, dict) or set(data) != {'draft_version', 'published_version'}
                or any(type(value) is not int or value < 0 for value in data.values())):
            return jsonify(error='Refresh the website editor and try again.'), 400
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error='Owner sign-in required.'), 401
            row = repository.website_section(owner[0], section)
            if row is None or not row[0]:
                return jsonify(error='Save a website draft before publishing.'), 409
            from photography import PHOTOS
            validate_website_content(section, row[0],
                                     artwork=current_app.config.get('WEBSITE_ARTWORK', {}),
                                     photos={photo[0] for photo in PHOTOS})
            version = repository.publish_website_draft(
                owner[0], section, data['draft_version'], data['published_version'])
            if version is None:
                return jsonify(error='Website draft changed. Refresh before publishing.'), 409
            return jsonify(section=section, published_version=version)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error='Website publishing is temporarily unavailable.'), 503

    @api.post('/owner/website/<section>/discard')
    def owner_website_discard(section):
        if section not in SECTIONS:
            return jsonify(error='Unknown website section.'), 404
        token = owner_bearer()
        if token is None:
            return jsonify(error='Owner sign-in required.'), 401
        data = request.get_json(silent=True)
        if (not isinstance(data, dict) or set(data) != {'draft_version'}
                or type(data['draft_version']) is not int or data['draft_version'] < 1):
            return jsonify(error='Refresh the website editor and try again.'), 400
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error='Owner sign-in required.'), 401
            from photography import PHOTOS
            initial = validate_website_content(
                section, default_website_content(section, photos=PHOTOS),
                artwork=current_app.config.get('WEBSITE_ARTWORK', {}),
                photos={photo[0] for photo in PHOTOS},
            )
            version = repository.discard_website_draft(
                owner[0], section, data['draft_version'], initial)
            if version is None:
                return jsonify(error='Website draft changed. Refresh before discarding.'), 409
            return jsonify(section=section, draft_version=version)
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error='Website draft could not be discarded.'), 503

    @api.post('/owner/website/<section>/restore')
    def owner_website_restore(section):
        if section not in SECTIONS:
            return jsonify(error='Unknown website section.'), 404
        token = owner_bearer()
        if token is None:
            return jsonify(error='Owner sign-in required.'), 401
        data = request.get_json(silent=True)
        if (not isinstance(data, dict) or set(data) != {'published_version'}
                or type(data['published_version']) is not int or data['published_version'] < 2):
            return jsonify(error='No previous publication to restore.'), 400
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error='Owner sign-in required.'), 401
            restored = repository.restore_website_publication(
                owner[0], section, data['published_version'])
            if restored is None:
                return jsonify(error='Published version changed. Refresh before restoring.'), 409
            return jsonify(section=section, draft_version=restored[0],
                           published_version=restored[1])
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error='Could not restore the prior publication.'), 503

    @api.get('/owner/group-inquiries')
    def owner_group_inquiries():
        token = owner_bearer()
        if token is None:
            return jsonify(error='Owner sign-in required.'), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error='Owner sign-in required.'), 401
            rows = repository.owner_group_inquiries(owner[0])
            return jsonify(items=[dict(id=str(row[0]), name=row[1], email=row[2],
                                       visit_day=row[3].isoformat(), guests=row[4],
                                       note=row[5], status=row[6],
                                       received_at=row[7].isoformat(),
                                       handled_at=row[8].isoformat() if row[8] else None)
                                  for row in rows])
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error='Could not load group inquiries.'), 503

    @api.post('/owner/group-inquiries/<uuid:inquiry_id>/handled')
    def owner_group_inquiry_handled(inquiry_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error='Owner sign-in required.'), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error='Owner sign-in required.'), 401
            updated = repository.mark_group_inquiry_handled(owner[0], inquiry_id)
            if not updated:
                return jsonify(error='Inquiry changed. Refresh the inbox.'), 409
            return jsonify(handled=True)
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error='Could not update the inquiry.'), 503

    @api.get("/owner/support-status")
    def owner_support_status():
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            punches = repository.owner_punch_status(*owner)
            if punches is None:
                return jsonify(error="Owner sign-in required."), 401
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="The staff database could not be verified. Try again shortly."), 503

        archive = {"state": "not_configured"}
        if weekly_archive_dir:
            try:
                saved = list_weekly_archives(weekly_archive_dir, owner[1])
                archive = {"state": "ready", **saved[0]} if saved else {"state": "empty"}
            except (OSError, ValueError, OverflowError):
                archive = {"state": "unavailable"}
        timestamps = {
            field: punches[field].isoformat() if punches[field] is not None else None
            for field in ("checked_at", "last_clock_in", "last_clock_out")
        }
        return jsonify(**timestamps, weekly_csv=archive)

    @api.post("/owner/updates/clear")
    def clear_updates():
        # Require an explicit bearer header. Cookie sessions cannot authorize this route.
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            dismissed = repository.clear_owner_updates(owner[0])
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="We could not clear updates yet. Try again.", request_id=g.staff_request_id), 503
        return jsonify(dismissed=dismissed)

    @api.post("/owner/schedules")
    def assign_shift():
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            data = request.get_json(silent=True)
            try:
                employee_id = UUID(data["employee_id"])
                shift_id = UUID(data["shift_id"])
                role = data["role"]
                parse_time = parse_shift_time if data.get("timezone") == "America/Los_Angeles" else datetime.fromisoformat
                starts_at = parse_time(data["starts_at"])
                ends_at = parse_time(data["ends_at"])
                if (role not in ("Bartender", "Barback", "Security", "Manager")
                        or starts_at.utcoffset() is None or ends_at.utcoffset() is None
                        or ends_at.astimezone(timezone.utc) <= starts_at.astimezone(timezone.utc)):
                    raise ValueError
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                return jsonify(error="Choose an employee, shift role, and valid shift times."), 400
            saved = repository.assign_shift(owner[0], employee_id, shift_id, role, starts_at, ends_at)
        except DatabaseError as error:
            if error.sqlstate in ("23P01", "23505", "22023", "P0001", "P0002"):
                return jsonify(error="The employee or shift changed, or the shift overlaps another assignment."), 409
            return jsonify(error="We could not save the shift yet. Try again."), 503
        except OwnerAuthUnavailable:
            return jsonify(error="Owner sign-in is temporarily unavailable."), 503
        return jsonify(shift_id=str(saved))

    @api.post("/owner/employees")
    def create_employee():
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify(error="Enter the employee code, name, and role."), 400
            code, name, role = (data.get(key) for key in ("employee_code", "full_name", "role"))
            if (not isinstance(code, str) or not re.fullmatch(r"TB-[0-9]{4,12}", code)
                    or not isinstance(name, str) or not 1 <= len(name.strip()) <= 120
                    or not all(char.isprintable() for char in name)
                    or role not in ("Bartender", "Barback", "Security", "Manager")):
                return jsonify(error="Enter a valid employee code, name, and role."), 400
            employee = repository.create_employee(owner[0], code, name.strip(), role)
            if employee is None:
                return jsonify(error="Owner sign-in required."), 401
        except DatabaseError as error:
            if error.sqlstate == "23505":
                return jsonify(error="That employee code is already in use."), 409
            return jsonify(error="We could not add the employee yet. Try again."), 503
        except OwnerAuthUnavailable:
            return jsonify(error="Owner sign-in is temporarily unavailable."), 503
        return jsonify(employee_id=str(employee)), 201

    @api.post("/owner/employees/<uuid:employee_id>/deactivate")
    def deactivate_employee(employee_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            if not repository.deactivate_employee(owner[0], employee_id):
                return jsonify(error="Employee unavailable."), 404
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="We could not deactivate the employee yet. Try again."), 503
        return jsonify(deactivated=True)

    @api.post("/owner/employees/<uuid:employee_id>/pin")
    def reset_employee_pin(employee_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            data = request.get_json(silent=True)
            pin = data.get("pin") if isinstance(data, dict) else None
            version = data.get("access_version") if isinstance(data, dict) else None
            if not isinstance(pin, str) or not re.fullmatch(r"[0-9]{6,12}", pin):
                return jsonify(error="Use a PIN with 6 to 12 digits."), 400
            if not isinstance(version, str) or not re.fullmatch(r"[0-9a-f]{64}", version):
                return jsonify(error="Refresh overview and choose the employee again before changing their PIN."), 400
            if not repository.reset_employee_pin(owner[0], employee_id, pin, expected_version=version):
                return jsonify(error="Employee unavailable."), 404
        except EmployeeAccessChanged:
            return jsonify(error="Employee sign-in access changed in another window. Refresh overview and review it before trying again."), 409
        except UniqueViolation:
            return jsonify(error="That PIN is already in use. Choose a different PIN."), 409
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="We could not reset the PIN yet. Try again."), 503
        return jsonify(updated=True)

    @api.post("/owner/employees/<uuid:employee_id>/setup-code")
    def issue_employee_setup(employee_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            data = request.get_json(silent=True)
            version = data.get("access_version") if isinstance(data, dict) else None
            if not isinstance(version, str) or not re.fullmatch(r"[0-9a-f]{64}", version):
                return jsonify(error="Refresh overview and choose the employee again before creating a setup code."), 400
            code = repository.issue_employee_setup(owner[0], employee_id, expected_version=version)
        except EmployeeAccessChanged:
            return jsonify(error="Employee sign-in access changed in another window. Refresh overview and review it before trying again."), 409
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="We could not issue a setup code yet. Try again."), 503
        if code is None:
            return jsonify(error="Employee unavailable."), 404
        return jsonify(setup_code=code)

    @api.post("/team/setup")
    def redeem_employee_setup():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Enter your setup code and confirm your new PIN."), 400
        raw_code, pin = data.get("setup_code"), data.get("pin")
        if not isinstance(raw_code, str) or not raw_code.isascii() or len(raw_code) > 32:
            return jsonify(error="Enter the setup code your manager gave you."), 400
        code = "".join(raw_code.upper().replace("-", "").split())
        if not re.fullmatch(rf"[{SETUP_ALPHABET}]{{16}}", code):
            return jsonify(error="Enter the setup code your manager gave you."), 400
        if not isinstance(pin, str) or not re.fullmatch(r"[0-9]{6,12}", pin) or pin != data.get("confirm"):
            return jsonify(error="Enter and confirm a personal PIN of 6 to 12 digits."), 400
        try:
            completed = repository.redeem_employee_setup(code, pin)
        except UniqueViolation:
            return jsonify(error="That PIN is already in use. Choose a different PIN."), 409
        except DatabaseError:
            return jsonify(error="We could not set up your PIN yet. Try again."), 503
        if not completed:
            return jsonify(error="This setup code is invalid, expired, or already used. Ask your manager for a new code."), 401
        return jsonify(updated=True)

    @api.post("/team/sign-in")
    def team_sign_in():
        data = request.get_json(silent=True)
        pin = data.get("pin") if isinstance(data, dict) else None
        if not isinstance(pin, str):
            return jsonify(error="Enter your PIN."), 400
        try:
            token = repository.sign_in_with_pin(pin, client_address=request.remote_addr or "unknown")
        except DatabaseError:
            return jsonify(error="Sign-in is temporarily unavailable."), 503
        if token is None:
            return jsonify(error="Unable to sign in. Check your PIN or try again shortly."), 401
        return jsonify(token=token)

    @api.post("/team/nfc-sign-in")
    def team_nfc_sign_in():
        data = request.get_json(silent=True)
        credential = data.get("credential") if isinstance(data, dict) else None
        if not isinstance(credential, str) or not re.fullmatch(r"ACR122U-(?:[0-9A-F]{2}){4,10}", credential):
            return jsonify(error="Tap a card or keyfob on the reader."), 400
        try:
            token = repository.sign_in_with_nfc_badge(
                credential, client_address=request.remote_addr or "unknown"
            )
        except NfcBadgeRateLimited:
            return jsonify(error="Too many unrecognized scans. Wait a minute or use your PIN."), 429
        except NfcBadgeDisabled:
            return jsonify(error="This badge is disabled. Use your PIN or contact Trunks support."), 403
        except DatabaseError:
            return jsonify(error="Card sign-in is temporarily unavailable. Use your PIN."), 503
        if token is None:
            return jsonify(error="Badge not recognized. Try again or use your PIN."), 401
        return jsonify(token=token)

    @api.post("/owner/technician/nfc/<uuid:employee_id>")
    def technician_enroll_nfc(employee_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        data = request.get_json(silent=True)
        kind = data.get("kind") if isinstance(data, dict) else None
        credential = data.get("credential") if isinstance(data, dict) else None
        if kind not in ("NFC_CARD", "NFC_KEYFOB") or not isinstance(credential, str) or not re.fullmatch(
            r"ACR122U-(?:[0-9A-F]{2}){4,10}", credential
        ):
            return jsonify(error="Choose a card or keyfob and scan it."), 400
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            result = repository.enroll_nfc_badge(owner[0], employee_id, kind, credential)
        except NfcBadgeAlreadyAssigned:
            return jsonify(error="This badge is already assigned or retired. Use a different badge."), 409
        except UniqueViolation:
            return jsonify(error="This badge was assigned by another request. Try a different badge."), 409
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="Could not confirm badge enrollment. Check status before trying again."), 503
        if result is None:
            return jsonify(error="Active employee not found."), 404
        return jsonify(status=result)

    @api.post("/owner/technician/nfc/<uuid:employee_id>/disable")
    def technician_disable_nfc(employee_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        data = request.get_json(silent=True)
        kind = data.get("kind") if isinstance(data, dict) else None
        if kind not in ("NFC_CARD", "NFC_KEYFOB"):
            return jsonify(error="Choose a card or keyfob."), 400
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            changed = repository.disable_nfc_badge(owner[0], employee_id, kind)
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="Could not confirm badge disablement. Check status before trying again."), 503
        if changed is None:
            return jsonify(error="Employee not found."), 404
        return jsonify(status="disabled" if changed else "already_disabled")

    if enable_simulation:
        @api.post("/team/demo-sign-in")
        def demo_sign_in():
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify(error="Supply a simulated badge."), 400
            kind, value = data.get("kind"), data.get("credential")
            if (kind not in ("NFC_CARD", "NFC_KEYFOB", "QR_BADGE")
                    or not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{22,128}", value)):
                return jsonify(error="Supply a valid simulated badge."), 400
            try:
                token = repository.sign_in_with_demo_badge(kind, value)
            except DemoBadgeDisabled:
                return jsonify(error="This badge is disabled. Use your PIN or contact Trunks support."), 403
            except DatabaseError:
                return jsonify(error="Sign-in is temporarily unavailable."), 503
            if token is None:
                return jsonify(error="Badge not recognized. Try again or use your PIN."), 401
            return jsonify(token=token)

    @api.post("/team/sign-out")
    def team_sign_out():
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
        if match is None:
            return jsonify(error="Team Clock sign-in required."), 401
        try:
            repository.revoke_employee_session(match[1])
        except DatabaseError:
            return jsonify(error="We could not end the server session yet."), 503
        return jsonify(signed_out=True)

    @api.get("/team/status")
    def team_status():
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
        if match is None:
            return jsonify(error="Team Clock sign-in required."), 401
        try:
            status = repository.team_clock_status(match[1])
        except DatabaseError:
            return jsonify(error="We could not load Team Clock yet. Try again."), 503
        if status is None:
            return jsonify(error="Team Clock sign-in required."), 401
        if status["clock_in_at"] is not None:
            status["clock_in_at"] = status["clock_in_at"].isoformat()
        return jsonify(status)

    @api.post("/team/clock-in")
    @api.post("/team/clock-out/<uuid:timecard_id>")
    def team_punch(timecard_id=None):
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
        if match is None:
            return jsonify(error="Team Clock sign-in required."), 401
        data = request.get_json(silent=True)
        tips = {}
        if timecard_id is not None and isinstance(data, dict):
            for name in ("pos_tips", "cash_tips", "barback_earnings"):
                if name in data:
                    value = data[name]
                    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", value):
                        return jsonify(error="Enter valid tip amounts."), 400
                    tips[name] = Decimal(value)
        try:
            saved = repository.punch_with_session(match[1], timecard_id=timecard_id, **tips)
        except ClockInSessionStale:
            return jsonify(error="A shift ended after you signed in. Sign in again to check your timecard before starting another shift.",
                           code="stale_clock_in"), 409
        except EarningsReportUnconfirmed:
            return jsonify(error="The earnings report could not be confirmed. Try again shortly."), 503
        except DatabaseError as error:
            if error.sqlstate == "P0002":
                return jsonify(error="Timecard unavailable."), 404
            if error.sqlstate == "22023":
                return jsonify(error="Check the tip amounts required for this shift."), 400
            return jsonify(error="We could not save the punch yet. Try again."), 503
        if saved is None:
            return jsonify(error="Team Clock sign-in required."), 401
        return jsonify(timecard_id=str(saved))

    @api.post("/owner/coverage/<uuid:coverage_id>/decision")
    def coverage_decision(coverage_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            data = request.get_json(silent=True)
            approve = data.get("approve") if isinstance(data, dict) else None
            if type(approve) is not bool:
                return jsonify(error="Choose approve or deny."), 400
            status = repository.decide_coverage(owner[0], coverage_id, approve)
        except DatabaseError as error:
            if error.sqlstate == "P0002":
                return jsonify(error="Coverage request unavailable."), 404
            if error.sqlstate in ("23P01", "P0001"):
                return jsonify(error="This coverage request changed or conflicts with the schedule."), 409
            return jsonify(error="We could not save the decision yet. Try again."), 503
        except OwnerAuthUnavailable:
            return jsonify(error="Owner sign-in is temporarily unavailable."), 503
        return jsonify(status=status)

    @api.post("/team/coverage/<uuid:request_id>/withdraw")
    def withdraw_coverage(request_id):
        match=re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})",request.headers.get("Authorization",""))
        if match is None:
            return jsonify(error="Team Clock sign-in required."),401
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or data.get("withdraw") is not True:
            return jsonify(error="Confirm that you want to withdraw this offer."),400
        try:
            result=repository.withdraw_coverage(match[1],request_id)
        except CoverageOfferUnavailable:
            return jsonify(error="Coverage offer unavailable."),404
        except CoverageOfferChanged:
            return jsonify(error="This offer is already closed or the shift changed. Refresh your schedule."),409
        except DatabaseError:
            return jsonify(error="We could not confirm the withdrawal. Refresh your coverage updates before trying again."),503
        if result is None:
            return jsonify(error="Team Clock sign-in required."),401
        if result!="Cancelled":
            return jsonify(error="We could not confirm the withdrawal. Refresh your coverage updates before trying again."),503
        return jsonify(request_id=str(request_id),status="Cancelled")

    @api.post("/team/coverage")
    @api.post("/team/coverage/<uuid:request_id>/response")
    def employee_coverage(request_id=None):
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
        if match is None:
            return jsonify(error="Team Clock sign-in required."), 401
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Enter the coverage details."), 400
        if request_id is None:
            try:
                request_id, shift_id = UUID(data["request_id"]), UUID(data["shift_id"])
            except (AttributeError, KeyError, TypeError, ValueError):
                return jsonify(error="Choose an available shift."), 400
            code = data.get("teammate_code")
            if not isinstance(code, str) or not re.fullmatch(r"TB-[0-9]{4,12}", code):
                return jsonify(error="Enter the teammate’s employee ID."), 400
            details = {"shift_id": shift_id, "teammate_code": code}
        else:
            accept = data.get("accept")
            if type(accept) is not bool:
                return jsonify(error="Choose accept or decline."), 400
            details = {"accept": accept}
        try:
            result = repository.employee_coverage(match[1], request_id, **details)
        except CoverageOfferChanged:
            return jsonify(code="coverage_offer_closed", error="This offer is already closed. Review your schedule before sending a new offer."), 409
        except DatabaseError as error:
            if error.sqlstate == "P0002":
                return jsonify(error="The shift, teammate, or offer is unavailable."), 404
            if error.sqlstate in ("23505", "22023", "P0001"):
                return jsonify(error="This coverage request changed or conflicts with the schedule."), 409
            return jsonify(error="We could not save the coverage update yet. Try again."), 503
        if result is None:
            return jsonify(error="Team Clock sign-in required."), 401
        return jsonify(request_id=str(request_id), status=result if "accept" in details else "Offered")

    @api.get("/owner/timecards")
    def owner_timecards():
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            today = datetime.now(PACIFIC).date()
            try:
                first = date.fromisoformat(request.args.get("from", request.args.get("through", today.isoformat())))
                last = date.fromisoformat(request.args.get("through", first.isoformat()))
                if request.args.get("period") == "last-week":
                    first, last = previous_week(today)
                employee = request.args.get("employee_id")
                employee_id = UUID(employee) if employee else None
                role = request.args.get("role") or None
                status = request.args.get("status") or None
                if not 0 <= (last - first).days <= 92 or role not in (
                    None, "Bartender", "Barback", "Security", "Manager"
                ) or status not in (None, "open", "complete", "corrected"):
                    raise ValueError
                starts = datetime.combine(first, time.min, tzinfo=PACIFIC)
                ends = datetime.combine(last + timedelta(days=1), time.min, tzinfo=PACIFIC)
            except (ValueError, OverflowError):
                return jsonify(error="Choose a valid date range and employee filter."), 400
            rows = repository.owner_timecards(owner[0], starts, ends, employee_id, role, status)
        except (OwnerAuthUnavailable, DatabaseError):
            return jsonify(error="We could not load timecards yet. Try again."), 503
        report = {}
        if request.args.get("include_csv") == "1":
            report = {
                "csv": timecards_csv(rows) if rows else None,
                "filename": report_filename(first, last),
                "from": first.isoformat(),
                "through": last.isoformat(),
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
        for row in rows:
            for field in ("clock_in_at", "clock_out_at", "scheduled_start_at", "scheduled_end_at"):
                if row[field] is not None:
                    row[field] = row[field].isoformat()
        return jsonify(timecards=rows, **report)

    @api.get("/owner/weekly-csv")
    @api.get("/owner/weekly-csv/<first>")
    def weekly_csv(first=None):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            if not weekly_archive_dir:
                return jsonify(error="The weekly archive is unavailable."), 404
            if first is None:
                return jsonify(archives=list_weekly_archives(weekly_archive_dir, owner[1]))
            filename, csv = read_weekly_archive(weekly_archive_dir, owner[1], first)
            return jsonify(filename=filename, csv=csv)
        except (FileNotFoundError, OverflowError):
            return jsonify(error="That weekly archive is unavailable."), 404
        except (OwnerAuthUnavailable, DatabaseError, OSError, ValueError):
            return jsonify(error="We could not open the weekly archive. Try again or contact support."), 503

    @api.get('/owner/weekly-exports')
    @api.post('/owner/weekly-exports/<first>/retry')
    def weekly_exports(first=None):
        token = owner_bearer()
        if token is None:
            return jsonify(error='Owner sign-in required.'), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error='Owner sign-in required.'), 401
            if not weekly_archive_dir:
                return jsonify(error='The weekly archive is unavailable.'), 404
            if first is None:
                return jsonify(exports=list_weekly_export_jobs(weekly_archive_dir, owner[1]))
            # The retry function derives organization again from this owner,
            # never from a request parameter or supplied file reference.
            return jsonify(export=retry_weekly_csv(repository, owner[0], weekly_archive_dir, first))
        except WeeklyExportBusy:
            return jsonify(error='Another weekly export is running. Refresh the saved reports shortly.'), 409
        except FileNotFoundError:
            return jsonify(error='That weekly export is unavailable.'), 404
        except (OwnerAuthUnavailable, DatabaseError, OSError, ValueError, OverflowError):
            return jsonify(error='The weekly CSV could not be saved or verified. Refresh saved reports, then retry or contact support.'), 503

    @api.post("/owner/timecards/<uuid:timecard_id>/correction")
    def correct_timecard(timecard_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            data = request.get_json(silent=True)
            try:
                original_in = datetime.fromisoformat(data["original_in"])
                original_out = datetime.fromisoformat(data["original_out"]) if data["original_out"] is not None else None
                corrected_in = parse_shift_time(data["corrected_in"])
                corrected_out = parse_shift_time(data["corrected_out"])
                reason = data["reason"].strip()
                if (not 1 <= len(reason) <= 500 or original_in.utcoffset() is None
                        or (original_out is not None and original_out.utcoffset() is None)
                        or corrected_out <= corrected_in):
                    raise ValueError
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                return jsonify(error="Enter valid punch times and a reason for the correction."), 400
            corrected = repository.correct_timecard(
                owner[0], timecard_id, original_in, original_out, corrected_in, corrected_out, reason
            )
        except DatabaseError as error:
            if error.sqlstate == "P0002":
                return jsonify(error="Timecard unavailable."), 404
            if error.sqlstate == "P0001":
                return jsonify(error="This timecard changed. Reload the record before correcting it."), 409
            if error.sqlstate == "22023":
                return jsonify(error="Enter valid punch times and a reason for the correction."), 400
            return jsonify(error="We could not save the correction yet. Try again."), 503
        except OwnerAuthUnavailable:
            return jsonify(error="Owner sign-in is temporarily unavailable."), 503
        return jsonify(timecard_id=str(corrected))

    @api.post("/owner/schedules/<uuid:shift_id>/change")
    def change_shift(shift_id):
        token = owner_bearer()
        if token is None:
            return jsonify(error="Owner sign-in required."), 401
        try:
            owner = owner_auth.resolve_owner(token)
            if owner is None:
                return jsonify(error="Owner sign-in required."), 401
            data = request.get_json(silent=True)
            try:
                version, cancel = data["version"], data["cancel"]
                if type(version) is not int or not 1 <= version < 2147483647 or type(cancel) is not bool:
                    raise ValueError
                starts_at = None if cancel else parse_shift_time(data["starts_at"])
                ends_at = None if cancel else parse_shift_time(data["ends_at"])
                if not cancel and ends_at <= starts_at:
                    raise ValueError
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                return jsonify(error="Choose valid shift times or cancel the shift."), 400
            saved = repository.change_shift(owner[0], shift_id, version, cancel, starts_at, ends_at)
        except DatabaseError as error:
            if error.sqlstate == "P0002":
                return jsonify(error="Shift unavailable."), 404
            if error.sqlstate in ("P0001", "23P01"):
                return jsonify(error="This shift changed or overlaps another assignment."), 409
            return jsonify(error="We could not save the shift change yet. Try again."), 503
        except OwnerAuthUnavailable:
            return jsonify(error="Owner sign-in is temporarily unavailable."), 503
        return jsonify(version=saved)

    return api

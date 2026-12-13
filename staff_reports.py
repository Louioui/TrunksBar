"""Shared CSV format for the Owner Console and scheduled staff exports."""

import csv
import fcntl
import io
import json
import os
import re
import stat
import tempfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
CSV_COLUMNS = (
    "Employee", "Employee ID", "Role", "Clock in (Pacific)", "Clock out (Pacific)",
    "Duration", "Duration hours", "Duration minutes", "POS tips",
    "Total reported", "Tip entry type", "Record status", "Corrected", "Elapsed seconds",
    "Break start (Pacific)", "Break end (Pacific)", "Break seconds",
)
ARCHIVE_NAME = re.compile(r"trunks-bar-team-record-(\d{4}-\d\d-\d\d)-to-(\d{4}-\d\d-\d\d)\.csv")
JOB_NAME = re.compile(r"\.weekly-(\d{4}-\d\d-\d\d)\.json")


class WeeklyExportBusy(RuntimeError):
    pass


def _week_start(value):
    first = date.fromisoformat(value)
    if first.isoformat() != value or first.weekday() != 0:
        raise ValueError('Choose a Monday weekly export date.')
    return first


def _load_job(directory, first):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        with os.fdopen(os.open(directory / f'.weekly-{first}.json', flags), 'r', encoding='utf-8') as file:
            _check_archive(os.fstat(file.fileno()))
            job = json.loads(file.read(16385))
    except FileNotFoundError:
        return None
    last = (first + timedelta(days=6)).isoformat()
    expected_file = report_filename(first, first + timedelta(days=6)) + '.csv'
    if (not isinstance(job, dict) or job.get('schema_version') != 1
            or job.get('from') != first.isoformat() or job.get('through') != last
            or job.get('idempotency_key') != f'weekly-csv:{first}:{last}'
            or job.get('status') not in ('pending', 'failed', 'completed')
            or type(job.get('attempts')) is not int or job['attempts'] < 1
            or job.get('filename') != expected_file):
        raise ValueError('Weekly export metadata could not be verified.')
    if job['status'] == 'completed' and (not isinstance(job.get('sha256'), str)
            or re.fullmatch(r'[0-9a-f]{64}', job['sha256']) is None):
        raise ValueError('Weekly archive checksum is missing.')
    return job


def _save_job(directory, job):
    _write_private_text(directory / f'.weekly-{job["from"]}.json', json.dumps(job, sort_keys=True) + '\n')


def _archive_bytes(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), 'rb') as file:
        _check_archive(os.fstat(file.fileno()))
        return file.read()


def list_weekly_export_jobs(output_dir, organization):
    try:
        directory = _archive_directory(output_dir, organization, create=False)
    except FileNotFoundError:
        return []
    jobs = []
    for path in directory.iterdir():
        match = JOB_NAME.fullmatch(path.name)
        if match is None:
            continue
        first = _week_start(match[1])
        job = _load_job(directory, first)
        if job is None:
            continue
        # Return a fixed public-to-owner schema, never raw error details or paths.
        visible = {key: job.get(key) for key in ('from', 'through', 'status', 'attempts',
                    'started_at', 'finished_at', 'filename', 'sha256', 'row_count')}
        visible['retryable'] = job['status'] in ('pending', 'failed')
        visible['message'] = 'The weekly CSV was not saved. Retry or contact support.' if job['status'] == 'failed' else None
        if job['status'] == 'completed':
            try:
                content = _archive_bytes(directory / job['filename'])
                if sha256(content).hexdigest() != job['sha256']:
                    raise ValueError('Checksum mismatch')
            except (OSError, ValueError):
                visible.update(status='failed', retryable=False,
                    message='This saved archive could not be verified. Contact support to restore it from backup.')
        jobs.append(visible)
    return sorted(jobs, key=lambda entry: entry['from'], reverse=True)[:12]


def _archive_lock(directory):
    descriptor = os.open(directory / '.weekly-export.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('The export lock must be a private file owned by the job user.')
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise WeeklyExportBusy from None
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _archive_week(repository, owner_id, organization, directory, first):
    last = first + timedelta(days=6)
    target = directory / (report_filename(first, last) + '.csv')
    job = _load_job(directory, first)
    if job and job['status'] == 'completed':
        # Never rebuild a completed snapshot from newer timecard data, including
        # after accidental loss or corruption of its file. Restore the backup.
        if sha256(_archive_bytes(target)).hexdigest() != job['sha256']:
            raise ValueError('The saved archive could not be verified.')
        return None
    try:
        existing = _archive_bytes(target)
    except FileNotFoundError:
        existing = None
    stamp = datetime.now(timezone.utc).isoformat()
    if existing is not None:
        # Recover publication followed by termination before metadata/checkpoint.
        # This is also the explicit upgrade path for legacy immutable archives.
        recovered = job or {'schema_version': 1, 'from': first.isoformat(), 'through': last.isoformat(),
            'idempotency_key': f'weekly-csv:{first}:{last}', 'filename': target.name, 'attempts': 1, 'started_at': stamp}
        recovered.update(status='completed', finished_at=stamp, sha256=sha256(existing).hexdigest(),
                         row_count=len(list(csv.reader(io.StringIO(existing.decode('utf-8-sig')))))-1,
                         error_message=None)
        _save_job(directory, recovered)
        return None
    pending = {'schema_version': 1, 'from': first.isoformat(), 'through': last.isoformat(),
        'idempotency_key': f'weekly-csv:{first}:{last}', 'filename': target.name,
        'attempts': job['attempts']+1 if job else 1, 'started_at': stamp, 'status': 'pending',
        'finished_at': None, 'sha256': None, 'row_count': None, 'error_message': None}
    _save_job(directory, pending)
    try:
        result = _write_report(repository, owner_id, organization, first, last, target)
        content = _archive_bytes(target)
        pending.update(status='completed', finished_at=datetime.now(timezone.utc).isoformat(),
                       sha256=sha256(content).hexdigest(), row_count=result[1])
        _save_job(directory, pending)
        return result
    except Exception:
        pending.update(status='failed', finished_at=datetime.now(timezone.utc).isoformat(),
                       error_message='The weekly CSV was not saved. Retry or contact support.')
        try:
            _save_job(directory, pending)
        except (OSError, ValueError):
            pass  # Disk outage can leave pending metadata, never false completion.
        raise


def retry_weekly_csv(repository, owner_id, output_dir, first):
    first = _week_start(first)
    organization = repository.active_owner_organization(owner_id)
    if organization is None:
        raise ValueError('Choose an active reporting owner.')
    directory = _archive_directory(output_dir, organization, create=False)
    lock = _archive_lock(directory)
    try:
        job = _load_job(directory, first)
        if job is None:
            raise FileNotFoundError
        _archive_week(repository, owner_id, organization, directory, first)
        saved = _load_job(directory, first)
        return {**{key: saved.get(key) for key in ('from', 'through', 'status', 'attempts',
                'started_at', 'finished_at', 'filename', 'sha256', 'row_count')},
                'retryable': False, 'message': None}
    finally:
        os.close(lock)


def report_filename(first, last):
    return f"trunks-bar-team-record-{first.isoformat()}-to-{last.isoformat()}"


def previous_week(today):
    monday = today - timedelta(days=today.weekday())
    return monday - timedelta(days=7), monday - timedelta(days=1)


def _pacific_time(value):
    if value is None:
        return ""
    local = value.astimezone(PACIFIC)
    return f"{local:%b} {local.day}, {local.year}, {local.strftime('%I:%M').lstrip('0')} {local:%p %Z}"


def _text_cell(value):
    # Quoting follows CSV rules; the leading apostrophe keeps the value literal in spreadsheets.
    if re.match(r"\s*[=+@\-＝＋＠－]|[\t\r\n]", value):
        return "'" + value
    return value


def _amount(value):
    return "" if value is None else f"{Decimal(value):.2f}"


def timecards_csv(rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        role, clock_out = row["shift_role"], row["clock_out_at"]
        corrected = row["corrected"]
        seconds = row["elapsed_seconds"]
        hours, minutes = ("", "") if seconds is None else divmod(seconds // 60, 60)
        duration = "" if seconds is None else f"{hours}h {minutes:02d}m"
        if seconds is not None and seconds % 60:
            duration += f" {seconds % 60:02d}s"
        pos_amount = row["pos_tips"] if row["pos_tips"] is not None else row["barback_earnings"]
        amounts = [pos_amount, row["total_reported"]]
        entry = ""
        if role in ("Bartender", "Barback") and pos_amount is not None:
            entry = "POS tips"
        writer.writerow((
            _text_cell(row["full_name"]), _text_cell(row["employee_code"]), role,
            _pacific_time(row["clock_in_at"]), _pacific_time(clock_out), duration, hours, minutes,
            *map(_amount, amounts), entry,
            "Corrected" if corrected else "Complete" if clock_out else "Open",
            "Yes" if corrected else "No",
            "" if seconds is None else seconds,
            _pacific_time(row.get("break_started_at")),
            _pacific_time(row.get("break_ended_at")),
            "" if row.get("break_seconds") is None else row["break_seconds"],
        ))
    return "\ufeff" + output.getvalue()


def private_report_directory(output_dir, *, create=True):
    directory = Path(output_dir).expanduser()
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("The export directory must be private and owned by the job user (mode 0700).")
    return directory


def _archive_directory(output_dir, organization, *, create):
    root = private_report_directory(output_dir, create=create)
    return private_report_directory(root / str(UUID(str(organization))), create=create)


def _check_archive(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or not info.st_size):
        raise ValueError("The weekly archive is not a private, nonempty file.")


def list_weekly_archives(output_dir, organization):
    try:
        directory = _archive_directory(output_dir, organization, create=False)
    except FileNotFoundError:
        return []
    archives = []
    for path in directory.iterdir():
        match = ARCHIVE_NAME.fullmatch(path.name)
        if match is None:
            continue
        try:
            first = date.fromisoformat(match[1])
            if first.weekday() != 0 or (first + timedelta(days=6)).isoformat() != match[2]:
                continue
        except (ValueError, OverflowError):
            continue
        info = path.lstat()
        _check_archive(info)
        job = _load_job(directory, first)
        if job and job['status'] != 'completed':
            continue
        if job and job['status'] == 'completed' and sha256(_archive_bytes(path)).hexdigest() != job['sha256']:
            raise ValueError('The saved archive could not be verified.')
        saved_at = datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()
        archives.append({"from": match[1], "through": match[2], "saved_at": saved_at})
    return sorted(archives, key=lambda entry: entry["from"], reverse=True)[:12]


def read_weekly_archive(output_dir, organization, first):
    try:
        start = date.fromisoformat(first)
    except ValueError:
        raise FileNotFoundError from None
    if start.isoformat() != first or start.weekday() != 0:
        raise FileNotFoundError
    directory = _archive_directory(output_dir, organization, create=False)
    filename = report_filename(start, start + timedelta(days=6)) + ".csv"
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(directory / filename, flags), "r", encoding="utf-8", newline="") as file:
        _check_archive(os.fstat(file.fileno()))
        content = file.read()
        job = _load_job(directory, start)
        if job and job['status'] != 'completed':
            raise FileNotFoundError
        if job and job['status'] == 'completed' and sha256(content.encode('utf-8')).hexdigest() != job['sha256']:
            raise ValueError('The saved archive could not be verified.')
        return filename, content


def _write_private_text(destination, content):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=destination.parent, prefix=".report-", delete=False
    ) as staging:
        stage_path = Path(staging.name)
        try:
            staging.write(content)
            staging.flush()
            os.fsync(staging.fileno())
            os.replace(stage_path, destination)
        finally:
            stage_path.unlink(missing_ok=True)
    directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _write_report(repository, owner_id, organization, first, last, destination):
    start = datetime.combine(first, datetime.min.time(), PACIFIC)
    end = datetime.combine(last + timedelta(days=1), datetime.min.time(), PACIFIC)
    rows = repository.owner_timecards(owner_id, start, end, expected_organization=organization)
    _write_private_text(destination, timecards_csv(rows))
    return destination, len(rows)


def write_weekly_csv(repository, owner_id, output_dir, *, today=None):
    """Query the last completed Pacific week and atomically replace its private file."""
    first, last = previous_week(today or datetime.now(PACIFIC).date())
    organization = repository.active_owner_organization(owner_id)
    if organization is None:
        raise ValueError("Choose an active reporting owner.")
    directory = private_report_directory(output_dir)
    return _write_report(repository, owner_id, organization, first, last,
                         directory / (report_filename(first, last) + ".csv"))


def _next_archive_week(checkpoint):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(checkpoint, flags), "r", encoding="ascii") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("The weekly archive checkpoint must be a private file.")
        value = file.read(12)
        first = date.fromisoformat(value.rstrip("\n"))
        if first.weekday() != 0 or value != first.isoformat() + "\n":
            raise ValueError("The weekly archive checkpoint must contain one Monday date.")
        return first


def run_scheduled_weekly_csv(repository, owner_id, output_dir, *, now=None):
    """Archive the oldest outstanding week and preserve progress between scheduled calls."""
    pacific_now = datetime.now(PACIFIC) if now is None else now.astimezone(PACIFIC)
    if pacific_now.weekday() == 0 and pacific_now.hour < 6:
        return None
    organization = repository.active_owner_organization(owner_id)
    if organization is None:
        raise ValueError("Choose an active reporting owner.")
    directory = _archive_directory(output_dir, organization, create=True)
    latest, _ = previous_week(pacific_now.date())
    checkpoint = directory / ".next-week"
    try:
        lock = _archive_lock(directory)
    except WeeklyExportBusy:
        return None
    try:
        try:
            first = _next_archive_week(checkpoint)
        except FileNotFoundError:
            archives = list_weekly_archives(output_dir, organization)
            first = date.fromisoformat(archives[0]["from"]) + timedelta(days=7) if archives else latest
            _write_private_text(checkpoint, first.isoformat() + "\n")
        while first <= latest:
            next_week = first + timedelta(days=7)
            last = next_week - timedelta(days=1)
            result = _archive_week(repository, owner_id, organization, directory, first)
            _write_private_text(checkpoint, next_week.isoformat() + "\n")
            if result is not None:
                return result
            first = next_week
        return None
    finally:
        os.close(lock)

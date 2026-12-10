"""Prepare or run a macOS LaunchAgent for the private weekly staff export."""

import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys


SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[1]
CONFIG_KEYS = {
    "TRUNKS_STATE", "SUPABASE_URL", "SUPABASE_ANON_KEY", "TRUNKS_STAFF_DATABASE_URL",
    "TRUNKS_STAFF_PIN_LOOKUP_KEY", "TRUNKS_STAFF_REPORT_OWNER", "TRUNKS_STAFF_REPORT_DIR",
}
ALLOWED_CONFIG_KEYS = CONFIG_KEYS | {"TRUNKS_ENV", "TRUNKS_STAFF_PROJECT_REF"}


def private_info(info, kind):
    return kind(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077


def read_config(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "r", encoding="utf-8") as source:
        if not private_info(os.fstat(source.fileno()), stat.S_ISREG):
            raise ValueError("The job configuration must be a private file owned by the job user (mode 0600).")
        settings = json.loads(source.read(65537))
    if (not isinstance(settings, dict) or not CONFIG_KEYS <= settings.keys() <= ALLOWED_CONFIG_KEYS
            or any(not isinstance(value, str) or not value or "\0" in value for value in settings.values())):
        raise ValueError("The job configuration must contain all required settings as strings.")
    for name in ("TRUNKS_STATE", "TRUNKS_STAFF_REPORT_DIR"):
        if not Path(settings[name]).is_absolute():
            raise ValueError(f"{name} must be an absolute path.")
    state = Path(settings["TRUNKS_STATE"])
    if not private_info(state.lstat(), stat.S_ISDIR):
        raise ValueError("The job's Trunks state directory must be private and owned by the job user.")
    return settings


def prepare_launch_agent(config, job_directory, label):
    if not re.fullmatch(r"dev\.trunks\.weekly-csv(?:\.[a-z0-9-]+)?", label):
        raise ValueError("Use dev.trunks.weekly-csv or add a lowercase environment suffix.")
    read_config(config)
    directory = job_directory.absolute()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not private_info(directory.lstat(), stat.S_ISDIR):
        raise ValueError("The job directory must be private and owned by the job user.")
    for filename in ("weekly-csv.log", "weekly-csv-errors.log"):
        flags = os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(directory / filename, flags, 0o600), "a") as log:
            if not private_info(os.fstat(log.fileno()), stat.S_ISREG):
                raise ValueError("Job logs must be private files owned by the job user.")
    path = directory / (label + ".plist")
    agent = {
        "Label": label,
        "ProgramArguments": [sys.executable, str(SCRIPT), "run", "--config", str(config.absolute())],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "StartInterval": 3600,
        "StandardOutPath": str(directory / "weekly-csv.log"),
        "StandardErrorPath": str(directory / "weekly-csv-errors.log"),
    }
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
        plistlib.dump(agent, output)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_subparsers(dest="command", required=True)
    run = mode.add_parser("run", help="Run one scheduled export check")
    prepare = mode.add_parser("prepare-launch-agent", help="Write a LaunchAgent property list")
    for command in (run, prepare):
        command.add_argument("--config", type=Path, required=True)
    prepare.add_argument("--job-directory", type=Path, required=True)
    prepare.add_argument("--label", default="dev.trunks.weekly-csv")
    args = parser.parse_args()
    try:
        if args.command == "prepare-launch-agent":
            print(prepare_launch_agent(args.config, args.job_directory, args.label))
            return 0
        settings = read_config(args.config)
    except (ValueError, OSError) as error:
        parser.exit(2, f"Cannot start the CSV job. {error}\n")
    environment = {**os.environ, **settings,
                   "TRUNKS_ENV": settings.get("TRUNKS_ENV", "report-job"), "TRUNKS_SUPABASE_API": "1",
                   "TRUNKS_STAFF_REPORT_JOB": "1"}
    environment.pop("TRUNKS_ENABLE_SIMULATED_BADGES", None)
    return subprocess.run(
        [sys.executable, "-m", "flask", "--app", "server", "export-weekly-staff-csv", "--scheduled"],
        cwd=ROOT, env=environment, check=False,
    ).returncode


if __name__ == "__main__":
    sys.exit(main())

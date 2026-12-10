"""Validate the staff database and Auth target before a service starts."""

import re
from urllib.parse import urlsplit

from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict


PILOT_PROJECT_REF = "nggdfbegihlthuaoiasz"
PROJECT_REF = r"[a-z0-9]{20}"
STAFF_MODES = {"development", "test", "production", "report-job"}
PRODUCTION_HOSTS = {"trunks.dev", "www.trunks.dev", "trunksbar.dev", "www.trunksbar.dev"}


def validate_staff_configuration(environment):
    """Return whether demo badges may be enabled for the verified target."""
    mode = environment.get("TRUNKS_ENV", "development")
    simulate = environment.get("TRUNKS_ENABLE_SIMULATED_BADGES") == "1"
    if mode not in STAFF_MODES:
        raise RuntimeError("Choose a valid TRUNKS_ENV for the staff service.")
    if simulate and mode != "test":
        raise RuntimeError("Simulated staff badges require test mode.")

    try:
        public_host = urlsplit(environment.get("TRUNKS_PUBLIC_URL", "")).hostname
        auth_host = urlsplit(environment["SUPABASE_URL"]).hostname or ""
        database = conninfo_to_dict(environment["TRUNKS_STAFF_DATABASE_URL"])
    except (ProgrammingError, ValueError):
        raise RuntimeError("Staff service URLs or PostgreSQL connection settings are invalid.") from None

    if public_host in PRODUCTION_HOSTS and mode != "production":
        raise RuntimeError("The public Trunks domain requires production staff mode.")

    expected_ref = environment.get("TRUNKS_STAFF_PROJECT_REF")
    test_branch = environment.get("TRUNKS_STAFF_TEST_BRANCH_REF")
    if test_branch and (
        mode != "test" or not re.fullmatch(PROJECT_REF, test_branch)
        or test_branch == PILOT_PROJECT_REF or expected_ref != test_branch
        or public_host not in {"localhost", "127.0.0.1", "::1"}
    ):
        raise RuntimeError("An isolated test branch requires test mode, matching explicit project references and a loopback public URL.")

    host = database.get("host", "")
    if (not host or "," in host or database.get("hostaddr") or database.get("service")
            or environment.get("PGHOSTADDR") or environment.get("PGSERVICE")):
        raise RuntimeError("Set a single explicit staff database host without a host address override or service alias.")

    auth_ref = re.fullmatch(rf"({PROJECT_REF})\.supabase\.co", auth_host)
    if host in {"localhost", "127.0.0.1", "::1"} or host.startswith("/"):
        if mode == "production" or expected_ref or (auth_ref and auth_ref[1] != PILOT_PROJECT_REF):
            raise RuntimeError("The local staff database is only allowed for isolated testing and development.")
        return simulate

    database_ref = re.fullmatch(rf"db\.({PROJECT_REF})\.supabase\.co", host.lower())
    if re.fullmatch(r"aws-\d+-[a-z0-9-]+\.pooler\.supabase\.com", host.lower()):
        database_ref = re.fullmatch(rf"[^.]+\.({PROJECT_REF})", database.get("user", ""))
    if not auth_ref or not database_ref or auth_ref[1] != database_ref[1]:
        raise RuntimeError("Supabase Auth and the staff database must use the same project.")

    project_ref = auth_ref[1]
    if expected_ref and expected_ref != project_ref:
        raise RuntimeError("The staff connection settings do not match the configured project reference.")
    if mode == "production":
        if not expected_ref or project_ref == PILOT_PROJECT_REF:
            raise RuntimeError("Production requires the reference of a separate Supabase project.")
    elif project_ref != PILOT_PROJECT_REF and test_branch != project_ref:
        raise RuntimeError("Use Trunks Bar Pilot for hosted staff testing.")
    return simulate

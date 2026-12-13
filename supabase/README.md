# Trunks staff pilot

Use a dedicated Supabase test project and synthetic employee records. Apply
`staff-foundation.sql` to the empty project database. The schema uses the
project's `auth.users` table and keeps staff tables in `trunks_staff`.
Apply `staff-backend-role.sql` as a database administrator, then grant the
`trunks_staff_backend` role to a dedicated database login for Flask. Use that
login's connection string. The role can append to the audit log and has no
audit update or delete grant.
Apply `staff-extension-schema.sql` to move the scheduling extension from
`public` to the private extension schema.
Apply `staff-owner-sessions.sql` before starting the Owner Console backend.
Apply `staff-owner-pin.sql` before enabling PIN-only owner sign-in.
Apply `staff-timecard-breaks.sql` before deploying the break controls and
missed timecard editor. The migration adds two nullable break timestamps and
preserves saved timecards. Run `scripts/check_staff_schema.sh --correction-race`
and `scripts/check_staff_schema.sh --export-ui` against disposable PostgreSQL
to verify punches, owner corrections, and reports.
Apply `staff-coverage-lock-order.sql` to existing staff databases before deploying
the coverage concurrency update. This replaces the three coverage functions so
schedule changes and employee responses acquire schedule/offer locks in the same
order. Run `scripts/check_staff_schema.sh --coverage-races 100` in the local test
environment to exercise cancellation, competing responses and owner decisions.
Apply `migrations/20261210053415_coverage_owner_notification_locks.sql` after the
coverage and correction lock updates on an existing database. It changes only
the owner-row lock in `assign_shift`, `change_shift` and `decide_coverage` to
`FOR NO KEY UPDATE`. Owner writes still serialize, while employee notifications
can complete their foreign-key key-share checks. A function-body hash guard
rejects an unexpected baseline; repeated application of the intended definitions
is safe. The hosted Trunks Bar Pilot applied this exact migration and read back
all three body hashes and unchanged grants on December 9, 2026 Pacific.

The SQL files above are the existing manual baseline. The timestamped migration
directory currently contains this incremental patch, not a complete empty-project
bootstrap. Do not run an unreviewed migration-history pull or push to replace that
baseline: historical hosted role-provisioning statements can contain private
credentials. Keep credentials outside Git. The employee offer-withdrawal API uses
the existing tables and restricted backend grants and needs no additional schema
change. Its application deployment is separate from the hosted lock patch.
Apply `staff-correction-lock-order.sql` before deploying the concurrent punch
and correction update. Corrections lock the employee before the timecard, and
the owner lock permits foreign-key checks needed by checkout notifications.
Run `scripts/check_staff_schema.sh --punch-races 100` with the local test Python
environment. Both SQL updates are transactional and can be reapplied.
Apply `staff-employee-setup.sql` before enabling employee setup and PIN resets
in the updated app.
Apply `staff-demo-badge-sessions.sql` before enabling simulated badges. It
replaces existing unlinked demo sessions with credential-bound sessions on
the next sign-in. Disabling a demo badge revokes the sessions it issued,
while employees can continue using their PIN.

Supabase verifies the owner's sign-in and the browser receives a Trunks session
that expires after at most 30 minutes. Signing out revokes the current Trunks
session. Separately signed-in tabs have separate sessions. Supabase Auth can
also end an associated Trunks session by removing the underlying Auth session.
In the Supabase Email provider settings, verify **Prevent use of leaked
passwords** before enrolling production owners. This setting was enabled and
verified separately on Trunks Bar Pilot. [Supabase password security](https://supabase.com/docs/guides/auth/password-security)

Use a direct or session-mode connection for the pilot and verify the database
accepts the connection's PostgreSQL timeout options.

Create a test owner in Supabase Auth, then add a matching active
`trunks_staff.owner_users` row with that Auth user's UUID and the pilot
organization's UUID. Create the organization in `trunks_staff.organizations`
with timezone `America/Los_Angeles`.

Set these values in the private Flask service environment:

| Variable | Value |
| --- | --- |
| `TRUNKS_SUPABASE_API` | `1` to register the pilot routes |
| `TRUNKS_STAFF_ONLY` | `1` on a dedicated staff host: `/` redirects to the protected console, `/healthz` is public, legacy staff and customer routes return 404 |
| `SUPABASE_URL` | The test project’s HTTPS origin |
| `SUPABASE_ANON_KEY` | The test project's publishable key or legacy anon key |
| `TRUNKS_STAFF_DATABASE_URL` | The test project's server-side PostgreSQL connection string, with a trusted CA configured for hostname verification |
| `TRUNKS_STAFF_PIN_LOOKUP_KEY` | A stable random secret of at least 32 bytes. Changing it requires resetting enrolled PINs |
| `TRUNKS_ENV` | Use `test` for the pilot and `production` for the approved production staff service |
| `TRUNKS_STAFF_PROJECT_REF` | Required in production. Use the separate production project's reference |
| `TRUNKS_STAFF_TEST_BRANCH_REF` | Operator-only opt-in for a reviewed data-less Supabase branch. Requires `TRUNKS_ENV=test`, the same explicit `TRUNKS_STAFF_PROJECT_REF`, matching Auth/database references and a loopback `TRUNKS_PUBLIC_URL`. Never set on production |
| `TRUNKS_ENABLE_SIMULATED_BADGES` | Set to `1` together with test mode to show the simulated badge form |
| `TRUNKS_STAFF_OWNER_ID` | Supabase Auth UUID of the active staff owner. Required on the production web service |
| `TRUNKS_STAFF_OWNER_EMAIL` | Email of the same Supabase Auth account. Required on the production web service |
| `TRUNKS_STAFF_OWNER_AUTH_PASSWORD` | Generated service password of 24–72 bytes for that account, stored in the web service's private secrets. Required on the production web service |

The service checks the project reference in the Auth URL and in the direct or
session pooler database connection before opening connections. Hosted testing
uses Trunks Bar Pilot. Production requires a separate project and keeps simulated
badge routes disabled. [Supabase connection formats](https://supabase.com/docs/guides/database/connecting-to-postgres)

For an isolated hosted branch rehearsal, create a preview branch with **no data**,
verify its project reference and empty staff/Auth tables, and apply candidate
migrations there. The branch opt-in above permits the actual Flask service to run
only on a loopback public URL. It does not change the default Pilot restriction
or permit simulated badges in production. Use a separate restricted, expiring
database login and synthetic Auth accounts. Keep its credentials outside the
repository, reports and public build; delete the disposable branch after the
rehearsal to end its lifetime. Branch creation may incur usage charges through
Supabase's confirmation flow.

The database client enforces `sslmode=verify-full`. Supply the official Supabase
CA certificate through `sslrootcert=/absolute/path/to/prod-ca-2021.crt` in the
server-side connection string, or `PGSSLROOTCERT` pointing to that file. The
system web-browser CA bundle alone did not validate the tested database
certificate. Download the certificate through the official
[Supabase SSL documentation](https://supabase.com/docs/guides/platform/ssl-enforcement)
or its linked vendor download; keep hostname verification enabled. This is a
public trust certificate, not a database password or API key. Do not substitute
`sslmode=require` to work around a verification failure.

### Owner PIN sign-in

For a PIN-only pilot, set the three staff-owner values on the test web service.
Apply the staff owner PIN migration and run the following in a trusted
operator shell with `TRUNKS_STAFF_ADMIN_DATABASE_URL` temporarily set to the
matching project's administrator connection.

Migration `20261209153306_trunks_staff_owner_pin` is recorded on Trunks Bar
Pilot. The hosted smoke test used a temporary PIN and removed it after
verification. Permanent enrollment and web deployment are separate steps.

```sh
flask --app server reset-staff-owner-pin
```

The command prompts privately for a randomly chosen 7–12 digit PIN. It saves
a salted hash and revokes previous Owner Console sessions in one transaction.
Keep the administrator connection in the operator shell. The running web
service only needs its dedicated staff database login. The weekly CSV job
uses its reporting configuration without the owner Auth password.

Serve the private app over HTTPS. On `/api/staff/owner/console`, use the owner
PIN. Supabase verifies the configured Auth account before an owner session is
issued. Eight submitted PIN attempts within a minute trigger a brief wait,
shared across app instances. PIN resets also reject any sign-in that started
with the previous PIN. Unconfigured development and test services continue
to use the enrolled test owner's Supabase Auth credentials.

### Add a pilot employee

Add a demo employee and
select **Create setup code** in the Employees section. Give the code to the
employee privately. On `/api/staff/team/clock`, the employee selects **Set up
your PIN**, enters the code, and chooses their PIN. Codes expire after 24
hours. Creating another code replaces the previous one. Completing setup
revokes the employee's old PIN and current Team Clock sessions. The owner can
also use **Set PIN directly** for an immediate reset.

Deploy the owner JavaScript and API together. PIN reset and setup-code creation
now submit the selected employee's opaque `access_version` from the overview.
The backend checks it while holding the employee lock. If another owner resets
access or the employee redeems a setup code first, the stale form receives a
conflict and offers **Refresh employee access**. Review the refreshed selection
before trying again. Credential hashes are never returned in the overview.
This change needs no additional database migration.

Migration `20261209150829_trunks_staff_employee_pin_setup` added the setup code
expiration and index to Trunks Bar Pilot. The pilot app still needs
deployment. The ACR122U hardware and NFC bridge are deferred.

Confirm that the owner overview lists the test employee, then verify sign-in,
clock-in, clock-out, tip submission, repeat submissions, and PIN reset. Compare
the test timecard, tip report, and audit entries in PostgreSQL. The existing
Owner Console and Team Clock still use SQLite. The pilot requires further
workflow and policy checks before any real employee data is used.

If a punch response is lost and the Team Clock tab reloads, sign in again
in the same tab. **Check your last punch** uses your own recent records to
show a saved punch or an unconfirmed result before offering another action.
Any missing earnings can be entered again. The tab keeps a short-lived
record reference, with PINs, sessions, and tip amounts kept out of storage.

In the pilot Owner Console, **Staff system status** shows when the staff
database was checked, the last confirmed employee punches for the owner's
organization, and its latest saved weekly CSV. Use **Refresh overview** to
check again. If an employee reports an unconfirmed punch, look up that
employee and shift in **Timecards and reported tips** before correcting it.
For a server error, use the displayed support reference to find the matching
`staff_request_failed` event in the private server logs. The log records the
request identifier, endpoint, and status code. Physical reader availability
is checked at the kiosk.

Run `bash scripts/check_staff_schema.sh` with the PostgreSQL tools on your PATH
to check fresh setup, repeat application, and default staff privileges in an
isolated local instance. The check substitutes a minimal Auth schema and
does not contact your hosted Supabase project.

To include synthetic bartender, barback, and security accounts, install
`requirements.txt` in a virtual environment and run
`TRUNKS_CHECK_PYTHON=.venv/bin/python bash scripts/check_staff_schema.sh --demo-sign-ins`.
This applies the schema to a disposable database. The check covers PIN and
simulated card, keyfob, and QR sign-in, duplicate punches, disabled-badge
session revocation, and retained timecards after deactivation.

For a busy-shift rehearsal, run the same command with `--punch-load` and omit
`--demo-sign-ins`. It signs in 50 synthetic employees, retries every clock-in
and clock-out, and checks the stored timecards, reported amounts, and audit
events. The default limit is 24 parallel calls. Pass `--punch-load 4` to match
the thread count in `gunicorn_render.py`. The rehearsal reports local API
response times and test-process peak memory. The PIN limiter counts failed
sign-ins and continues to enforce the eight-failure window for a shared client
address. A busy shift of successful PIN sign-ins does not consume that window.

Run the local check with `--correction-race` to rehearse competing owner edits
and an employee clock-out. If an owner closes a timecard before the earnings
arrive, the employee can use **Report earnings** for the earlier date shown in
Team Clock, even after starting a new shift. Apply the updated
`staff-foundation.sql` to the pilot database before releasing the recovery
flow. The updated API checks for a saved report before it confirms an earnings
submission.

The hosted Trunks Bar Pilot records the function update as migration
`20261209142301_trunks_staff_earnings_after_correction`. The migration updates
`trunks_staff.clock_out` and keeps the existing execute permissions. The local
application still needs to be deployed to serve the updated Team Clock to staff.

## Backup and recovery

### Rehearse locally

```sh
TRUNKS_CHECK_PYTHON=.venv/bin/python bash scripts/check_staff_schema.sh --restore-check
```

The rehearsal uses a private local PostgreSQL cluster and synthetic data. It
backs up `trunks_staff`, simulates an incorrect timecard correction and tip
edit, then restores into a second database. It compares the saved rows and
checks that the recovered Owner Console API returns the original CSV. The
Team Clock API checks that a fresh sign-in can recover an open shift and retry
a clock-out without writing a duplicate. A staff-schema-only dump references
Supabase Auth user IDs, so the rehearsal creates matching synthetic Auth
accounts in the restore target. The dump omits owner and employee app sessions.

A separate rehearsal used a read-only snapshot of the hosted Trunks Bar Pilot
as the source and an isolated PostgreSQL 17.12 instance as the target. Row
data, restricted grants, and the Owner Console CSV matched. A fresh synthetic
employee PIN resolved to the original employee. For this staff-schema-only
restore, the local Auth fixtures reproduced the IDs referenced by staff rows.
Use the managed restore process for recovering the full project and its Auth
data.

### Recover a hosted staff service

1. Identify the affected Supabase project and the last known good time in its
   **Database Backups** dashboard. Record the restore point and preserve the
   current database for comparison. New timecards or corrections recorded
   after that point need reconciliation before switching the staff service.
   [Supabase database backups](https://supabase.com/docs/guides/platform/backups)
2. Rehearse in a separate private environment with synthetic data. For a hosted
   restore to another project, check how the restore handles database jobs and
   reconnect the target's Auth settings and API keys before testing sign-in.
   [Supabase restore to a new project](https://supabase.com/docs/guides/platform/clone-project)
3. Restore the staff deployment's correct `SUPABASE_URL`, publishable key,
   database connection, and original `TRUNKS_STAFF_PIN_LOOKUP_KEY` from the
   server's secret store. The weekly CSV files and their checkpoint live on the
   private report volume and need their own backup.
4. For a full project restore, revoke restored staff app sessions before
   reopening the service. Verify a new owner sign-in, one worker's current PIN,
   rejection of an old PIN and a disabled account, corrected records and their
   audit history, schedules, and the matching export. Reconcile work recorded
   after the restore point with the owner before using live timecards again.

## Weekly timecard CSV

The pilot's Owner Console has a **Last completed week** shortcut. Apply any
employee, role or status filters to that view, then download its CSV or print
the same records in the Pride Ledger layout.

For unattended exports, run the following command under the staff backend's
service account in its configured environment:

```sh
flask --app server export-weekly-staff-csv
```

Set `TRUNKS_STAFF_REPORT_OWNER` to the active reporting owner's UUID and
`TRUNKS_STAFF_REPORT_DIR` to a separate private directory for that organization,
outside the public site and outside synced or shared folders. The command is
available when the Supabase staff API is configured. Its output directory
must be owned by the service account with mode `0700`; the report uses mode `0600`.

The command generates the previous completed Monday–Sunday week in Pacific
time. A successful rerun replaces that week's file atomically. A failed rerun
leaves an existing file intact and exits with an error. A week with no timecards
produces a file containing column headers only. Amounts are decimal numbers in
USD, blank earnings are distinct from zero, and shifts belong to the Pacific
day on which they started. An export is a record copy; keep database backups
for restoring the underlying shifts and audit history.

### Archive reports automatically

Run the same command with `--scheduled` from an hourly scheduler. A week
becomes eligible Monday at 6 AM Pacific. Each check saves the oldest week due.
A private checkpoint tracks progress, so a multi-week outage is caught up
one week per check. A report that already reached disk is kept if the job is
interrupted while updating the checkpoint. Both files live in the reporting
owner's private organization directory. Keep the checkpoint with the archives
when moving or restoring that directory.

New scheduled exports also keep a private `.weekly-YYYY-MM-DD.json` journal in
that directory. It records the deterministic weekly key, attempt count, status,
timestamps, row count, filename and SHA-256 of the saved snapshot. Pending files
are not offered as downloads. After abrupt termination, the next check recovers
an atomically published CSV before advancing the checkpoint. A complete journal
is accepted only when its saved file matches the checksum. Missing or damaged
completed files require restoration from backup; retry never replaces them with
newer timecard data.

In the Owner Console, open **Saved reports and export status**. Select **Refresh
saved reports** to check progress, or **Retry … export** after a failure or
interruption. Manual retries and scheduled jobs use the same private lock. If
another job is active, the owner receives a wait-and-refresh instruction. Saved
archives remain unchanged after later corrections. Use the Timecards filters for
an updated report. Back up the CSV, journal and checkpoint together, and ensure
the web service and scheduler use the same durable private volume. These files
are not stored automatically in Supabase database backups.

On the first successful organization lookup, the job starts after the newest
archive it finds, or with the latest eligible week for a new archive directory.
Earlier gaps remain available through the Owner Console's date filters. Use
those filters for a fresh report after corrections are entered.

When the web service points `TRUNKS_STAFF_REPORT_DIR` at the same private volume
and runs under the same service account, the Owner Console shows **Weekly CSV
archive**. It lists the most recent 12 saved weeks for the signed-in owner's
organization. Older files remain on the private volume for retention and recovery.

On macOS, use the same Python environment that runs the Flask service. Create a
mode-0600 JSON configuration with the following keys and the private values
from your service environment. Use absolute paths and a pre-existing, private
`TRUNKS_STATE` directory.

```text
TRUNKS_STATE
SUPABASE_URL
SUPABASE_ANON_KEY
TRUNKS_STAFF_DATABASE_URL
TRUNKS_STAFF_PIN_LOOKUP_KEY
TRUNKS_STAFF_REPORT_OWNER
TRUNKS_STAFF_REPORT_DIR
```

For an approved production reporting job, also set `TRUNKS_ENV` to `production`
and provide the matching `TRUNKS_STAFF_PROJECT_REF`. The job uses the same
database target validation as the staff service and disables simulated badges.

Prepare and load the LaunchAgent from the repository root. Replace the example
configuration and working-directory paths before running the commands.

```sh
python scripts/staff_csv_job.py prepare-launch-agent \
  --config "/absolute/private/staff-csv.json" \
  --job-directory "/absolute/private/weekly-csv-job"
mkdir -p "$HOME/Library/LaunchAgents"
cp -n "/absolute/private/weekly-csv-job/dev.trunks.weekly-csv.plist" "$HOME/Library/LaunchAgents/"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/dev.trunks.weekly-csv.plist"
launchctl print "gui/$(id -u)/dev.trunks.weekly-csv"
```

The job checks when loaded and once an hour while the user session is running.
Review its private `weekly-csv-errors.log` if a week is missing. To stop the
current job, use `launchctl bootout "gui/$(id -u)/dev.trunks.weekly-csv"`.
Move its installed property list out of `~/Library/LaunchAgents` to keep it
from reloading on the next login. Saved reports stay in the archive.

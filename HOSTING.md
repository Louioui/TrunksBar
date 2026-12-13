# Hosting trunksbar.dev

## Current choice: free public website

Vercel publishes `public-dist` using `vercel.json`. The build copies only the
customer snapshot in `public-site` and the public artwork in `assets`. Owner
Website settings use published Supabase revisions through narrow rewrites to
the staff service; a draft save does not change the guest site. Event detail
pages and calendar files are rendered from the published revision. The Owner
Console and Team Clock are not included in the static build. Group inquiries
on the public site still use the bar's phone number while the staff database
holds synthetic pilot records. See [owner website controls](docs/owner-website-controls.md).

To regenerate the checked-in customer fallback snapshot, run:

```sh
python3 scripts/export_public.py --state /absolute/path/to/local/state
node scripts/build_public.cjs
```

Review and commit the new public snapshot, then deploy it to Vercel. The export
copies public menu/event content from a temporary database snapshot; it never
publishes employee accounts, timecards, credentials, or the database itself.
The public schedule uses the visitor's device clock in Pacific time. It does
not poll the local owner console. Regenerate the snapshot for new event dates.

The public build validates customer page paths and rejects private export or
backup files, hidden configuration files, symbolic links and recognizable
privileged credentials before replacing the previous output. Run
`python tests/public_site_browser_check.py` after building to check the local
customer routes, menu/events/contact links, responsive gallery, failed and
stalled photo recovery, and selected private-resource boundaries. This requires
Playwright and Chrome in the test environment; evidence is saved outside the
repository. The local server check does not verify the deployed Vercel site.

## Optional future full-system hosting

### Free owner usability trial

The user selected a free synthetic-record trial on December 9, 2026. The
reviewable configuration is `deploy/render-staff-pilot.yaml`: one free Oregon
Flask service, four Gunicorn threads, Supabase Pilot, dedicated staff routing,
PIN-only owner configuration, no simulated badge form, and automatic deploys off.
It is live at `https://trunks-staff-pilot.onrender.com` (Render service `srv-dcd0tb29lscs73dk2ul0`). Private values were imported into Render after user confirmation; they are not in this repository.
Set `TRUNKS_PUBLIC_URL` to the actual HTTPS address Render assigns.

The trial uses the verified IPv4 session pooler `aws-1-us-west-1.pooler.supabase.com:5432` with a project-suffixed restricted login and TLS `verify-full`. The direct database address is IPv6 and is not the selected Render connection.

Use a dedicated restricted database login and synthetic owner organization;
keep the stable PIN lookup secret and owner Auth service password in Render's
private environment. Install the reviewed coverage/correction lock SQL before
the updated backend serves the Pilot. Do not use branch rehearsal credentials.
The CA in `config/supabase-ca.crt` is Supabase's public root certificate,
SHA-256 `700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7`;
it is not a private key. Database hostname verification remains mandatory.

Owner: `/api/staff/owner/console`. Employee: `/api/staff/team/clock`.
The customer domain remains on Vercel. Staff data APIs require authorization.

The free host can sleep and has an ephemeral filesystem. Do not set
`TRUNKS_STAFF_REPORT_DIR` or install scheduled archive jobs for this trial.
Current filtered CSV and Pride Ledger downloads remain available; saved weekly
archives are disabled by configuration, as selected by the user. Supabase
retains test employees, schedules, timecards, earnings and audit history across
web restarts. Actual hosted sign-in, a synthetic punch/tip workflow, phone/desktop CSV/PDF downloads, private route denials and restart persistence all passed on December 9. See `RELEASE-READINESS.md`. This limited trial is
not approval for collecting real employee records or full production readiness.

The older paid SQLite Blueprint below is retained for reference; do not apply
it for this free Supabase trial.

Deployment status: configuration prepared; hosting has not been provisioned and
the domain has not been pointed at a live service.

## Deployment

Use the Render Blueprint in `render.yaml` for the complete Flask app. It creates
one paid Starter web service and a 1 GB persistent disk. Review Render's current
monthly quote before provisioning. The domain registration stays at Vercel.

1. Import `https://github.com/Louioui/TrunksBar` as a Render Blueprint on `Master`.
2. Enter a new private 7–12 digit `TRUNKS_OWNER_PIN` when prompted. Do not reuse
   the development PIN posted in chat. The production database starts fresh;
   local preview data is not uploaded.
3. Deploy and confirm the service becomes healthy. Keep one service instance;
   SQLite and the session/PIN files are stored under `/var/data/trunks`.
4. Add `trunksbar.dev` as a custom domain on the Render service. Copy the exact
   DNS target Render supplies into Vercel DNS. Preserve unrelated DNS records.
5. Wait for Render to verify the domain and issue its HTTPS certificate.
6. Verify `/`, `/staff`, `/owner/team`, and `/team-clock` on the domain. Sign in,
   add a sample employee, schedule a shift, save a sample punch, restart the
   service, and verify the same record persists before using real records.

`gunicorn_render.py` trusts Render's managed ingress for the HTTPS scheme.
Use it only behind that ingress. Leave `TRUNKS_TRUST_LOOPBACK_PROXY` unset.
Automatic deploys are off so changes can be tested before a production release.
Disk-backed deployments can briefly interrupt service during restarts.

The Blueprint sets `TRUNKS_ENV=production`. When enabling the Supabase staff
service in production, provide `TRUNKS_STAFF_PROJECT_REF` for its separate
production project, use that project's Auth URL and database connection, and
enroll its Owner Console PIN before switching staff to the production service.
Set `TRUNKS_ENV=test` for a separate hosted pilot deployment.
[Staff service configuration](supabase/README.md)

## Backups and operation

Run `flask --app server backup` in the service shell before releases and daily.
Keep integrity-checked snapshots in private off-host storage as described in
`OWNER-GUIDE.md`; a disk snapshot alone is not a verified database backup.
Automated daily backup delivery still needs to be configured and restored in
a test environment before real employee records are collected.

Run the NFC bridge on the physical kiosk Mac with
`python3 nfc_bridge.py --origin https://trunksbar.dev`. The reader remains local
to that computer. It does not run on the hosting service.

For forgotten owner PINs use the documented `reset-owner-pin` command in the
hosting shell. This writes a password hash on the persistent disk; changing
the environment variable alone does not replace an existing reset PIN hash.

## Separate production staff service (not provisioned)

The inactive template in `deploy/render-staff-production.yaml` is for a separate
paid service. The pilot continues to serve the staff domains. Keep guest
inquiries phone-only and keep real staff records out of the pilot.

1. Confirm pricing before provisioning the new Supabase project and Render
   service. Use the new project reference, URL, public client key, verified
   database CA, and a dedicated backend login. Keep private settings in the
   hosting provider. Never copy test data or pilot credentials.
2. Apply the empty-project baseline in `supabase/README.md` in the order
   exercised by `scripts/check_staff_schema.sh`, without its test roles,
   stub Auth schema or test records. Include the updated column-level POS
   correction grant in `staff-backend-role.sql`. Apply the website content
   and inquiry rate-limit migrations after the backend role exists.
3. Configure the production organization and matching Supabase Auth owner
   account. Enroll a fresh owner PIN privately with `reset-staff-owner-pin`
   as described in the Supabase instructions. Only the PIN is entered in
   the console. No admin database connection belongs in the web service.
4. Validate the service on its own HTTPS URL with disposable records. Check
   owner sign-in, employee setup, clock-in/out, both POS roles, corrections,
   CSV and PDF output, restart persistence, and a backup restore. Verify the
   weekly archive arrangement separately. This template has no persistent
   filesystem or archive job.
5. After acceptance, move the owner and team domains together, verify both
   launch routes, and verify the customer content and event rewrites on
   trunksbar.dev. Retain the previous routing information for rollback.
   Enable the two inquiry flags only after testing the new guest data path.

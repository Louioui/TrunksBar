# Hosting trunksbar.dev

## Current choice: free public website

Vercel publishes `public-dist` using `vercel.json`. The build copies only the
customer snapshot in `public-site` and the public artwork in `assets`.
The owner console and Team Clock continue to run locally. Group inquiries on
the public website use the bar's phone number instead of an online form.

To republish local owner changes, run:

```sh
python3 scripts/export_public.py --state /absolute/path/to/local/state
node scripts/build_public.cjs
```

Review and commit the new public snapshot, then deploy it to Vercel. The export
copies public menu/event content from a temporary database snapshot; it never
publishes employee accounts, timecards, credentials, or the database itself.
The public schedule uses the visitor's device clock in Pacific time. It does
not poll the local owner console. Regenerate the snapshot for new event dates.

## Optional future full-system hosting

Deployment status: configuration prepared; hosting has not been provisioned and
the domain has not been pointed at a live service.

## Deployment

Use the Render Blueprint in `render.yaml` for the complete Flask app. It creates
one paid Starter web service and a 1 GB persistent disk. Review Render's current
monthly quote before provisioning. The domain registration stays at Vercel.

1. Import `https://github.com/Louioui/TrunksBar` as a Render Blueprint on `Master`.
2. Enter a new private 8–12 digit `TRUNKS_OWNER_PIN` when prompted. Do not reuse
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

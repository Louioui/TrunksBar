# Trunks Bar staff guide

Open the Trunks homepage and choose **Staff desk** in the footer. Using the staff link on the same site guests visit keeps your changes and their QR menu on the same server.

- **Drink menu.** Open a drink, edit the name or price, and select **Save drink**. Clear **Published** to hide it temporarily. Use **Add drink** for a new item.
- **Happy hour.** Choose the daily start and end times in Pacific time and save. Use **Turn on** or **Turn off** to change the public Happy Hour indicator for the current shift. The choice clears at closing and applies only while the bar is open. Select **Use daily schedule** to return to the saved hours immediately.
- **Events.** Select **Add event** and enter the start and end dates in Pacific time. Open **Change artwork** for staff picks in each theme. Choose **Animated artwork** for moving scenes or **Full library** to browse every design. Selecting a thumbnail updates the preview. Check **Published** and choose **Save event** when ready. **Repeat every year** rolls the dates forward. **Feature on homepage** promotes the earliest upcoming event with that option checked.
- **Group inquiries.** Open an inquiry to see the request and the email address to reply to. Confirm availability with the guest directly. An inquiry does not reserve a space.
- **If two people edit the same item.** The staff desk shows the saved values and keeps your draft. Review both before saving again. If you selected a new event image, select it again before submitting.
- **QR menu.** Download the menu QR from the homepage footer. After launch, scan a print proof from a phone on cellular data before printing copies. Menu edits keep the same QR link.

## Launch checklist

1. Use Python 3.11 or later. Install with `python -m pip install -r requirements.txt` in the service environment. Run Gunicorn from this directory with `server:app` behind an HTTPS reverse proxy. Keep SQLite on a persistent volume attached to a single app instance. Set `TRUNKS_STATE` to a private folder on that volume and `TRUNKS_PUBLIC_URL` to the final HTTPS origin with no trailing path.
   For a reverse proxy running on the same host, bind the app to loopback, have the proxy replace `X-Forwarded-For` with the verified client address, and set `TRUNKS_TRUST_LOOPBACK_PROXY=1`. Leave it unset for other setups until the hosting provider confirms how the app receives the real client address.
   Allow at least 5 MB of request body on `/staff` so a 4 MB event poster and its form fields reach the app. In nginx, set `client_max_body_size 5m;` inside `location = /staff` and use the same upstream and forwarded headers as the other routes.
   If nginx runs without root, set `client_body_temp_path` to a directory writable by its service account.
2. Run `flask --app server reset-password` using the production environment and hand the new password to the owner privately. The app supports one shared staff login. Give the owner separate accounts only if different access levels are needed.
3. Configure the mail provider’s STARTTLS endpoint with `TRUNKS_SMTP_HOST`, `TRUNKS_SMTP_PORT` (defaults to 587), `TRUNKS_SMTP_USER`, `TRUNKS_SMTP_PASSWORD`, `TRUNKS_MAIL_FROM`, and `TRUNKS_MAIL_TO`. Use a verified sender and the inbox approved by Trunks. Schedule `flask --app server retry-inquiry-mail` every minute under the service account with the app environment. The staff desk receives inquiries immediately. The scheduled command sends new notifications and retries failed deliveries. Submit a test inquiry and check both the staff desk and the inbox after the scheduled run.
   If two runs overlap, the second reports that delivery is already running. Keep the scheduler pointed at the same private `TRUNKS_STATE` folder as the web app.
4. Schedule `flask --app server backup` daily under the service account with the same environment. A successful run prints the path to an integrity-checked SQLite snapshot in `TRUNKS_STATE/backups`. Copy completed snapshots to private off-host storage under the venue’s retention policy. Use the restore drill below to check a snapshot before relying on it.
5. Confirm hours, prices, holiday events, the Google listing and inquiry details with Trunks. Add the public domain in Search Console, submit `/sitemap.xml`, and update the website URL on the authorized Google Business Profile. Scan the production QR, check social previews, and confirm event times in an imported calendar.
6. Agree on the launch date and the proposed 30-day support window with Trunks. Record the contact for menu, event, and inquiry issues during that period.

## Verify a backup restore

1. Give the service account a new private directory on a separate volume. Copy a completed snapshot into that directory as `bar.sqlite`, keeping its owner-only permissions. Keep the original state directory available for rollback.
2. Start a separate loopback instance with `TRUNKS_STATE` set to the restore directory. Leave SMTP unconfigured and use a temporary staff password for the drill.
3. Check a known price on `/menu`, a saved event and its poster, the daily happy-hour times, and a known inquiry in `/staff`. Staff must sign in again. Restored state uses the saved daily schedule and delivery retries start empty. Review any inquiries received after the backup timestamp separately.
4. Stop the drill instance. For an approved production recovery, point the service at the verified restore directory during a maintenance window, confirm sign-in and the public pages, and switch back to the previous directory if the checks fail.

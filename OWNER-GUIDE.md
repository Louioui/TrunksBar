# Trunks Bar staff guide

Open the [local staff desk](http://127.0.0.1:4180/staff) and sign in. The initial preview password is in the staff-password file in the server’s private data folder.

- **Drink menu.** Open a drink, edit the name or price, and select **Save drink**. Clear **Published** to hide it temporarily. Use **Add drink** for a new item.
- **Happy hour.** Choose the start and end times in Pacific time and save. The public homepage shows the green indicator during the saved hours.
- **Events.** Select **Add event**, enter the actual start and end dates in Pacific time, and choose a poster color. Select **Published** to show it publicly. **Repeat every year** rolls the same dates forward. **Feature on homepage** promotes the earliest upcoming event with that option checked.
- **Group inquiries.** Open an inquiry to see the request and the email address to reply to. Confirm availability with the guest directly. An inquiry does not reserve a space.
- **QR menu.** Download the menu QR from the homepage footer. After launch, scan a print proof from a phone on cellular data before printing copies. Menu edits keep the same QR link.

## Launch checklist

1. Set up a production Python WSGI service such as Gunicorn behind an HTTPS reverse proxy. Run it from this directory with `server:app`. Keep SQLite on a persistent volume attached to a single app instance. Set `TRUNKS_STATE` to a private folder on that volume and `TRUNKS_PUBLIC_URL` to the final HTTPS origin with no trailing path. Forward the real client address from the trusted proxy if using per-client login throttling. The default throttles by the address visible to Flask.
2. Run `flask --app server reset-password` using the production environment and hand the new password to the owner privately. The app supports one shared staff login. Give the owner separate accounts only if different access levels are needed.
3. Configure the mail provider’s STARTTLS endpoint with `TRUNKS_SMTP_HOST`, `TRUNKS_SMTP_PORT` (defaults to 587), `TRUNKS_SMTP_USER`, `TRUNKS_SMTP_PASSWORD`, `TRUNKS_MAIL_FROM`, and `TRUNKS_MAIL_TO`. Use a verified sender and the inbox approved by Trunks. Submit a test inquiry and check both the inbox and staff desk.
4. Schedule `flask --app server backup` daily under the service account with the same environment. It writes a consistent SQLite snapshot in the private data folder. Copy snapshots to private off-host storage under the venue’s retention policy, and verify a restore on a separate volume.
5. Confirm hours, prices, holiday events, the Google listing and inquiry details with Trunks. Add the public domain in Search Console, submit `/sitemap.xml`, and update the website URL on the authorized Google Business Profile. Scan the production QR, check social previews, and confirm event times in an imported calendar.
6. Agree on the launch date and the proposed 30-day support window with Trunks. Record the contact for menu, event, and inquiry issues during that period.

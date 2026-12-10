# Install the Trunks staff apps

Open the Owner Console or Team Clock in Chrome or Edge. Expand **Use as an app** for installation help. When the browser offers installation, an **Install Trunks…** button appears. Install each app separately; each has its own name, icon, and launch address.

- Owner: `https://trunks-staff-pilot.onrender.com/api/staff/owner/console`
- Team: `https://trunks-staff-pilot.onrender.com/api/staff/team/clock`
- NFC kiosk: start the local bridge, then open `http://127.0.0.1:8765/clock` on that Mac.

Safari on a supported Mac offers **File → Add to Dock**. On iPhone or iPad, use **Share → Add to Home Screen**. Installation wording and availability depend on browser and operating system.

The NFC Kiosk includes an **Enter full screen** button. Exit with Escape or the same button. It is a convenience view, not an operating system lock. The local bridge must be running before launching the kiosk app. Installing it does not start the bridge automatically.

Apps still require sign-in. Sessions stay in memory and end on reopening. Internet is required to sign in, view records, and save changes. The service worker caches only a generic connection notice. It does not cache staff dashboards, scans, PINs, tokens, exports, reports, or API responses, and does not queue punches offline.

Updates never force a reload. Finish any current work, close all windows of that Trunks app, and reopen. An update notice appears when a new worker is waiting. Check a timecard before retrying a punch after an interrupted response.

The customer website has no staff app manifest or registration. The two hosted apps have separate identities and scopes. The kiosk app uses its separate loopback origin.

# Trunks Bar owner and team guide

The customer website is [trunksbar.dev](https://trunksbar.dev). Trunks IT supplies separate private bookmarks for the Owner Console and Team Clock. The pilot paths on that private staff service are `/api/staff/owner/console` and `/api/staff/team/clock`. Keep the owner bookmark in the owner's browser profile and the Team Clock bookmark at the shared station.

The release test decision and remaining launch work are recorded in [RELEASE-READINESS.md](RELEASE-READINESS.md). This guide describes the current Supabase pilot. The [legacy SQLite guide](docs/legacy-sqlite-owner-guide.md) is retained for IT maintaining an older installation.

## Owner sign-in and employee access

Use the owner PIN supplied privately by Trunks IT. Owner PINs have 7–12 digits; employee personal PINs have 6–12 digits. Staff never need the owner's PIN.

Under **Employees**, enter the employee's name and role, then select **Add employee**. The system assigns an ID automatically. If two employees share a name and role, use a middle initial or preferred name to tell them apart. A personal PIN can be set directly or the owner can give the employee a private setup code. On Team Clock, the employee opens **Set up your PIN** and chooses their PIN before the code expires. A setup code lasts 24 hours and can be used once.

To replace a forgotten employee PIN, select that employee in the access form. **Create setup code** lets the employee choose their own replacement. **Set PIN directly** asks for confirmation before replacing the PIN and ending that employee's active sessions. Cancelling the confirmation keeps their current access. Give PINs and setup codes privately. If a PIN is unavailable, choose another one. The same unexpired setup code can be used to retry.

**Deactivate selected employee** also asks for confirmation. Their existing timecards remain available for reporting. Contact Trunks IT about badge issuance, replacement or loss. The pilot screen currently uses personal PINs; NFC/QR simulation checks do not establish physical reader readiness.

## Team Clock

1. Enter a personal PIN. Check the displayed name and role before punching. If they belong to someone else, choose **That’s not me · Sign out** and start over.
2. Choose **Clock in** when arriving. The station confirms the save and returns to sign-in.
3. At the end of the shift, enter the PIN again and choose **Clock out**.
4. A bartender enters **POS-reported tips** and **Cash tips** separately. A barback enters **Reported earnings**. Security has no earnings boxes. Enter `0` when the amount is zero; blank required fields are incomplete.
5. Wait for the saved confirmation before leaving the station.

Employees report the amounts they counted. Report totals add those entered amounts. The application records hours and earnings without splitting tips or handling payments.

If the connection fails after a punch, use **Check your last punch** or the offered retry to check the same submission. Check whether it is already on file before entering it again. If the connection stays unavailable, tell the manager and use the paper log. A stale screen asks the employee to sign in again before starting another shift.

## Schedules and coverage

In **Shift schedule**, select the employee and role, enter both dates/times in Pacific time and assign the shift. The employee sees an in-account notice and the assignment under **My schedule** after signing in or selecting **Refresh schedule and updates**. Changes do not send email or text messages in this pilot.

Use **Edit or cancel** beside an assignment to change it. Cancelling requires confirmation and notifies the employee. Scheduled hours remain separate from actual punches. A conflicting edit in another window asks the owner to refresh and review the saved version.

To offer a future shift, an employee selects it under **My schedule**, enters a teammate's employee ID and chooses **Offer shift**. That teammate can accept or decline. Acceptance waits for the owner's decision. The owner sees **Offered** or **Accepted** and can approve or deny the request. The original employee remains scheduled until the owner approves the transfer. An unanswered offer stays offered. Overlapping assignments prevent transfer, and cancelling the shift closes its coverage offer.

The updated owner coverage rows show both employee IDs, the shift role and
both dates/times in Pacific time. Check those details before approving,
especially when employees share a name or have multiple offers. This context
display is verified locally and awaits deployment to the live trial.

The updated Team Clock also lets the original employee choose **Withdraw offer**
while an offer is waiting for a response or owner approval. **Keep offer** cancels
the confirmation; **Confirm withdrawal** closes the offer and notifies both
employees and the owner. Withdrawing leaves the shift assigned to the original
employee. If the owner already approved the transfer or changed the shift,
refresh the schedule and review its current assignment. This update is verified
locally and awaits deployment to the live trial.

An offer expires when its shift starts if the owner has not approved the
transfer. Refreshing shows **Offer expired** to the sender and **Expired** in
the owner's coverage list. The original employee remains assigned. The owner
can use **Close expired offer** to clear it; expired offers cannot be accepted
or approved. Expiry is checked using the server's time. This presentation update
also awaits deployment to the live trial.

## Timecards, tips and Pride Ledger

Open **Timecards and reported tips**, choose the date range or filters, then apply them. Dates and displayed punches use Pacific time. Overnight shifts stay grouped by the Pacific date of clock-in. A zero tip is shown as zero; an absent earnings report remains distinct.

The screen, live CSV and Pride Ledger show seconds in elapsed durations when needed, so the visible rows add to the displayed total. The CSV keeps its existing column order and appends **Elapsed seconds** for precise totals. **Duration hours** and **Duration minutes** remain whole-hour/minute components; use **Elapsed seconds** when summing exact recorded durations. Previously saved archives keep their original format and bytes.

Choose **Print or save PDF** for the Pride Ledger. Use US Letter, Landscape, and turn off the browser's own headers and footers. Check the preview before printing. Choose the CSV download for spreadsheet work.

When correcting an existing timecard, review its original times, enter the corrected times and a reason, then save. Corrections stay in the audit history. If no timecard exists, retain the paper record and contact Trunks IT. This pilot does not provide **Record a missed shift**.

## Saved weekly reports and recovery

The current free online trial uses synthetic records. Live CSV downloads and
Pride Ledger printing work, but saved weekly archives and their scheduled
export service are disabled for this trial. This is the selected trial scope;
it does not mean that an archive is waiting to finish. Contact Trunks IT before
using this trial for real staff records.

**Saved reports and export status** shows pending, failed and completed weekly archives when IT has configured the private reporting service. Select **Retry** for a failed export. If another export is running, wait and refresh. A completed archive keeps the values it had when saved; later corrections appear in a new live report.

If a saved file cannot be verified, contact Trunks IT to restore its verified backup. Repeated retries preserve completed archives. The web service and scheduled export process need the same durable private archive storage.

**Clear updates** removes recent notices from the owner's list while preserving audit history. Use **Refresh overview** to check the latest activity. Sign out when finished.

If an owner sign-in expires while editing, sign back in in the same window within fifteen minutes to recover the temporary draft. Review it before saving. Changed records are shown for comparison. PINs and setup codes must be entered again. Reloading or closing the window discards this temporary draft.

## Customer content and IT handoff

Drink names, happy-hour hours, events, photographs and contact links are customer content. Publishing reviewed changes to the Vercel customer site requires a fresh public export/build from the intended saved content source. A change saved in a local content editor needs that publishing step before customers see it. Drink prices stay private.

Before pilot launch, Trunks IT must verify the intended staff deployment, hosted database patches and permissions, durable weekly archives, scheduled retries and managed backup recovery. Complete the unassisted owner walkthrough and on-site iMac, reader/card/keyfob, phone QR and paper printer checks separately. Physical NFC work remains deferred while the PIN-based pilot is validated.

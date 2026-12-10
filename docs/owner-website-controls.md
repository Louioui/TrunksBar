# Owner Console website controls

Scope: one Trunks Bar location. The public site is built from `public-site/` for
Vercel. The current Supabase Owner Console is served by the separate staff
service. The old `/staff` website editor uses local SQLite and cannot publish
the live Vercel site. Do not expose that editor as a shortcut.

## Owner experience

Add a **Website** area in the existing Owner Console, separate from Employees,
Shifts, Coverage, and Timecards. Each editor shows the currently published
value, an editable draft, a customer preview, and an explicit **Publish**
action. An owner can discard a draft or restore the previous published version.
Every successful publish records the owner, time, content type, and revision.

1. **Events and artwork.** Add, edit, hide, and feature an event. Select from
   the existing artwork library; preview the homepage card and event page.
   Preserve Pacific time handling, annual repeat behavior, calendar links,
   and event metadata. Validate that image and theme assets exist before publish.
2. **Happy Hour.** Edit the recurring schedule and temporary on/off override.
   Show the public status and when an override expires.
3. **Drink menu.** Add and edit names and categories, publish or hide an item.
   Customer responses and markup must omit drink prices.
4. **Photos.** Select and order images from the approved photographer assets.
   Use image fallbacks already present in the gallery. No arbitrary URL input.
5. **Group inquiries.** Show received requests, read details, and mark handled.
   Inquiries remain private and never enter the public content feed.

## Publishing contract

- Supabase stores website drafts, published revisions, and an audit trail in a
  private schema. Only an authenticated owner in the Trunks organization can
  edit or publish. Staff PIN/NFC sessions cannot authorize website changes.
- A narrow public, read-only endpoint returns **published customer content
  only**. It never returns drafts, inquiry details, employee data, staff
  tokens, or internal audit metadata. Serve it through a same-origin Vercel
  rewrite or function so the static site can load current content without a
  cross-origin staff API call.
- Publication is atomic: a validated draft becomes one new revision. A failed
  request leaves the previous public revision intact. Require a revision
  precondition so two owner tabs cannot silently overwrite one another.
- The public site uses the saved revision for homepage cards, event pages,
  calendar files, menu, Happy Hour, and gallery. Dynamic content needs a
  server-rendered or generated output path for event-page titles, canonical
  links, and social previews; a browser-only DOM replacement is insufficient.
- Show a publish confirmation and last successful live revision in the UI.
  Never say **Published** merely because a draft save or API request succeeded.

## Acceptance checks

- Owner edits each area, previews, publishes, opens `trunksbar.dev` on phone
  and desktop, and sees exactly the published revision. Drafts are invisible
  to guests. Restore returns the public page to the prior revision.
- Invalid dates, missing artwork, oversized images, duplicate submissions,
  stale owner tabs, offline requests, and failed publication preserve the last
  good public version with a plain-language error.
- Anonymous requests cannot read drafts, inquiries, or staff records or write
  website content. Team Clock credentials cannot publish.
- Event calendar and social metadata agree with the visible event; menu shows
  no prices; slow or failed images retain readable text and navigation.

## Pilot rollout

The Supabase pilot now has private website drafts, published revisions, and
publication history. The Owner Console has Website settings after the staff
records, with draft item previews, explicit Publish, Discard draft changes, and
Restore previous publication. The guest site reads only published menu, Happy
Hour, photo, and event settings. Event details and calendar files are rendered
from the published revision so their titles, dates, metadata, and links agree.
The original customer HTML remains the fallback until an owner publishes each
section. The free Render host may sleep, so dynamic event detail pages can be
slow on the first request after inactivity.

Group inquiries have a public form, private owner inbox, duplicate submission
handling, and hourly intake limits in code. The form is **disabled in the public
build by default** and the server rejects intake by default. The staff database
is still a synthetic pilot; turn on guest intake only after it points at an
approved live guest-data database. Enable both
`TRUNKS_PUBLIC_GROUP_INQUIRIES=1` for the Vercel build and
`TRUNKS_GROUP_INQUIRIES_ENABLED=1` on the staff service at that point.

The owner still needs to try the Website editor on phone and desktop before it
becomes an operational source of truth. Until the owner publishes a section,
the checked-in customer content remains visible.

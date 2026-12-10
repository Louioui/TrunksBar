# Trunks Bar release evidence

December 9, 2026 · America/Los_Angeles

**Release decision: NOT READY.** The full three-file acceptance specification
still has unfinished gates, including the actual owner's unassisted walkthrough
and the broader release's durable archive operating arrangement. Native Acrobat
compatibility checks and rollout of the qualified staff changes now pass; see
the December 9 late-evening verification below.
The expanded frozen four-hour workload has now passed, including its final
sixteen-table restore, matching CSV and actual runner exit 0. The synthetic free owner trial is
now live, verified on phone/desktop and after a service restart. Current CSV and
Pride Ledger downloads work; archived weekly files are deliberately disabled
for this free trial as selected by the user. This is not approval for real staff
records or a completed full-production release. Confidence is high within the
named core workflow/report/recovery checks and medium for the full release scope.

## Current verified results

All new data in these checks was disposable and synthetic. Database rehearsals
use an isolated PostgreSQL instance with the staff schema, grants and repository
used by the Supabase integration. Most profiles are local; the separately named hosted branch profile below uses actual Supabase Auth and PostgreSQL. None establishes hosted production capacity. Flask tests use a WSGI test client, not network browsers.

| Check | Result | Evidence and limit |
| --- | --- | --- |
| Python baseline | 193 tests, 185 passed, 8 skipped, 0 failed | Latest full run after QA-25: 72.772 s, output `/tmp/trunks-owner-coverage-context-unit.txt`, ResourceWarnings treated as errors. All 193 cases completed without ResourceWarnings. The eight skips are legacy owner badge management and automatic allocations removed by product requirements and are not counted as passes. The earlier diagnostic warnings and their fixes are recorded in QA-10. |
| JavaScript regression suite | 27 passed, no failures/skips | `node --test tests/*.test.cjs`. Includes malformed sign-in/setup confirmations, lost punch replies, stale kiosk recovery, simulated readers and PIN fallback. VM/DOM fixtures do not substitute for browser tests. |
| Customer gallery and navigation | Complete local Chrome run passed | Four widths (320/390/768/1180) × normal/slow/failed photographs passed gallery recovery, menu search/categories, event detail/reload/back, phone/map link targets, home navigation and width checks. Browser plugin not available; Playwright fallback. The same run passed stalled image timeout/retry and offline reconnection with no unexpected console/page errors in the viewport matrix. Latest Chrome evidence after QA-20: `trunks-public-quality-9e9em8yg/results.json`; WebKit27.2 mobile/touch emulation passes in `trunks-public-quality-n_myhgr0/results.json` in the temporary evidence parent below. Native Safari normal smoke checks now pass; mobile hardware and OS-wide native offline coverage remain outstanding; separate native Safari delayed-resource and dropped-connection evidence is recorded below. |
| Public output boundaries and build guard | Passed locally | All 24 customer snapshot files matched built bytes; 55 internal link/image targets returned 200; 16 private route/file probes returned 404. A bounded local HTTP run returned 200 for 200 requests at concurrency 50. Recognizable database credentials, privileged JWTs and secret key patterns were absent in scanned text. Build tests reject private routes, CSVs, backup ZIPs, hidden environment files, secret patterns and symlinks while preserving the prior output. Pattern scanning is not proof that arbitrary secrets can never appear. |
| Repeated employee shift load | 1,000 completed timecards, 680 earnings reports, 0 duplicates | `TRUNKS_CHECK_PYTHON=/tmp/trunks-pilot-check-env/bin/python bash scripts/check_staff_schema.sh --punch-load 20 20`. Fifty employees, twenty rounds, twenty parallel requests. 2,000 clock-in calls and 2,000 clock-out calls include replays. Each new round signs in afresh. |
| Load database integrity | Passed | Exact employee-to-role and per-employee shift counts, exact reported amounts and audit counts, no remaining open timecards and no negative durations. |
| Load response timing | Passed local budgets | Per-batch p50/p95/p99 emitted by fixture. Largest observed punch p95 was 0.039 s; largest fresh shared sign-in p95 was 1.804 s. Timings exclude executor queue, network, proxy and browser. Peak Python process RSS was 700.8 MiB. Deployed memory limits remain unverified. |
| Generated report cases | 1,200 cases passed in one deterministic test | `tests/test_staff_report_properties.py`: all roles, blank/zero tips, open/completed/corrected records, Unicode, commas/newlines/quotes, literal spreadsheet text, overnight/date boundaries, DST, leap day and year end. Independently checks CSV headers, dates, money and elapsed minutes. Does not prove browser/PDF/database equivalence for these 1,200 records. |
| Report mutation sensitivity | Baseline and all seven mutants passed expectations | `python scripts/check_staff_report_mutations.py`. Temporary serializer copies deliberately break time zone, blank tips, duration rounding, correction flags, totals, spreadsheet text protection and column naming. All trigger assertion failures. Worktree modules are untouched. No authorization or concurrency mutation coverage is claimed. |
| Report/export regressions | 12 passed | `python -m unittest discover -s tests -p 'test_staff_report*.py' -v`. Includes interrupted checkpoint recovery, archive preservation, overlapping jobs, failed query retry, missed-week catch-up, Pacific cutoff and 10,000-row serialization. |
| Golden report reconciliation | Passed locally | Fifty employees, 500 scheduled shifts/timecards and 200 audited corrections matched independent expected values across PostgreSQL, owner API/CSV, employee-history API, rendered Owner Console cells and the 47-page Pride Ledger. Includes zero and blank earnings, overnight shifts, late arrivals and early departures. One hundred HTTP owner reports at concurrency ten and one hundred weekly CSV files matched the snapshot. One hundred repeated PDF generations used a clearly filtered ten-row report. Persisted database rows and the 500-row weekly CSV matched after an isolated restore. See evidence below. |
| Process-level scheduled export recovery | Passed locally | Three real workers were terminated before write, before atomic publication, and after publication before checkpoint advancement. The next eligible scheduled invocation recovered each case. One hundred scheduled checks in ten parallel processes created exactly one archive. Another 100 manual-versus-scheduled process pairs preserved one checked snapshot each. Two private-volume restores matched CSV/journal/checkpoint hashes and did not rewrite source archives. Evidence: `trunks-export-crash-4s10ghcp/result.json`. The hosted scheduler remains unverified; owner retry UI is tested separately. |
| Stale kiosk/owner race | Passed | `bash scripts/check_staff_schema.sh --correction-race`. A stale session is rejected with HTTP 409 after another device closes the shift. A held owner transaction with a backdated closure also blocks then rejects the stale clock-in. Fresh sign-in permits a deliberate new shift; original receipt replay remains stable. |
| Owner correction and employee earnings | Passed | Same correction fixture tests both update orders, original corrected timestamps, one tip report, pending earlier earnings with another shift open, stale owner edit conflicts and identical correction replay. An old checkout function that omits earnings returns 503 rather than false success. |
| Repeated coverage races | 300 passed with final assignment and audit checks | `bash scripts/check_staff_schema.sh --coverage-races 100`: 100 competing accept/decline pairs, 100 competing approve/deny pairs, 100 acceptance/cancellation pairs. Employee responses use the real Flask API with a database-backed session; owner operations use the restricted backend role. One deterministic held-lock cancellation also passed. These are local PostgreSQL/WSGI checks, not browser or hosted-load results. |
| Sign-in and revocation | Passed local fixtures | `bash scripts/check_staff_schema.sh --demo-sign-ins`: PIN and simulated NFC card/keyfob/QR for three roles; owner session expiry/revocation; owner PIN quota/reset; employee setup expiry/reissue/concurrent redemption. Physical equipment excluded. |
| Generated application workflows | 1,000 passed | Seed 12092026, actual local PostgreSQL and Flask routes: 349 bartender, 323 barback, 328 security scenarios. Includes invalid amounts, expired/revoked sessions, lost replies, unknown timecards and stale kiosks. Exact one-card-per-scenario, audit counts, earnings ownership, no partial writes, owner values and CSV totals checked. Latest report-precision evidence: `trunks-workflow-properties-ywdwbz11/result.json`. This is distinct from 1,200 serializer/calendar cases. |
| Owner access and schedule races | 300 passed | 100 competing PIN resets, 100 setup-code issues and 100 assigned-shift edits returned one success and one explicit conflict. Desktop and 390px real Chrome windows verified stale access recovery and redemption of the winning code. Evidence: `trunks-owner-access-browser-jhgi7rmo`; provider sign-in alone was stubbed. |
| Punch/correction races | 400 passed | 100 pairs each for two-device clock-in, two-device clock-out, correction/checkout and correction/stale clock-in. 300 timecards, 200 earnings reports and $10,400 reported matched database/API/CSV. Local WSGI p50/p95/p99 0.0089/0.0898/0.0910 seconds. Evidence: `trunks-punch-races-6whfwjod/result.json`. An added held-owner-lock probe passed separately in `trunks-punch-races-c0jbeor6`. The existing correction fixture also passed owner-first and employee-first paths after the fix. |
| Export status and owner retry UI | Passed local Chrome and focused tests | 320/390/1180px views: failed export shown, temporary retry outage explained, deliberate retry saved one checked archive, downloaded bytes matched, and later tip changes did not rewrite it. Evidence: `trunks-export-ui-b2n15_g6/result.json`. Four tests cover pending termination, checksum damage, lock contention and authorization/organization boundaries. |
| Backup restore | Passed local fixture | `bash scripts/check_staff_schema.sh --restore-check`: sixteen staff tables and restricted grants restored into an isolated database; corrections, earnings, schedule, audit and CSV preserved; backed-up app sessions excluded; current owner PIN and fresh employee sign-in verified. Hosted managed restore remains outstanding. |
| Restore interruption, races and restored ledger | Passed locally | `--restore-chaos 100`: 100 backup/correction races and 100 restore/report races, repeated restore equality, real dump termination, actual pre-commit restore termination and rollback, fresh recovery, source-database CONNECT denied to restored login, and old sessions rejected. A fresh restored Owner Console and one-page Pride Ledger matched recorded tips. Evidence: `trunks-restore-chaos-9lowm38s/result.json`. Browser provider login alone was stubbed; the restored owner session was stored and validated by the restored database. |
| Browser response and session recovery | Eighteen grouped cases passed | Latest standalone `--browser-failures` evidence: `trunks-browser-failures-t_u2r8fd/result.json`. Adds Enter-key PIN-reset cancellation and explicit confirmation to six malformed overview collection variants, malformed action receipts, 5/30-second replies, offline/reconnect, refresh after commit, tab closure after checkout, owner/employee expiry, conflict-aware private draft recovery, cross-owner isolation, and 200% text at 320/768/1180px. Real local Chrome/HTTP/database; provider login alone is stubbed. Injected 401/503/offline console entries are recorded separately; unexpected errors fail the run. |
| Runtime role/resource matrix | 127 checks passed | `--authorization-matrix`, two synthetic businesses, three roles each, real owner and employee sessions. Owner actions/report resources denied to employees and anonymous/unknown/expired sessions; cross-business edits and employee-targeted queries do not reveal or alter other records. Disabled employee sessions cannot punch. No correction, tip or extra timecard was created by denied operations. Evidence: `trunks-authorization-matrix-v0zr49ai/result.json`. This declared matrix includes permitted control requests as well as denials; it is not 127 denial checks, an exhaustive authorization audit or a hosted RLS audit. |
| Workflow mutation sensitivity | Eight baseline profiles and ten mutants passed expectations | Latest evidence `trunks-workflow-mutations-nyk9ds0m/result.json`. Includes token/tenant/stale/receipt/access/coverage/export guards, omitted PDF row total and an incomplete overview row. Only assertion failures count; invalid/import/timeout failures do not. Temporary source copies and disposable databases; worktree modules were unchanged. An earlier invalid duplicate mutant was rejected rather than counted. Together with the seven serializer mutants this covers seventeen selected defects, without claiming an exhaustive mutation score. |
| Concurrent CSV/PDF generation | 100 overlapping pairs passed | Latest report-precision reconciliation `trunks-golden-reports-qhy0mnpm/result.json` includes 100 barrier-started real HTTP 500-row CSV jobs overlapping browser generation of the explicitly filtered ten-row Pride Ledger. Each CSV matches the full snapshot; each PDF retains precisely its ten scoped rows. `csv-pdf-overlap.json` records measured overlap intervals. The 500-row full ledger, 200 corrections and isolated restore still match. |
| Expanded competing coverage | 500 pairs passed | The latest `--coverage-races 100` reran the original three families and added 100 named-recipient-versus-other-employee acceptance pairs and 100 competing offers to two different teammates. One permitted outcome and one audit trail survive each case. These are targeted offers, not an open-shift claim board. Output: `/tmp/trunks-coverage-expanded-output.txt`. |
| Coverage state transitions | Ten groups / 46 API requests passed | `trunks-coverage-states-wg5f9_7_/result.json`: offer/accept/approve and idempotent replays; decline/deny/cancel terminal states; owner decision before acceptance; past-shift removal; overlapping replacement; self/wrong-role/unknown teammate; wrong recipient and disabled recipient. Employee schedules/coverage and owner overview reflect each permitted transition; rejected requests create no partial transfer or audit event. Real WSGI/PostgreSQL sessions; browser rendering of these states remains separate. |
| Ten concurrent owner write workflows | 100 workflows / 1,100 requests passed | Ten stored owner sessions × ten rounds: employee creation, PIN setup with access revision, shift assignment, employee punches/earnings, audited correction, and report/CSV review. Exactly 100 completed timecards, 100 earnings reports totaling $1,400, 100 corrections attributed to the ten owners, no duplicate/open/negative records. WSGI p50/p95/p99/max 0.0089/0.4256/0.7733/0.8660 s, 10.85 s total. Evidence: `trunks-owner-workflow-load-f5we2y7o/result.json`. Excludes provider/network/proxy/production capacity. |
| Public large text and keyboard access | 48 groups and 44 axe scans passed | `trunks-public-readability-3dpx80_z/result.json`: 320/390/768/1180px × 100/200% root text × home/menu/events/gallery/groups, accessible names, reduced-motion check, keyboard menu/gallery focus return and four failed-thumbnail states. Selected WCAG A/AA rules report no violations; image/gradient contrast entries remain marked incomplete and require contextual review. Separate 84-run white-photo contrast checks pass. No unexpected browser errors. This is bounded evidence, not full WCAG conformance. |
| PDF edge cases | Passed normal, failed-font and interrupted-generation recovery | Latest `trunks-pdf-edges-xbops9zh/result.json` (earlier normal/failed-font profile `trunks-pdf-edges-x9ajku4a`): 120-character unbroken name, literal HTML/formula-like punctuation, accented text, maximum input amounts, zero versus missing earnings and overnight rows. Both two-page PDFs retain values, cell/row geometry and nonblank pages; an empty filter clears print pages and hides print actions. First page rendered and visually inspected. Provider login alone is stubbed in the edge fixture; native Preview and the separate one-page HP print now pass, while Acrobat remains unverified. |
| Hosted public site | Current customer content and boundaries passed | `trunks-public-deployed-8cehdsp4/result.json`: all 24 customer text files content-equivalent (21 byte matches, three calendars normalized); sixteen private probes404. Live phone/desktop and failed-photo recovery pass in `trunks-public-live-browser-wds31x72`. |
| Live public interactions | Phone/desktop and failed-photo recovery passed | `trunks-public-live-browser-wds31x72/result.json`, 390/1180px, no unexpected browser errors. Client-only failed-image injection; no public content or customer records changed by tests. |
| Hosted Supabase catalog and advisors | Read-only checks completed | Pilot `nggdfbegihlthuaoiasz` ACTIVE_HEALTHY; all sixteen staff tables have RLS, no anonymous schema access, no anonymous/authenticated SELECT on four credential/session tables, and backend role has no LOGIN/superuser/BYPASSRLS. Advisor security/performance/health checks completed, with no reported security issue and informational performance items. This initial read-only snapshot preceded the subsequently applied and hash-verified `trunks_staff_free_trial_lock_safety` migration. Evidence: `/tmp/trunks-hosted-audit.8dvt0q/configuration.json`. No employee rows, credentials or hosted data changes. The catalog setting returned null; later actual anonymous/authenticated zero-row Data API probes are recorded separately. |
| Release dependency resolution and advisories | Passed bounded checks | Current test environment `pip check` has no broken requirements. A non-installing Python 3.13/Linux x86_64 wheel resolution succeeds for the declared Render target and twelve resolved packages. OSV returned no known advisory for those exact twelve package versions on December 9. Evidence: `/tmp/trunks-render-dependency-resolution.txt` and `/tmp/trunks-dependency-advisories.json`. This is neither a hosted build nor a native browser/OS/PostgreSQL binary vulnerability audit. [OSV batch API reference](https://google.github.io/osv.dev/post-v1-querybatch/). |

## Bug record TRUNKS-QA-02

- Severity: High; affected employees using two kiosks/devices and owners closing
  an active shift through correction.
- Preconditions: Two employee sessions exist before a shift is completed.
- Reproduction: Device A clocks in and out; Device B submits its stale clock-in.
  Also test the owner closing the timecard with a backdated end while B waits.
- Expected: Reject the stale action and request a fresh sign-in without another
  timecard. Replays of an already confirmed punch return its original receipt.
- Original observation: A second open timecard could be created from the old
  screen. The session's lack of a receipt did not prove a new shift was intended.
- Fix: Lock the active timecard, check shift completion and owner closure audit
  since session creation before insertion, and return `stale_clock_in` on
  conflict. Team Clock returns to sign-in and exposes current punch status.
- Regression: `tests/staff_correction_race_fixture.py` and
  `tests/supabase_clock_recovery.test.cjs`. Both passed in the current worktree.
- Release effect: Fixed locally; staff app deployment remains unverified.

## Earlier source security review

Codex Security Standard scan `cd72b781-f67f-4e58-98bb-b913c5e402bb` completed
and was sealed on December 9, 2026 at 2:34 PM Pacific. It established no
reportable vulnerability on the six reviewed surfaces: pilot sessions,
organization scoping/grants, coverage/timecard authority, private report files,
public publication/rendering, and legacy entry controls. This was a read-only
offline review by one reviewer, with no independent baseline reviewer. It is
not proof that every file or deployed setting is secure.

The [canonical security report](/Users/mac/.codex/state/plugins/codex-security/scans/TrunksBar/unversioned_20261209T223009Z_ygf271t_/report.md)
records inspected source, counterevidence, deployment assumptions and remaining
questions. The [threat model](/Users/mac/.codex/state/plugins/codex-security/scans/TrunksBar/unversioned_20261209T223009Z_ygf271t_/threatmodel.md)
and canonical findings JSON are alongside it. In particular, the Render Gunicorn
configuration trusts forwarded HTTPS and must stay behind Render's managed
ingress; do not use that configuration for a directly exposed server. Hosted
schema exposure, grants, durable archive storage and the full runtime role matrix
still need verification. No external credentials were used to validate secrets.

The optional account advisory reported Daybreak access not granted. That did not
block this local source scan; protected results may not be displayable in the
service. Usage observations are partial while this goal's turn continues; final
usage accounting belongs to the host.

The initial read-only Supabase check found the previous coverage/correction
functions. Both source fingerprints and missing lock-order markers were recorded
without reading employee rows. The later approved trial migration resolved this
finding, and the three modified function hashes were verified. Actual hosted
branch Auth/Data API tests and the deployed trial checks are recorded below;
local race results alone would not validate hosted functions. RLS catalog flags
alone likewise do not establish authenticated Data API behavior.

Supabase's completed advisor checks returned no security finding. Informational
performance items include seventeen foreign keys without covering indexes,
two unused indexes in the young pilot and a fixed ten-connection Auth allocation.
These are not classified as data-integrity bugs from this evidence. Review actual
query/load measurements before changing indexes or account settings. References:
[foreign-key advisory](https://supabase.com/docs/guides/database/database-linter?lint=0001_unindexed_foreign_keys),
[unused-index advisory](https://supabase.com/docs/guides/database/database-linter?lint=0005_unused_index),
[production preparation](https://supabase.com/docs/guides/deployment/going-into-prod).

The Vercel connector could not list projects because both available connections
lacked team grants; the local CLI was logged out. No consent flow, registration,
DNS edit or deployment was initiated. Bounded public HTTPS checks succeeded via
the confirmed `trunksbar.dev` address. Project-level release/proxy/cache settings
still require an authenticated configuration review.

## Bug record TRUNKS-QA-05

- Severity: High; two owner windows could silently overwrite an employee's PIN
  or replace a setup code another owner had just issued.
- Reproduction: Read the same employee in two owner sessions, then submit
  distinct PIN resets or setup-code requests simultaneously. Before the fix,
  both returned 200, although one owner's confirmed credential no longer worked.
- Root cause: Access mutations had no optimistic precondition.
- Fix: Return an opaque HMAC access revision in the overview and compare it
  after locking the employee. Missing revisions return 400; stale ones return
  409. PIN hashes and setup hashes are removed from every overview result.
  The owner gets inline conflict feedback and **Refresh employee access**.
- Regression: `tests/staff_owner_conflict_fixture.py` ran 100 PIN-reset pairs,
  100 setup-code pairs and 100 schedule-edit pairs. Each preserves one winning
  action and its audit record. The real desktop/mobile UI rejected stale forms,
  refreshed the revision and redeemed only the winning setup code. Targeted API
  tests reject missing/stale revisions and prove secrets are absent.
- Release effect: Fixed locally. Deploy the owner JavaScript and API together;
  this access revision needs no new schema field. Hosted deployment is pending.

## Bug record TRUNKS-QA-06

- Severity: High; owner correction and employee checkout could deadlock and
  return 503, making a core action fail temporarily.
- Reproduction: Run simultaneous bartender checkout and owner closure of its
  open timecard. The pre-fix 100-repeat run failed shortly after iteration ten.
  PostgreSQL confirmed SQLSTATE `40P01` in
  `/tmp/trunks-pg-check.zyqrvo/postgres.log` at 2:17:53 PM Pacific.
- Root cause: The correction held a strong owner lock while waiting for the
  timecard. Checkout held the timecard while its owner-notification foreign-key
  check waited for the owner lock. Corrections also reached timecards before
  taking the employee lock used by punches.
- Fix: Corrections lock the employee before the timecard. The owner uses
  `FOR NO KEY UPDATE`, permitting notification key checks. Times, earnings,
  correction conflict validation and original-value audit data are retained.
- Database patch: `supabase/staff-correction-lock-order.sql`, applied twice by
  the isolated schema runner. Existing grants are unchanged. No hosted database
  was modified. [PostgreSQL lock compatibility reference](https://www.postgresql.org/docs/current/explicit-locking.html).
- Regression: `tests/staff_punch_race_fixture.py` passed 100 pairs each in four
  punch/correction families. A test-only advisory gate also proved checkout can
  notify and commit while an owner operation is paused, followed by a safe 409
  for the stale correction. Original SQL is restored in `finally`. The older
  correction fixture passed both update orders and preserved earnings/audits.
- Release effect: Fixed locally; apply the SQL patch and verify staff deployment
  before release. Endurance was restarted with the corrected schema.

## Acceptance evidence and remaining gates

This table distinguishes completed acceptance evidence from remaining work.
Completed rows are retained for traceability; an unverified condition is not a
confirmed defect. Later hosted and physical evidence supersedes the historical
preparation notes elsewhere in this report.

| Required scope | Remaining work |
| --- | --- |
| Owner workflows | The named offline/session-expiry recovery matrix passes phone390px plus tablet768px, laptop1024px and desktop1180px. Actual keyboard-only add/reset/report and employee punch/tip workflows pass at390/1180px, with separate native print evidence. Full manual assistive-technology review and the unassisted business-owner walkthrough remain open. The current Supabase trial has no editable employee-profile form; no profile-editor conflict guarantee is claimed. PIN/setup conflicts pass100API pairs each and desktop/mobile browser recovery; schedule edits pass100API pairs. |
| Employee and coverage state machines | Fourteen named state groups now cover96API requests, including past/cancelled/disabled/overlapping offers, sender withdrawal and role/recipient denials. The latest56browser groups cover four widths and three time zones, including Offered/Accepted expiry, closing expired offers without transfer, exact Pacific shift details and decisions between employees with identical names. The additional1,000generated schedule/coverage/export cases retain their separate evidence. Targeted concurrency checks and presentation checks have distinct scopes; later reruns are not extra unique scenarios. |
| Generated workflow cases | The 1,200 CSV cases and 1,000 real application workflow scenarios now pass. A further 1,000 mixed schedule/coverage/export cases now pass; see the evening follow-up below. |
| Repeated races | Sixteen named families now pass 100 repetitions each, including CSV/PDF overlap and two competing employee/offer variants. This is 1,600 required-profile pairs, excluding earlier reruns and rehearsals. Separate controlled fixtures exercise owner-first closure and both punch/correction update orders. |
| Required load volumes | Named local profiles now include 500 schedules, 200 corrections, 500 coverage race pairs, 100 concurrent HTTP report/CSV responses, 100 weekly CSV files, 100 filtered PDFs, ten concurrent owner write workflows across ten rounds, public concurrency fifty and the earlier 1,000-timecard punch load. These are declared local profiles, not proof of production capacity. |
| Failure injection | Export, dump and restore termination retain their evidence. Eighteen browser groups cover malformed/invalid receipts, 5/30-second replies, owner recovery, refresh after commit, tab closure after checkout and employee checkout expiry. Public export route/publication failures retain the previous snapshot. Actual fixture-owned Chromium termination during PDF generation now passes source/archive preservation and fresh-browser recovery in `trunks-pdf-edges-xbops9zh`. These are named controlled failures, not every possible provider/storage outage. |
| Four-hour soak | Passed the expanded frozen workload: `trunks-soak-evidence-mbgdedov`,14,408.724s,415cycles,1,245timecards,830earnings reports,42scheduled-write recoveries and42browser-offline recoveries. All16restored tables and regenerated CSV match; original archive unchanged; actual runner and observer exits0. Later withdrawal/expiry/decision-context changes have separate targeted evidence, not four hours on their source. The two earlier fixture passes with subsequent shell parse errors remain historical and are not clean runner passes. See final measurements below. |
| Public website | Local width/network/failed-photo and larger-text/keyboard smoke checks pass. Empty events/menu/happy-hour states pass phone/desktop Chrome; malformed dates and missing event links have regression tests. Failed/stalled event posters recover in a freshly exported synthetic snapshot. Current live phone/desktop interactions, snapshot comparison and sixteen private status probes have evidence. Native Safari27.2 also passes delayed-resource, dropped-connection and503image recovery, with the intermediate timeout screen explicitly unobserved. Native mobile Safari interactions, OS-wide native offline behavior and full manual accessibility review remain unverified. Snapshot comparison does not prove synchronization with a live owner database. |
| Differential reports | The 500-record golden dataset matches the named surfaces, including employee-history timestamps/role/total. After report precision changed, `trunks-golden-reports-qhy0mnpm` reconfirmed all 500 rows, 200 corrections, full PDF, restored CSV and 100 filtered PDF overlaps. Empty, failed-font and long-name/max-amount PDF cases now pass; native Preview and bounded Acrobat compatibility now pass; the one-page HP OfficeJet8015e physical print passed with user confirmation. |
| Scheduled archive metadata | Private per-week journals now record idempotency key, attempts, pending/failed/completed state, timestamps, filename, row count and SHA-256. Owner status/retry/download works in the local browser and actual process-interruption recovery passed. Verify the deployment uses durable shared private storage for web and scheduler. Legacy files without journals retain their older validation path until recovered/upgraded; this is not hosted Supabase Storage. |
| Recovery | Isolated restoration matches all persisted golden rows, audit history, schedules, earnings and regenerated CSV. Two archive/journal/checkpoint volume restores pass. A separate 100-repeat fixture proves interrupted/repeated database restore, backup/correction consistency, restored-login source isolation and a fresh restored Owner Console/Pride Ledger. The completed expanded soak also matches all16restored tables and its regenerated CSV. Native Preview and bounded Acrobat compatibility pass; hosted Auth restoration and managed Supabase restore remain unverified. |
| Security | Six-surface sealed source review and the latest141-check local role matrix retain their scoped evidence. Actual branch Auth/Data API and parent anonymous probes passed; thirteen deployed staff denial probes also passed. Later managed diff launch failed before creating a scan; subsequent local patch/CodeRabbit reviews are separate evidence. Full production deployment configuration and operations remain separate from the tested synthetic trial. |
| Mutation coverage | Seven serializer and ten workflow/browser/PDF mutants are detected. These demonstrate sensitivity to seventeen selected defects, not exhaustive mutation coverage. |
| Deployment | The free synthetic staff trial is live on qualified staff revision `f7b70c6` following the December9 late-evening manual update. Fresh PIN/report/download checks pass; the known synthetic CSV matches the earlier deployed baseline. Real-staff production isolation/operation, scheduled archive hosting and owner usability remain separate open gates. |
| Hardware | The real ACR122U/card now passes the isolated legacy local workflow with a new test employee. The PIN-only Supabase pilot still needs its physical-reader integration. On-site iMac, physical fob and QR tests remain separate; the HP one-page paper test passed. |

## Reproduction

Use the project's installed Python environment with psycopg and Flask. PostgreSQL
CLI tools must be available on PATH. The shell runner creates and stops its own
isolated instance and does not take a production DSN.

```sh
python -m unittest discover -s tests
node --test tests/*.test.cjs
python scripts/check_staff_report_mutations.py
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --punch-load 20 20
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --correction-race
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --demo-sign-ins
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --restore-check
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --reconcile-reports 100
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --export-crash-recovery
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --owner-conflicts 100
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --punch-races 100
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --workflow-properties 1000
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --export-ui
TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh --restore-chaos 100
```

Next action: collect the actual owner's unassisted walkthrough results on the
updated free trial. The native Acrobat and qualified staff rollout checks are
now complete within the scopes recorded below.
Keep the release decision at NOT READY until the expanded requirements have
current evidence or an explicitly accepted condition.

## Golden report and real export interruption evidence

The deterministic golden week is November 30 through December 6, 2026, Pacific.
It contains fifty fictional employees with ten timecards each, split among
bartender, barback and security roles. Night shifts cross midnight, selected
shifts arrive ten minutes late or leave fifteen minutes early, and two hundred
timecards have a five-minute owner correction. All two hundred audit records
preserve the original and corrected times and the stated reason. Blank reports
remain distinct from explicit zero reports; security has no tip report.

Independent totals are 1,995 hours 50 minutes, $1,963.50 POS tips, $280.50 cash
tips and $663.00 barback earnings. These sums report employee-entered data and
do not allocate tips or calculate payouts. Each API value is checked against
the generated source dataset. All fifty employees sign in with disposable PINs
and retrieve the correct ten personal-history records, with matching timestamps,
role and combined reported earnings. Raw PINs and session tokens are not saved
in the evidence report.

The browser checks all five hundred visible rows against CSV cells and all
five hundred print rows against extracted PDF text. Summary totals are checked
independently. The full ledger is forty-seven landscape Letter pages, with
repeating headings and an owner review page. DOM geometry checks keep table
rows above the footer and page numbers within page bounds. Poppler renderings
of the first, middle and final pages were inspected separately; text extraction
alone is not the layout check. The initial PDF test counted a selected employee's
name in both its legitimate filter heading and its rows; the fixture now counts
the name-and-ID row identity instead.

The passing full profile in
`/var/folders/04/292x6mqn79gbjprkxp37ttfm0000gn/T/trunks-golden-reports-yre0khyv`
includes one hundred filtered ten-row PDFs as well as the complete ledger,
one hundred concurrent HTTP reports, one hundred private weekly CSV files and
an isolated sixteen-table restore. Sessions were deliberately omitted. The
restored CSV matched and fresh employee PIN sign-in worked; old sessions failed.
The final latency-instrumented full run also passed in
`/var/folders/04/292x6mqn79gbjprkxp37ttfm0000gn/T/trunks-golden-reports-9biiax1k`.
Its hundred owner HTTP reports at concurrency ten had p50 0.182 s, p95 0.219 s,
p99 0.259 s and max 0.268 s. Those timings include HTTP and JSON parsing on this
Mac and exclude executor queue time. All one hundred PDF generations, the
isolated restore and fresh restored employee sign-in passed in that run.

Actual export termination evidence is in
`/var/folders/04/292x6mqn79gbjprkxp37ttfm0000gn/T/trunks-export-crash-09wyph3k/result.json`.
The tests pause a disposable child process at a known boundary, verify its
on-disk state, terminate that exact child, and start a fresh scheduled invocation
at the next eligible simulated check. Killing before rename leaves only a private
staging file, which is never offered as an archive. Killing after publication
leaves the checkpoint behind; retry advances it without replacing the CSV.
After changing the current tip amount, later checks still preserve the original
archive hash. Ten parallel processes then perform one hundred checks for a new
archive directory and save exactly one final CSV. Failure/status metadata and
owner retry controls remain a separate incomplete requirement.

## Endurance workload in progress

Command: `TRUNKS_CHECK_PYTHON=/tmp/trunks-pilot-check-env/bin/python bash scripts/check_staff_schema.sh --soak 14400 30`

Current evidence: `/var/folders/04/292x6mqn79gbjprkxp37ttfm0000gn/T/trunks-soak-evidence-1bq7_gtx`.
`manifest.json` records source hashes, requested duration and scope.
`samples.jsonl` records each completed cycle. `result.json` is written only
when the workload terminates. Confirm the live tool session or process before
deciding it has stopped. The isolated PostgreSQL instance stops on runner exit.

The loop runs a local HTTP service and an installed headless Chrome browser.
Browser plugin not available; Playwright is the skill-directed fallback. The
flow is Owner Console entry → synthetic sign-in → database-backed overview and
report → generated Pride Ledger → parsed row-count and nonblank-page checks.
Only the browser's provider-login response is stubbed. All subsequent owner
requests validate a real stored owner session. This does not test hosted Auth.

Each cycle creates bartender/barback/security shifts, replays punches, rejects
blank tips, alternates explicit zero and nonzero earnings, verifies sign-out,
corrects a timecard, and resolves a coverage offer. It compares CSV row counts
and corrections, checks actual scheduled archive checksum preservation, and
prints/parses the current growing ledger. The first and every tenth cycle
perform a concurrent private database dump and a database-outage/recovery check.
Expected 400/401/404/503 responses are counted separately from successful calls.

Samples include p50/p95/p99/max HTTP latency, Python peak RSS and CPU time,
database size/connections, idle transactions, browser errors, PDF pages and
record counts. Enforced local budgets: p95 HTTP below 2 s, max below 5 s, Python
peak RSS below 512 MiB, no idle transactions and no more than eight database
connections at the checkpoint. Browser/Gunicorn/hosted resource use is not
measured by Python RSS. Resource trends still require review after completion.

A separate OS observer started approximately four minutes into the current
run. It records the fixture's process subtree, installed Chrome processes,
sampled CPU percentage and evidence-directory growth every thirty seconds in
`process-observations.jsonl`. Observer session `22443` follows Python PID
`61071` and stops when that process exits. This is a different measure from
Python's peak RSS and has no claimed coverage before the observer started.
The PostgreSQL daemon is not in that subtree. Evidence-directory bytes include
the frozen static build and are not all newly generated workload storage.
Review final trends and `process-observation-result.json` before drawing a
memory-growth conclusion. No pass is implied by an initial sample.

On completion the runner dumps/restores the full staff dataset into a separate
database, compares every table except deliberately omitted app sessions, checks
restored CSV equality, rejects the backed-up owner session, and exercises a fresh
employee sign-in. A short rehearsal passed this path, restoring sixteen tables;
that rehearsal is not evidence for four hours of endurance. Its result is in
`/var/folders/04/292x6mqn79gbjprkxp37ttfm0000gn/T/trunks-soak-evidence-fdxil13e/result.json`.

The earlier run in `trunks-soak-evidence-6kiavqeh/result.json` ended with a
test-harness assertion at the application's thirty-minute session limit. It
completed 58 cycles before failure; it is not passing endurance evidence. The
corrected harness keeps that security limit intact, renews the synthetic owner
session every twenty minutes and proves the revoked token is rejected. A short
reauthentication/restore rehearsal passed in
`trunks-soak-evidence-w7487rxo/result.json`. Long-duration results remain pending.

The subsequent `trunks-soak-evidence-5mthlkuw` run ended with a browser login
timeout at cycle 57 / 1,777.30 seconds. Its clients/templates changed while its
Python backend remained imported, and Flask can cache old templates while
serving new JavaScript. This made the run unsuitable for fixed-build acceptance;
the exact failed browser state was not captured and remains unproven. That run's
26 OS samples cover only 781.75 observer seconds and are retained as failed-run
evidence. The current harness freezes served content before startup and records
client/template/backend hashes. It now saves browser failure diagnostics. A new
short rehearsal `trunks-soak-evidence-yi496d8o` passed twelve cycles and the final
restore in 65.91 seconds before starting the current four-hour run.

`followup-source-change.json` records the later overview row-validation change
to `supabase-owner.js`. The running service continues serving its frozen original
copy, so its result applies to that manifest, not four hours on the later guard.
The current client passed a separate 66-second rehearsal with twelve cycles,
two reauthentications and final restore in `trunks-soak-evidence-xq44z2a6`.

## Bug record TRUNKS-QA-07

The additional fixes QA-11 through QA-15 below were made after the frozen
four-hour workload started. Its eventual result does not establish four hours
on these later changes. Focused current-source evidence is recorded separately.

- Severity: Medium; successful but malformed API replies could expose parser
  errors or falsely confirm an action and clear an unfinished form.
- Reproduction: Commit an employee through the actual API, then replace its
  response with malformed JSON or null/array/empty-object/boolean data. Also
  corrupt a committed bartender checkout response before it reaches the browser.
- Fix: Both clients require a JSON object and validate named action receipts.
  Read responses validate the fields needed by their view. Unconfirmed owner
  actions preserve input and direct the owner to refresh before retrying.
  Unconfirmed checkout retains fixed tip values and retries its original receipt.
- Verification: The browser fixture finds exactly one committed employee after
  refresh and exactly one completed bartender timecard with $30.00 total after
  retry. Five-second success and a thirty-second response after the twelve-second
  timeout also preserve one employee and clear recovery guidance.
- Regression: `tests/staff_browser_failure_fixture.py` and the 27-test JavaScript
  suite. Evidence `trunks-browser-failures-rfj6d2sz`. This code was added after
  the sealed security scan's snapshot; that scan is not an exact-build review.

## Bug record TRUNKS-QA-08

- Severity: Medium; an expired owner session discarded unsaved employee,
  correction or assigned-shift form input after reauthentication.
- Fix: Keep a whitelisted fifteen-minute recovery copy only in this window's
  memory. Bind it to the authenticated owner and business from the overview.
  Never retain PINs, setup codes, tokens or earnings in that copy. Clear private
  rendered content immediately on expiry; restore only after same-owner login.
  Explicit sign-out, reload/closure, timeout or another owner discards the copy.
  Nothing is submitted automatically. A temporary overview outage during login
  preserves the copy for the next same-owner attempt.
- Conflict protection: Restore a correction/editor only if original punch times
  or assigned-shift version still match. Otherwise display a read-only recovery
  copy with a message to review the newer record. The API's preconditions remain
  required when an owner deliberately submits the reviewed form.
- Verification: Actual Chrome tests passed employee draft recovery, simultaneous
  correction/schedule drafts, changed-record recovery without overwriting,
  reauthentication outage/retry, different owner/business isolation, fifteen-minute
  expiry and no browser storage use. The full Python suite passed after adding
  the authenticated owner identity response; the runtime matrix verifies that
  the response identity and records derive from the stored session.
- Evidence: `trunks-browser-failures-rfj6d2sz/result.json`, including screenshots
  `owner-expired-form-recovered.png` and `owner-malformed-recovered.png`.

## Bug record TRUNKS-QA-09

- Severity: Medium; an incomplete overview row could open an apparently signed-in
  owner dashboard containing undefined employee details and unusable selections.
- Reproduction: Keep a genuine authenticated overview response but replace its
  employee collection with `[{}]`. The pre-fix browser fixture failed because
  the login form was hidden and a misleading dashboard was accepted. Failure
  evidence: `trunks-browser-failures-ulpo0101/result.json` and its captured test
  assertion. This was controlled client fault injection, not an observed hosted
  data corruption event.
- Root cause: The top-level confirmation checked arrays but not the row fields
  used to display identities, access revisions, assignments and audit entries.
- Fix: Validate each of the overview's six collections against the fields its
  view needs. Reject incomplete rows before rendering or completing sign-in.
  Show confirmation/recovery guidance and clear private dashboard content.
- Verification: All six malformed collection variants reject the response. The
  subsequent seventeen-group real browser run passes, including normal login,
  PIN-related owner views, schedules and timecards. The 500-row golden report and
  current-client short endurance/restore rehearsal also pass. Removing this
  employee-row guard in a temporary source copy triggers the browser assertion.
- Regression: `tests/staff_browser_failure_fixture.py`,
  `scripts/check_staff_workflow_mutations.py`. Latest standalone evidence:
  `trunks-browser-failures-gvjqgb29` and `trunks-workflow-mutations-axrqpden`.
- Scope: This client change postdates the sealed source security scan and the
  four-hour run's frozen snapshot; both limitations remain explicit above.

## Bug record TRUNKS-QA-10

- Severity: Low; the existing local badge-enrollment helper returned without
  deterministically closing its SQLite connection. Repeated enrollments retained
  resources until garbage collection.
- Reproduction: Run the full suite with `-W always::ResourceWarning -X tracemalloc=3`.
  Allocation traces identify three calls to `enroll()` in the existing simulated
  card/keyfob regression and `nfc_bridge.py`'s bare connection context. Evidence:
  `/tmp/trunks-resource-audit-unit-results.txt`. That diagnostic run passed its
  177 tests (eight skipped) but emitted the connection warnings, so warnings were
  not counted as proof of clean resource behavior.
- Fix: Wrap the enrollment connection in `closing()` while retaining its inner
  transaction context. Success commits; rejected enrollment rolls back; both
  close the connection before returning. Physical reader logic is unchanged.
- Regression: A real temporary SQLite connection must reject later queries as
  closed after both successful enrollment and an attempted cross-employee card
  assignment. The original active assignment remains intact after rejection.
  The targeted Team Clock run passed 87 tests (79 passed/eight skipped) in
  39.080 s with no ResourceWarning output.
  The subsequent full suite passed 178 tests (170 passed/eight skipped) in
  53.598 s with ResourceWarnings enabled and none emitted.
- Test-harness cleanup: The existing loopback bridge test now closes the four
  expected HTTPError responses. These resources belonged to the test client;
  their warnings were distinct from the enrollment helper's connection defect.
- Scope: Existing mock-capable badge support only. No physical ACR122U test,
  new reader feature, hosted change or production enrollment was performed.

## Bug record TRUNKS-QA-03

- Severity: High; affects owner schedule changes concurrent with an employee
  responding to a coverage offer. A core workflow could return a temporary
  failure when PostgreSQL selected it as the deadlock victim.
- Preconditions: A pending offer exists for a future scheduled shift. An owner
  transaction holds the schedule lock while an employee response starts.
- Reproduction: Hold the schedule row for update, start the employee response,
  confirm it is blocked by that owner transaction, then cancel the shift in
  the held transaction. The original response held the coverage row while
  waiting for the schedule; cancellation waited for the coverage row.
- Before fix: The disposable database returned SQLSTATE `40P01` (deadlock).
- Fix: Coverage responses and decisions lock the schedule before the coverage
  row, matching schedule edits. Employee coverage locks use `FOR NO KEY UPDATE`
  so foreign-key validation can proceed without conflicting with an unnecessary
  employee key lock. Schedule and offer state are checked after the locks.
- After fix: The owner cancellation commits and the response returns a safe
  conflict/unavailable result. Three families of 100 races preserve the single
  winning outcome, official assignment and one audit record per saved action.
- Regression: `tests/staff_coverage_race_fixture.py`, including the held-lock
  reproduction and 300 simultaneous request pairs. The API-backed employee
  responses passed as well as the earlier direct database rehearsal.
- Coverage API regressions reject missing/wrong session formats and non-boolean
  decisions, return safe conflict messages without database details, and prevent
  caching. All fourteen targeted API tests passed. These use mocked repositories
  for response validation; the separate race fixture uses actual PostgreSQL.
- Database update: `supabase/staff-coverage-lock-order.sql` updates only the
  three coverage functions inside one transaction. The local schema runner
  successfully reapplied it twice, then passed the repeated race checks.
- Release effect: Fixed in worktree; hosted migration and app deployment remain
  outstanding. No live database was modified in this continuation.

### QA-03 reopened: owner notification foreign-key lock cycle

The statements above describe the original reproduction. A later unforced race
returned another `40P01`: a teammate response held a schedule share lock and
needed a key-share lock on the owner for its notification, while cancellation
held that owner's `FOR UPDATE` lock and waited for the schedule. The database
rolled back one action; this was a temporary workflow failure, not lost records.

The deterministic before-fix profile `trunks-coverage-owner-lock-ltec832q`
reproduces that cycle. Its failed assertion retains the owner's returned
`40P01` tuple; the JSON exception's own `sqlstate` field is null. After changing
only the owner guard to `FOR NO KEY UPDATE` in `assign_shift`, `change_shift` and
`decide_coverage`, `trunks-coverage-owner-lock-c8nzm01x` completes both actions
and verifies the final cancellation. Owner writes still serialize. The current
race run passed the original 500 pairs and 400 new withdrawal pairs, with exact
assignment, audit and notification counts. The original five families use the
previously documented restricted owner SQL path; the four withdrawal families
use both actual owner and employee API sessions.

On December 9 Pacific, the guarded migration
`20261210053415_coverage_owner_notification_locks` was applied to the hosted
pilot. All three source-body hashes matched the expected baseline before
application and the new definitions afterward. Security-invoker settings and
anonymous/authenticated/backend execute grants stayed unchanged; the security
advisor reported zero notices. SQL SHA-256:
`643b131bbe975def59e9bee1eea8e44898c2c08a4ad5840d94f3da1677abe4b2`.
This operation changed three function definitions only and did not query or
alter staff data. The canonical migration replays twice locally and passes
14 state groups/88 requests in `trunks-coverage-states-ih3nkb5y`.

The hosted database lock fix is applied. The separate new withdrawal application
controls described in QA-23 await application security review and deployment.

## Bug record TRUNKS-QA-04

- Severity: Medium; affects customers opening photos during network/image
  failures. The photo viewer displayed a broken image without a recovery action.
- Reproduction: Abort gallery photography requests, open the first photo at
  320 px width, and inspect the open viewer. The pre-fix regression failed
  because no photo status or retry control existed.
- Fix: Failed thumbnails show a styled fallback with an accessible link label.
  The viewer shows a loading message, hides the broken image, times out after
  twelve seconds, explains the failure and offers **Try again**. Previous/next,
  Escape, close and focus restoration remain available. Retrying makes a new
  image request so a cached failure does not trap the customer.
- Verification: Twelve gallery width/network combinations passed. The focused
  timeout/offline run passed after correcting the test fixture to keep the
  original image stalled while allowing a deliberate retry through. Removing a
  request interceptor first could otherwise let the original image recover
  before the test clicked its now-hidden retry button.
- Evidence: Failed-image proof and twelve-case gallery results in
  `/var/folders/04/292x6mqn79gbjprkxp37ttfm0000gn/T/trunks-public-quality-9vlua20j`.
  Full navigation cases also passed in `trunks-public-quality-gr94ia6i` under
  the same parent temporary directory. The later combined run's
  `trunks-public-quality-i400g7v1/failure.json` records all width/network cases
  passing before the interceptor fixture failure. The focused corrected run
  `trunks-public-quality-byvm5bm6/results.json` passed the timeout/offline checks,
  55 link/image targets, sixteen private probes and snapshot/secret-pattern checks.
- Regression command: `python tests/public_site_browser_check.py` after
  `node scripts/build_public.cjs`. The script uses installed Playwright/Chrome
  and saves evidence outside the repository. `--recovery-only` runs the focused
  stall/offline checks plus public file/link boundaries.
- Final combined verification passed in
  `/var/folders/04/292x6mqn79gbjprkxp37ttfm0000gn/T/trunks-public-quality-5gsvnkzu`.
  It includes the full width/network matrix, timeout and offline recovery,
  source/build hashes, link/image targets and private path probes. Screenshots
  include `failed-320.png` and `home-1180.png`. The test-server backlog was set
  explicitly to 128 for the bounded concurrency check; Python's default backlog
  otherwise caused connection resets in the test server, not evidence about
  Vercel capacity. Expected disconnects when leaving a throttled page are
  ignored by the test server while unexpected exceptions remain visible.
- Release effect: Fixed in source and customer snapshot; local build succeeds.
  No customer deployment has been published in this continuation.

## Bug record TRUNKS-QA-11

- Severity: Medium; accidental owner PIN replacement could terminate an employee's sessions.
- Reproduction: Select an employee, type a replacement PIN, then press Enter. The previous UI immediately submitted the reset. Failure was recorded in `/tmp/trunks-pin-confirmation-output.txt` before its successful rerun.
- Root cause: The reset form had no distinct confirmation step.
- Fix: A named-employee confirmation explains that the PIN and active sessions change. Cancelling clears the proposed PIN and confirms existing access is unchanged; no reset request is sent.
- Verification: `trunks-browser-failures-t_u2r8fd/result.json` checks Enter, cancel, database credential preservation, explicit acceptance and the new PIN. `trunks-owner-access-browser-v4hov0p7` reconfirms conflict recovery on desktop and phone.
- Release effect: Fixed locally; deployment remains unverified.

## Bug record TRUNKS-QA-12

- Severity: Medium; one malformed imported event date could break multiple public pages.
- Reproduction: Add a synthetic visible event with `not-a-date` or a reversed time range and request the home/events/menu-data/sitemap routes. Before-fix evidence: `/tmp/trunks-public-content-before-fix.txt`.
- Root cause: Public event processing assumed every stored row contained valid local dates.
- Fix: Validate each row and omit invalid ranges from public output without deleting the source records. Log only a bounded count/list of event IDs, without raw input or credentials.
- Verification: Two public-content regressions pass, including valid neighboring events, empty states and missing event/calendar/poster recovery. Calendar/startup tests also pass; output `/tmp/trunks-public-content-results.txt` and `/tmp/trunks-public-calendar-startup-results.txt`.
- Release effect: Fixed locally; invalid imported content still needs owner correction in its source.

## Bug record TRUNKS-QA-13

- Severity: Medium; an interrupted customer export could leave a partially updated public snapshot.
- Reproduction: Inject a gallery-route failure after earlier pages were written. Previous output hashes changed before the fix; `/tmp/trunks-public-export-before-fix.txt` retains the failed regression.
- Root cause: The exporter replaced destination files incrementally.
- Fix: Render and validate a separate sibling directory, then publish it only after every route succeeds. Retain and restore the previous directory if publication raises an error. Build guards also reject staff links and working forms in customer HTML.
- Verification: Both route failure and publication-rename failure preserve all previous file hashes, report no success and remove staging files. Build regressions reject private files, links, forms, secrets and symlinks. Six snapshot tests passed in 2.301 seconds, `/tmp/trunks-public-export-atomic-results.txt`.
- Limit: Publication uses two portable directory renames. It does not prove zero-gap serving or recovery from SIGKILL between those renames; deployments should consume a completed build artifact.
- Release effect: Fixed locally for tested failures.

## Bug record TRUNKS-QA-14

- Severity: High; an explicit public-content export could silently publish defaults instead of saved owner content.
- Reproduction: Prepare an empty synthetic source and export with `--state`. The output incorrectly contains seeded events, and the source directory gains a literal `bar.sqlite?mode=ro` file. Evidence: `trunks-public-empty-cnl9r3s4` and `/tmp/trunks-public-state-before-fix.txt`.
- Root cause: The SQLite URI lacked the `file:` prefix, so `mode=ro` became part of a new filename rather than enforcing read-only access to the intended database.
- Fix: Use the resolved file URI plus read-only mode. Explicitly close both backup connections. Missing source databases fail before publication.
- Verification: Snapshot regressions export an independently saved synthetic event/menu item from a path containing spaces and punctuation, preserve the source database hash, omit drink prices and reject a missing source. Empty events, menu and happy-hour pages pass Chrome at 390/1180px in `trunks-public-empty-h95wdxaa/result.json`.
- Release effect: Fixed locally; regenerate a reviewed artifact from the intended content source before deployment. No live owner content was read or changed.

## Bug record TRUNKS-QA-15

- Severity: Low; failed event posters showed a broken-image icon without recovery.
- Reproduction: Abort a synthetic event poster request in Chrome; `/tmp/trunks-event-image-before-fix.txt` and `trunks-event-image-5795wdri/result.json` retain the failure.
- Root cause: The event detail image had no failed/stalled request state.
- Fix: Hide the broken image, show a clear fallback and deliberate retry button, and retain event details/calendar links. A twelve-second timer handles stalled artwork. A successful retry restores the image without leaving focus on a hidden control.
- Verification: `trunks-event-image-espjg9a3/result.json` passes failed-image/retry at 390/1180px and a genuinely held request followed by timeout/retry in a freshly exported synthetic snapshot.
- Release effect: Fixed in the source template/client/style; the saved/live event snapshots have not been regenerated or deployed by these tests.

## Actual HTTPS application integration

`bash scripts/check_staff_schema.sh --full-server` imports the real `server.py`,
uses a disposable PostgreSQL schema and a temporary self-signed localhost TLS
certificate, then drives installed Chrome. Evidence:
`trunks-full-server-i5n432ze/result.json` and `https-pride-ledger.pdf`.
Only the external provider password exchange is substituted; the owner PIN
comparison/quota, stored owner sessions, employee PIN, real HTTP punches, owner
refresh, report rendering and database writes are exercised.

The run verifies that plain HTTP staff access fails, a forged forwarded HTTPS
header from a non-loopback peer fails, and the explicitly enabled loopback proxy
path works. Cookie-only private API requests fail; four private file probes
return 404 and an unrelated origin receives no CORS grant. HTTPS pages retain
CSP, no-store, frame denial and nosniff. One bartender clock-in/out saves exactly
one timecard and POS $12.25/cash $3.50; the rendered Pride Ledger contains $15.75.
Unexpected browser errors fail the run. The staff templates now use the existing
favicon so ordinary page loading does not request a missing favicon. This is
local middleware/TLS evidence, not verification of managed production ingress.

## Bug record TRUNKS-QA-16

- Severity: Medium; visible gallery wording did not match accessible control names, affecting voice-control and assistive-technology users.
- Reproduction: Run axe WCAG A/AA checks on the gallery and abort thumbnail requests. Initial failures are retained in `trunks-public-readability-mz_nli34` and `trunks-public-readability-slkgljp0`, rule `label-content-name-mismatch`.
- Root cause: The home logo's label omitted visible location text. Failed thumbnails replaced their link names with image descriptions, omitting or interrupting visible caption/fallback text.
- Fix: Match the full branded home label and start failed-photo accessible names with the contiguous visible caption and recovery wording, followed by the useful image description. Source templates and saved public gallery/client were updated together.
- Verification: `trunks-public-readability-c3hwg0vc/accessibility-summary.json` passes 44 axe scans (40 normal page/text/width states and four failed-thumbnail states), with no violations in the selected WCAG 2.0/2.1 A/AA rules. All 48 readability/keyboard/failed-thumbnail groups passed. A first partial scan encountered a local test-server connection reset; its original evidence is retained. The standalone harness backlog was increased; the completed rerun has no unexpected errors.
- Release effect: Fixed locally; public deployment still needs the reviewed updated artifact.

## Accessibility and native-viewer evidence

Axe-core 4.14.1 was obtained from the official npm registry into a temporary tool
directory. The tarball's registry SHA-512 integrity and the engine SHA-256 were
verified; no package lifecycle script was run and no scanner was added to the
customer bundle. Manifest: `trunks-axe-engine-15hkrlxi/manifest.json`.
The public run above covers four widths, 100/200% text, five public pages and
failed thumbnails. Six additional owner-sign-in, signed-in-console and employee
clock scans at 390/1180px passed in
`trunks-coverage-browser-8wg_llxv/accessibility-summary.json`. Its ten coverage
browser state groups also pass, using Pacific, Tokyo and London contexts.
Automated checks do not establish full WCAG compliance; manual screen-reader
and contextual image/contrast review remain separate, as the
[axe ruleset documentation explains](https://docs.deque.com/devtools-for-web/4/en/rulesets/).

Native Safari smoke checks used a fresh tab on a separate localhost-only public
build server. Observed outcomes: home rendering; menu anchor/search returning
one Trunks Bull result; gallery open/next/Escape with focus restored to its
original photo; event list/detail/reload/back; and the group phone-link target.
The test tab was closed and the temporary server stopped. These checks did not
exercise Safari network failures, phone hardware, the staff service or its
console-error stream.

Native Preview opened `trunks-full-server-i5n432ze/https-pride-ledger.pdf`.
Its accessibility tree and rendered page showed the branded report, table,
Pacific timestamps, POS $12.25, cash $3.50, total $15.75, review lines and page
1 of 1 without clipping or overlap. The test document was closed without edits.
These native observations are recorded in this chat's computer-use results;
no unrelated desktop content was saved as a test artifact. Acrobat was not
installed in the inspected Applications directory; physical printing remains due.

## Calendar and client-clock integration

`trunks-full-server-r7rk88m0/result.json` repeats the complete real HTTPS staff
workflow with a Tokyo browser, browser clock skewed forward 48 hours and actual
server-stamped punches. Stored punches remain between the real request start
and finish. Owner form entries for month-end/year-end overnight shifts, leap day,
spring DST and fall DST retain independently expected UTC instants and real
elapsed hours when read through a Tokyo PostgreSQL session. Nonexistent spring
and ambiguous fall wall times return 400, save no schedule and preserve both
entered fields. These two expected console errors are counted separately;
other browser errors still fail the fixture. No system clock was changed.

A current-source short rehearsal also passed 33 growing-report cycles and final
isolated restore in 66.59 seconds: `trunks-soak-evidence-f0xh7ndw/result.json`.
This supplements the frozen long run and does not replace four-hour evidence.
Read-only Supabase branch inventory found no existing development branch; no
branch was created, no additional compute was purchased and no hosted data was
modified.

## Bug record TRUNKS-QA-17

- Severity: Medium; a sufficiently bright gallery photo could make its small white caption hard to read.
- Reproduction: Fulfill photo requests with a white synthetic image and sample the rendered background below each caption's text runs. Before-fix ratios included 2.406:1 and 3.193:1, below the 4.5:1 normal-text target. Evidence: `trunks-photo-contrast-30dakv3v/result.json` and `/tmp/trunks-photo-contrast-before-fix.txt`.
- Root cause: The transparent-to-dark caption gradient did not provide a minimum dark backdrop behind the complete text run, particularly when it wrapped on a phone.
- Fix: Give the gradient a dark minimum opacity while preserving the photographic layout. Update source and saved public styles together. The home photo strip also now has a semantic group role for its existing accessible label, resolving an axe incomplete ARIA warning.
- Verification: `trunks-photo-contrast-xf9rhww2/result.json` passes all 84 caption/width runs against white photos. Text-run geometry is sampled conservatively after making only foreground text transparent; original and backdrop screenshots are retained. Full normal/slow/failed-photo browser checks pass in `trunks-public-quality-mw02go40`; current 48-group/44-scan accessibility evidence is `trunks-public-readability-3dpx80_z`.
- Limit: This verifies the tested gallery caption design against a bright backdrop. It does not establish contrast for every hero image, theme or meaningful graphic.
- Release effect: Fixed locally; the updated public build has not been deployed.

## Gunicorn HTTP load and dispatch wait

`bash scripts/check_staff_schema.sh --gunicorn-load` passed 261 real HTTP
requests with twenty concurrent employee workflows and ten concurrent owner
readers. It imports the shipped Gunicorn settings, adds observation hooks and
binds only an inherited loopback socket; one worker and four threads are used.
Forwarded HTTPS/client headers emulate explicitly trusted local ingress.
External Auth is not contacted; owner sessions are real stored disposable
sessions. Punches and earning writes use the actual `server.py` routes.

The result contains twenty completed timecards, fourteen earnings reports and
exactly $140 reported, with no duplicate/open/negative cards. Clock-in/out replay
receipts retain their original card IDs and the owner CSV contains twenty rows.
Client response p50/p95/p99/max: 0.1067/0.4173/0.5012/0.5134 seconds.
Client issuance to worker-hook start p50/p95/p99/max:
0.0954/0.3996/0.4233/0.4530 seconds. This latter measure includes local transport,
request parsing and dispatch; it is an upper bound on pre-worker waiting, not a
pure internal queue-length measurement. Sampled server-process subtree peak RSS
was 216.64 MiB, below the declared 512 MiB local test budget. No credentials/PINs
appear in the checked server log. The test shuts down its own Gunicorn process
group and database. Evidence: `trunks-gunicorn-load-6unf3ytw/result.json`,
`requests.json`, `dispatch.jsonl` and `process-observations.json`.

The first harness rehearsal asked for an archive when no archive directory was
configured and received the expected 404. It was corrected to read the live
owner report/CSV snapshot. It is not counted as a passing capacity run. Local
results do not establish hosted TLS, provider latency, Render memory behavior,
or safe direct exposure of the managed-ingress Gunicorn configuration.

## Bug record TRUNKS-QA-18

- Severity: Medium; second-bearing shifts could give a visible report total that disagreed with the sum of the displayed rows and CSV minute components.
- Reproduction: Four synthetic shifts last 59, 59, 7,199 and 3,601 seconds. The owner summary showed `3h 01m`, while its visible rows/CSV durations summed to `2h 59m`. Actual stored total was 10,918 seconds. Before-fix evidence: `trunks-report-precision-71f_9mzx/observed.json`, its owner screenshot and `/tmp/trunks-report-precision-before-fix.txt`.
- Root cause: Individual display/CSV durations dropped seconds, while the summary added stored seconds before converting to minutes. The database instants and earnings were preserved; the representations lost precision differently.
- Fix: Show a seconds component when it is nonzero in the Owner Console, Pride Ledger and readable CSV duration. Append **Elapsed seconds** after the existing CSV columns for exact spreadsheet totals. Keep existing column order, whole-hour/minute components and old saved archive bytes.
- Verification: `trunks-report-precision-5_lqav76/result.json` matches all four database durations, screen rows/total, CSV and PDF at exactly `3h 01m 58s`. The seeded 1,200-row report property now independently checks exact seconds and readable durations. New regressions show that an old fifteen-column archive is adopted and retried without rebuilding its file. Twelve focused report tests and the full 185-test suite pass; seven serializer mutants are still detected. The initial archive test used a one-off file generator rather than the archived retry path; the corrected regression exercises scheduled adoption followed by owner retry.
- Larger verification: `trunks-golden-reports-qhy0mnpm` reconfirms 500 screen/database/CSV rows, 200 corrections, the 47-page full ledger, 100 overlapping filtered PDF/CSV pairs, 100 standalone weekly files and isolated restored CSV equality with the new format. The 1,000 generated application workflows also passed again with the precise format (`trunks-workflow-properties-ywdwbz11`).
- Release effect: Fixed locally. Earlier saved archives intentionally retain their original schema and precision. This change followed the first frozen endurance start and requires current-build evidence.

## Current-build endurance candidate

A separate endurance candidate started after QA-18 at approximately 4:44 PM Pacific
on December 9. It runs the full 14,400-second workload with its clients,
report serializer and templates frozen at startup. Session `86842`, Python PID
`9783`, evidence `trunks-soak-evidence-tn8bns1e`, output
`/tmp/trunks-final-build-soak.txt`. Its four-hour result is pending.

The original session `3549` remains a frozen earlier-build baseline with its own
archive and manifest. It cannot establish four hours on the later precision and
accessibility changes. No production source will be changed simply to improve
a test count. Check each run's manifest and result independently.

Observer session `55685` follows the final candidate's process subtree and writes
`process-observations.jsonl` and, on exit, `process-observation-result.json`.
Observation starts shortly after the first workload cycle, so initial startup
has no full OS sample coverage. Python self-resource samples cover the workload;
PostgreSQL remains outside the browser/Python subtree. An initial sample is not
a memory-leak verdict. Compare warm and final trends after completion.

QA-19's later outgoing-coverage read query and presentation are outside both
long-run manifests. They have their own browser, authorization, HTTPS and short
endurance checks below. Neither frozen run will be presented as four hours of
the later coverage display. The short current-build result cannot substitute
for four-hour evidence.

The current owner guide now distinguishes the Vercel customer site, private
Supabase pilot routes/PIN/setup flows and separately retained legacy SQLite
instructions. It explains precise duration totals, unchanged historical
archives, coverage approvals, paper fallback and IT-owned badge support.

## Bug record TRUNKS-QA-19

- Severity: Medium; the employee offering a shift could not see the teammate's response or owner decision in their own Team Clock.
- Reproduction: Offer a future shift, have the teammate accept or decline, then refresh the original employee's screen. The existing response list only showed incoming active offers. Before-fix evidence: `/tmp/trunks-sender-coverage-before-fix.txt` and its retained browser profile.
- Root cause: The status query returned incoming offers only. Owner notifications did not provide a sender-facing status history.
- Fix: Add a bounded, most-recent-first list of the authenticated employee's outgoing offers, with explicit organization joins. Show the teammate, Pacific shift time, pending/accepted/declined/approved/denied/cancelled state and whether the original employee is still scheduled. Approval remains an owner action. No database schema, grants or transfer logic changed.
- Verification: `trunks-coverage-browser-b6gjjlbq/result.json` passes ten phone/desktop state groups across Pacific, Tokyo and London browser zones. It verifies the sender's updates, the recipient's incoming offer, final database ownership and no unexpected console errors. Six axe A/AA scans report no violations or incomplete entries. `trunks-authorization-matrix-v0zr49ai/result.json` passes 127 route/resource checks, including actual offers in two businesses, sender-only outgoing visibility, intended-recipient incoming visibility, unrelated-peer exclusion and forged employee/organization query parameters. `trunks-full-server-akl670z_/result.json` reconfirms actual HTTPS middleware, owner PIN, employee punches and Pride Ledger.
- Diagnostic rehearsal: The first implementation ordered by a nonexistent `created_at` column and correctly returned a safe 503 instead of employee data. It was corrected to the schema's `offered_at`; the failed rehearsal is retained at `/tmp/trunks-sender-coverage-results.txt`. A new authorization fixture initially expected a status string from a UUID-returning repository method; its assertion was corrected to the documented request UUID before counting the passing run.
- Release effect: Fixed locally; hosted deployment and longer current-build endurance remain unverified.

The post-fix short endurance profile `trunks-soak-evidence-j5f80_tu` passed
43 cycles in 92.26 seconds: 129 completed timecards, 86 earnings reports,
four owner reauthentications, one database connection, no idle transactions,
no unexpected browser errors, preserved archive checksum and equal restoration
of sixteen tables and the CSV. HTTP p95/p99/max were 0.0899/0.0955/0.1414 seconds;
Python peak RSS was 115.4 MiB. Expected denial and injected-outage statuses are
retained separately. This is a short regression, not a four-hour soak.

## Native Safari image-failure recovery

`trunks-safari-photo-recovery-garco6i8/result.json` records a native Safari check
through CUA against a loopback-only current public snapshot. The disposable
server returns 503 for initial photograph requests and serves an explicit retry.
Safari displayed useful unavailable-thumbnail links and a viewer error with
**Try again**; retry rendered the actual photograph. **Next** remained usable
through another failed photo, and Escape closed the dialog and restored focus
to the opening thumbnail. AX states and screenshots were emitted in chat, and
the safe request journal proves the failed and recovered image requests.
Only the temporary test tab/server were closed. No production content changed.
This adds native failed-image recovery evidence, not mobile Safari, general
offline/slow-network testing or console instrumentation.

## Count interpretation and current confidence

The latest baseline suites contain **220 automated tests: 212 passed, 8 skipped,
0 failed** (193 Python plus 27 JavaScript). The Python total is confirmed by
`/tmp/trunks-owner-coverage-context-unit.txt`; the named JavaScript suite contains27cases.
Database/browser/load/property
profiles below are separate exercises and are not added to this count; the
1,200 generated serializer examples are inside one Python test. The
1,000 application workflows, 1,600 required race pairs, seventeen selected
mutants, 141 authorization checks, 48 public readability groups/44 axe scans,
56 coverage browser groups, separately named accessibility scans and261Gunicorn HTTP load requests
retain their own evidence and scope. Earlier reruns and failed diagnostic
rehearsals are not counted as extra passes.

There are **24 documented locally fixed findings (QA-02 through QA-25):
5 High, 15 Medium, 4 Low; no Critical finding established**. QA-03 was reopened
for an additional owner-row/notification foreign-key deadlock and verified after
the compatible-lock fix; it is not counted as a new finding. Local regression
results do not close every deployed risk. The three lock-safety functions were
subsequently applied and hash-verified in the hosted pilot; the live staff
deployment, real hosted PIN/report behavior, restart persistence and thirteen
private boundary probes now have their separate evidence. The current customer
release includes the image recovery and QA-20 heading fixes. These completed
checks supersede earlier preparation notes; they do not establish real-staff
production capacity, managed Auth/project restoration or scheduled archive
hosting. Durable weekly archives and their scheduler are deliberately excluded
from the approved free synthetic trial and remain required for the broader
release scope. Human usability remains open; the expanded endurance result is
now complete, with final measurements recorded below.

Confidence is high within the named local punch/report/recovery profiles,
medium for the broader release scope. The limited free synthetic deployment has
passed its named live checks. Owner/employee usability without instructions requires actual
participants; automated completion does not establish that human outcome.
The release decision remains **NOT READY** while required human checks and
hosted release requirements remain unfinished. No claim of complete WCAG
conformance, production capacity or absence of undiscovered defects is made.

## Real NFC card and new test employee

The user authorized a new test employee and left a physical card on the connected
ACS ACR122U. macOS USB enumeration and repeated PC/SC card reads passed. The
existing native bridge is running for a dedicated **local SQLite test station**.
The card maps to **NFC Test Employee · Bartender · TB-0001** in that station only.
No raw UID, PIN or private state appears in the exported evidence; the card's
contents were not rewritten.

Actual Chrome actions verified NFC identification without a second PIN, clock-in,
another NFC identification, clock-out with zero POS and cash tips, one completed
timecard, no remaining open card and owner visibility. This validates real reader
and card behavior through the existing legacy workflow. It does **not** enroll
the card in hosted Supabase or add physical reader support to the PIN-only
Supabase pilot.

Safe evidence: `trunks-nfc-hardware-test-2026-12-09/result.json` in the durable
visualization folder. The private station data stays outside the curated release
evidence. Local user review link:
`http://127.0.0.1:53945/team-clock?kiosk=1&station=NFC+hardware+test`.
The station and bridge are left running for the user. Do not reuse this test
employee code as proof of any identity in another database.


## December 9 evening: live customer release, hosted rehearsal and paper

**Historical progress snapshot.** The preparation and upload-blocked statements
in this section describe intermediate states. The later **Live free Owner
Console trial** section records successful provisioning, private credential
import, actual deployment, workflow verification and restart persistence. The
full release gates still apply.

The user authorized publication for an owner trial and selected **free hosting**,
synthetic records, current CSV/PDF downloads and saved weekly archives disabled.
This does not waive the full release requirements or authorize real employee use.
At this intermediate point, owner trial provisioning, unassisted usability,
endurance completion and full archive hosting were unfinished. Provisioning is
now complete; unassisted usability and endurance completion remain open. Full
archive hosting is excluded from the user-selected free synthetic trial.

### Customer deployment

Commit `68a590095bde0e640c74c66865ebab7d948f9da9` was pushed to Master after
its Vercel preview reached Ready and actual Chrome photo navigation/Escape/focus
return passed. The public snapshot publishes only customer pages/artwork.
`trunks-public-deployed-8cehdsp4/result.json` confirms the live
`https://trunksbar.dev` serves all 24 intended customer text files: 21 exact byte
matches and three calendars equivalent after line-ending normalization. All
sixteen private route/export/source probes returned 404; private bodies were not
read. `trunks-public-live-browser-wds31x72/result.json` passes normal phone390/
desktop1180 flows and client-injected failed-photo recovery, with no unexpected
browser errors. This supersedes the earlier deployed viewer recovery gap.

The protected preview cannot be compared by unauthenticated HTTP: those requests
reached Vercel authentication rather than customer content. That run is retained
as unverified, not a private-data exposure or a passing boundary check.

The managed diff scan launcher rejected the valid checkout with “Review changes
requires a non-bare Git worktree with a resolvable HEAD.” Local Git confirms a
non-bare worktree and exact HEAD. No scan ID or canonical result was created; no
replacement no-findings report is claimed. The earlier sealed Standard source
review retains its original limited scope and predates later changes.

### Actual hosted Supabase rehearsal

A data-less disposable branch `codex-release-readiness-20261209` used actual
Supabase Auth, a restricted expiring backend login and database TLS verify-full
with the official Supabase CA. No parent staff rows were copied. Branch-only
coverage and correction lock migrations were applied and exercised. The shipped
server ran on local HTTPS with the dedicated staff-host guard enabled.

`trunks-hosted-branch-ahg40o9x/result.json` passes provider PIN sign-in, current
report reads, revocation/denial, manual role earnings, zero tips, an overnight
corrected two-hour card, archive retry preservation and a real hosted pg_dump
restored into isolated local PostgreSQL17. All sixteen staff tables match, CSV
matches, restored sessions are excluded. Six current completed cards total
$46.00 manual earnings; the separate previous-week zero card makes seven cards.

The actual phone/desktop browser/PDF proof is retained from
`trunks-hosted-branch-9rqth291` and reused by the continued backend/restore run;
this was not one uninterrupted clean run. Harness corrections included an
incorrect expectation for another owner under PIN-owner-scoped login, UUID
serialization, same-major pg_dump, and stable `COLLATE "C"` row comparison
between source en-US and restored C.UTF-8 locales. Canonical multiset comparison
proved the collation-only mismatch was not lost backup rows. No QA product bug
was invented for those harness errors.

`trunks-hosted-api-boundary-74bjj4d9/result.json` passes 24 zero-row Data API
probes across six private tables, two schemas and anonymous/authenticated-owner
actors. Actual provider logout revoked the linked Trunks session.
`trunks-parent-data-api-readonly-fsmrraay/result.json` separately passes twelve
anonymous zero-row probes on the original Pilot. Parent owner credentials and
private response rows were not read. Runtime settings beyond those probes retain
their documented limits. This is not managed Supabase PITR/project restoration.

The disposable branch was deleted after evidence collection; a subsequent branch
listing confirms only the original default branch remains. Its private test
credentials and backups stay outside public/curated evidence.

### Dedicated staff hosting preparation

`TRUNKS_STAFF_ONLY=1` requires the Supabase API, redirects `/` to the owner
console, serves a minimal public health response and necessary static assets,
and returns 404 for legacy/customer routes. Three unit cases pass; actual HTTPS
middleware/calendar/browser profile `trunks-full-server-_i1fphhh` and the hosted
branch rehearsal above also pass this mode. No hosting service has been created.

`deploy/render-staff-pilot.yaml` prepares one free Oregon service with
`gunicorn --config gunicorn_render.py server:app`, four threads, automatic deploys
off, simulations off and private secret placeholders. Customer Vercel hosting
remains separate. The public Supabase CA certificate is included for verified
TLS. The free host will sleep and cannot retain local archives across restart;
the user explicitly selected archived reports disabled for the trial. The
existing paid SQLite Blueprint is not the selected trial configuration.

The parent Pilot still requires the reviewed lock updates, owner enrollment and
restricted runtime credential provisioning before this staff service can go live.
The owner has not yet performed the unassisted walkthrough. Publishing a login
page alone will not be counted as a functioning deployed trial.

### Physical Pride Ledger print

`trunks-physical-print-tvfs7xk7/result.json` records one synthetic one-page Letter
Pride Ledger sent once to queue `HP_OfficeJet_8010_series`, job42. The user
identifies the printer as **HP OfficeJet8015e**. CUPS completed and the user
confirmed **“Printed clearly”**, including readable text and no cut-off columns.
The PDF hash is recorded. This closes the one-page paper check; other printers,
large reports on paper, Acrobat and on-site devices retain separate scope.


### Free trial provisioning follow-up

After the user selected free hosting, the reviewed transactional coverage and
correction lock patches were applied to the original Pilot as migration
`trunks_staff_free_trial_lock_safety`. Pre-change staff function definitions are
retained privately and the three changed function hashes were verified. This
supersedes earlier statements that these patches are absent. Existing employee
rows were not modified.

A separate synthetic trial organization and Auth owner were enrolled with a
hashed random service password and hashed owner PIN. The dedicated
`trunks_staff_free_trial` database login inherits the existing restricted backend
role, has a six-connection limit and timeouts, and has no superuser, BYPASSRLS,
role-creation or database-creation powers. No real employee or owner credentials
were reused. Private Render configuration and the separate test PIN are outside
the repository/evidence collection. This provisioning does not mean Render is
running; actual deployed HTTPS, browser operation and restart persistence remain
required before handing the owner a functioning trial link.


Free trial preflight `trunks-free-owner-trial-preflight-6aaklsv_/result.json`
passes actual provider owner-PIN sign-in, restricted TLS database access, one
synthetic bartender and zero-tip checkout through the shipped Flask test client.
Commit `e38ee6b` was pushed to Master with the reviewed source/configuration and
regressions. All 190 Python cases completed in 55.212 seconds (182 pass, 8 skip),
ResourceWarnings treated as errors, and all 27 JavaScript tests pass.

The user explicitly confirmed private credential import into Render and creation
of the free publicly reachable PIN-protected trial. Render's new-service form is
prepared with $0 Free selected, reviewed start/build commands, `/healthz`, and
automatic deployments off. Credential file upload is blocked by the Chrome
extension's file-URL permission. No Render service has been created and no
credential values have been printed or committed. The private `.env` and
synthetic owner PIN remain in the mode0700 local trial folder. Completing the
approved import is a browser setup step, not a request for renewed deployment
permission. Do not label the staff trial live until the deployment and its
workflow/restart checks pass.


## Generated planning and export properties while deployment import is pending

`trunks-planning-properties-bkj8ldex/result.json` passes **1,000 further seeded
mixed scenarios**, complementing the earlier 1,000 punch/session/earnings cases.
Real disposable PostgreSQL, Flask APIs and private archive files were used.
The initial twelve-case rehearsal caught a harness request missing the required
`cancel: false` field; correcting the request contract produced the clean full
run. No product fix was required.

The model generated 317 Barback, 363 Security and 320 Bartender scenarios;
172 employee declines, 172 ignored offers, 149 cancellations, 164 approvals,
180 owner decisions before acceptance, and 163 owner denials. Versioned schedule
edits reject 1,000 stale second-tab updates. All 1,000 unrelated teammate response
attempts return404. Coverage replays preserve one assignment and one audit event
per transition. The API profile contains 7,302 requests: 4,981 expected200,
1,321 expected409 and 1,000 expected404, without unexpected responses.

Exports include 328 ordinary writes, 343 injected CSV write failures and 329
failures after CSV publication but before completion metadata. Each retry reaches
completed status, preserves row counts, exact elapsed seconds, independent
manual earnings totals and zero-versus-blank representation for its generated
historical Pacific week. All 1,000 completed archives were rechecked against their
completion checksums after all later generated rows. This is API/filesystem
property evidence, not concurrent race evidence, a browser pass or hosted load.

Run `TRUNKS_CHECK_PYTHON=/path/to/python bash scripts/check_staff_schema.sh
--planning-properties 1000`. The runner creates and stops its own local database.
Shell syntax and the new fixture's Python compilation pass.

During the deployment review, current Render documentation confirmed that a
Supabase direct IPv6 endpoint is unsuitable without a paid IPv4 add-on. The free
trial must use the project's actual shared **session pooler on port5432**.
The currently prepared private environment still needs that connection setting
corrected and tested before launch; the precise pooler hostname must come from
Supabase's Connect panel, not a region-derived guess. TLS hostname verification
must remain enabled with the trust chain appropriate to that pooler. No Render
service was deployed with the unverified direct endpoint.


## Live free Owner Console trial — December 9, 6:31 PM Pacific

The user returned control and explicitly asked to finish setup manually. The
approved private environment was imported into Render without displaying or
committing its values. The actual Supabase Connect panel supplied
`aws-1-us-west-1.pooler.supabase.com:5432`; the project-suffixed restricted login
and TLS verify-full with the public Supabase CA passed before launch. Checking
`pg_stat_ssl` behind a TLS-terminating session pooler is not a client-TLS test;
client libpq TLS state and certificate verification were checked instead.

Render service `srv-dcd0tb29lscs73dk2ul0` deployed commit
`a56f5ecb3a23699f5aaefc2700ee1bfc27ee5e15`, deployment
`dep-dcd0tba9lscs73dk2vig`, in 1m42s. The UI reported **Deploy succeeded | Live**.
Free compute remains selected, Python3.13.11, one worker/four threads,
automatic deployment off, and `/healthz` returning200.

- Customer: `https://trunksbar.dev`
- Owner: `https://trunks-staff-pilot.onrender.com/api/staff/owner/console`
- Employee: `https://trunks-staff-pilot.onrender.com/api/staff/team/clock`

Actual CUA Chrome actions verified owner PIN login, the synthetic bartender's
PIN login, a new clock-in, clock-out with manually entered POS12.25/cash3.50,
and owner refresh showing $15.75 and no open shift. Including the initial zero
report gives two completed cards. No split is calculated or transferred.

`trunks-live-owner-trial-ydu1w3r0/result.json` independently passes actual hosted
Auth, thirteen private denial probes, owner organization scoping, one synthetic
employee, two timecards, and real CSV downloads/Pride Ledger generation at
390px and1180px. Each PDF has one nonblank page; the CSV/PDF values agree with
the report. No unexpected browser errors occurred. CUA's download event timed
out, so it was not counted as a download pass; the real Playwright download
files establish that result.

Render's **Restart service** operation reported success. After restart, an
existing stored API session and a fresh owner PIN sign-in both read the same
canonical timecard hash, exact amounts and two records. Both verifier sessions
were signed out and revocation checked. A page reload requires PIN sign-in
because this UI deliberately retains its token only in memory; no browser
persistence claim is made. A later CUA sign-in also opened the protected console.

Saved weekly archives remain disabled exactly as selected for the free trial;
current CSV and PDF downloads work. The free host can sleep, delaying its next
request. This is a synthetic owner-usability trial, not approval to collect real
employee records. The actual owner walkthrough and full release endurance gate
remain open. The customer domain has not been moved or exposed to staff data.

Private configuration and the test owner PIN were retained in the local user's
Application Support directory, mode0700 directory/mode0600 files, outside the
repository, public build and curated evidence. No credential values appear in
this report. The on-site NFC bridge remains a separate local hardware test.

### Interrupted PDF generation

`trunks-pdf-edges-xbops9zh/result.json` adds an actual crash of the fixture-owned
headless Chromium during PrintToPDF's beforeprint phase. All sixteen staff-table
snapshots and the completed CSV archive checksum stayed unchanged. A fresh
browser regenerated the two-page ledger with the three expected employee codes
and exact $199,999,999.98 total. Normal/failed-font geometry, literal text, maximum
amounts, zero/blank values and empty-filter print states also pass. No user's
interactive browser was attached to or crashed by this test.


## Render Pro verification requested by the user

Read-only Render UI inspection confirms **My Workspace — PRO**. The selected
`trunks-staff-pilot` service independently shows **Free, $0/month, 0.1CPU,
512MB RAM** on its Compute page. No subscription or compute setting was changed
by this check. The Free service still sleeps and does not support a persistent
disk; the workspace's Pro status does not itself demonstrate paid compute for
this service. Safe receipt: `trunks-live-owner-trial-ydu1w3r0/render-plan-check.json`.
The earlier free trial choice and disabled archived reports remain in effect.

A fresh local bridge probe returned200 with state`waiting`: the reader bridge is
online but no card was detected at this latest check. This does not undo the
previous real-card enrollment and clock-in/out proof in the isolated local
station; it also does not establish NFC support on the hosted PIN-only pilot.


## Owner walkthrough handoff

The user confirmed the owner is now available to try the live synthetic trial.
The owner received the protected console link and a task list, without procedural
coaching: create a synthetic employee/role, schedule and edit a future shift,
find the existing Trial Bartender's POS/cash amounts, download CSV, open the
Pride Ledger and sign out. The PIN is available only in the private local
Application Support sign-in file. The user was asked to report task outcomes
and points of confusion. Availability and handoff do not establish usability;
the actual owner's results remain pending.


## Mobile Safari simulator attempt — partial evidence

`trunks-mobile-safari-SWJOND/result.json` records a separate temporary iPhone18Pro
with iOS27.0 and real Mobile Safari. The live customer homepage rendered its
header/navigation, hero, happy hour and contact actions; the local customer home
also eventually rendered. Screenshots show actual simulator frames in serve-sim.
This does not establish interaction, recovery or console-health passes.

First startup required 128 seconds of runtime migration. URL-open commands
timed out, with some navigation appearing later. Runtime accessibility snapshots
exposed Safari controls but not the web-page controls; mirror clicks/native text
input did not produce timely confirmable transitions, and a DeviceHub AX query
failed. These are harness/environment limits, not an established customer bug.
The mirror terminal exited with its scoped helper cleanup, the temporary
simulator was shut down and deleted, and its temporary tool profile was cleared.
Existing simulator devices/data were left alone. Mobile Safari workflow and
network-failure coverage therefore remain open.

Simulator initialization overlapped the ongoing local endurance measurements;
these timings include other host activity and are not dedicated-machine or
Render performance estimates. Neither endurance process was restarted.


## Five-way backup/report/write concurrency

`trunks-combined-recovery-1cjpqhx_/result.json` passes 100 barrier-started rounds
of real pg_dump, a real HTTP CSV request, Chromium report refresh/Pride Ledger
generation, an owner correction, and an employee's manual-earnings checkout.
`intervals.json` proves all five measured operations actually overlap in every
round. Each restored backup is a consistent before/after snapshot: correction
count matches the corrected punch, and a closed barback card always has its
exact $1.25 report while an open one has none. Backed-up sessions are excluded.
The live source has one intended checkout and one audited correction per round.

The independent CSV checks admit only the valid adjacent correction/checkout
states. Browser hours and POS/cash/barback summaries, PDF row counts, hours and
earnings match the exact response used by that browser, rather than a later
request that could observe a newer state. All 100 checksum checks preserve the one original completed archive; no new archive is generated
from the subsequently changed source. There are no unexpected browser errors.
These 100 five-way rounds supplement the sixteen pairwise families; earlier
smoke and less strict rehearsal runs are not additional acceptance repetitions.

Runner: `TRUNKS_CHECK_PYTHON=/tmp/trunks-pilot-check-env/bin/python bash scripts/check_staff_schema.sh --combined-recovery 100`.
The first smoke harness mistakenly clicked **Refresh overview** while waiting
for a report response; that action correctly refreshes only the overview. The
fixture now uses **Apply filters**. This was a harness assumption, not a product
regression. The final run includes the strengthened exact summary assertions.
Actual Supabase provider login and hosted capacity are outside this local
PostgreSQL/HTTP/Chromium profile. No product runtime files changed.


## First four-hour frozen workload completed

`trunks-soak-evidence-1bq7_gtx/result.json` reports a passed fixture at
14,409.05 seconds, with 420 cycles, 1,260 completed timecards, 840 earnings
reports, no remaining open/negative-duration cards, no unexpected browser errors,
and an unchanged completed archive SHA-256. The final dump restored all sixteen
staff tables, reproduced the current CSV exactly and rejected backed-up sessions.
The 13,548 measured HTTP calls include expected validation/auth/route denials and
43 deliberately injected database-unavailable503s, each followed by recovery.
Local HTTP p50/p95/p99/max were 0.00601/0.09139/0.11233/0.56903 seconds.
Python peak RSS grew from 115.91 to 136.5MiB while rows and full-ledger pages
increased; the final ledger has 116 pages. This bounded run does not prove the
absence of every leak. The independent observer sampled 471 times, recorded
861.39MiB peak browser RSS and 1,048.58MiB peak fixture-subtree RSS (including
client/backup children, excluding the database daemon), then confirmed process
exit. These are not Render server memory measurements.

The shell log subsequently contains an unexpected-EOF parse error after the
fixture's passing result. Editing the mutable runner while Bash was paused in
the long Python invocation changed the source file it later resumed reading.
The workload/restore evidence remains valid, but the original command is not
represented as a clean end-to-end runner pass. The runner now executes an
in-memory source snapshot, preserving its original argument/path behavior.
The QA-18 old runner was left untouched and subsequently showed the same
post-fixture limitation, recorded in its completed section below. This harness
defect is distinct from application bugs.

### Expanded endurance workload

The first frozen workload and QA-18 candidate did not repeatedly fail/retry
scheduled exports or recover an offline browser during their four-hour window.
Those requirements were previously covered only by separate short failure tests.
`tests/staff_soak_fixture.py` now performs both at cycle1 and every tenth cycle,
proves the failed export has no CSV before a new scheduled invocation recovers
it, checks completed retry checksums, and preserves the original archive.
A deliberate offline report cannot retain print/download actions or claim a
success; reconnecting restores exactly the expected rows. Only the exact
browser-generated offline resource error is expected; all JS page errors and
other console errors still fail. Every cycle also loads an approved frozen
photograph and verifies its bytes, and records page/context and log-byte counts.

`trunks-soak-evidence-vflbplxa` passed a 47.21-second,23-cycle expanded rehearsal,
with three scheduled-write recoveries, three offline recoveries and a final
restore/CSV match. After the runner fix, `trunks-soak-evidence-lc9i5jyi` passed
16.50 seconds/nine cycles with one of each recovery, two reauthentications and
a final restore, and its command exited cleanly. These short runs are not
four-hour evidence. The next run uses the expanded current-code workload and
the frozen runner, without restarting or replacing either earlier profile.


The expanded current-code four-hour run started December9 at **7:09:20PM
Pacific**, requested14,400 seconds at30-second intervals, with owner-session
renewal every600 seconds. Evidence: `trunks-soak-evidence-mbgdedov`; command
session67809, log `/tmp/trunks-expanded-four-hour-soak.txt`. Its manifest
includes the runner/fixture hashes and approved-image hash. The first cycle
verified one actual failed scheduled-write recovery, one offline report recovery,
one image load and no unexpected browser errors. An independent OS subtree
observer is active. The expected end is about **11:09PM Pacific**, followed by
its final restore comparison; no four-hour result is claimed yet. The separate
QA-18 run remains active and is not restarted by this addition.


## Current-source independent security review — December9,7:18PM Pacific

Codex Security Standard scan `621eb081-cafd-4ef9-bf1c-b9f4478fb5d7` was accepted,
sealed and indexed after a read-only current-source review by the parent and
one independent fresh-context baseline auditor. It established **zero reportable
findings** in the six investigated identity/session, tenant/SQL, sensitive-write,
private-report/rendering, publication/ingress and bounded legacy/secret surfaces.
This is not an exhaustive review of all1,365 inventoried files or proof that
no vulnerability exists. The directory-snapshot digest binds the reviewed source;
Git was not the authoritative identity for this managed scan.

The [canonical report](/Users/mac/.codex/state/plugins/codex-security/scans/TrunksBar/unversioned_20261210T031201Z_hfx1_76a/report.md)
and [threat model](/Users/mac/.codex/state/plugins/codex-security/scans/TrunksBar/unversioned_20261210T031201Z_hfx1_76a/threatmodel.md)
are retained by the managed workbench. The model preserves early mapping notes
followed by its completed-source-investigation section; completed findings and
review-state dispositions are authoritative for the final review. No sealed
artifact was hand-edited or replaced. This current-source review supplements
the earlier sealed scan; the prior failed diff launcher remains a failed attempt.

The reviewers traced explicit bearer authority, database-derived employee and
owner identities, role/organization predicates, schema grants/RLS, lock/replay
controls, archive path/mode/checksum rules, literal CSV/PDF rendering, public
build boundaries and credential references. No application execution, service
requests, real credentials or live configuration were used by this source scan.
Other hosted/dynamic release evidence remains separate.

Operational questions remain: verify the intended live ingress/grants/settings;
set an explicit policy before re-enabling legacy Manager venue-wide read access
(the selected staff-only host denies that route); and decide deployment-level
distributed-guessing/availability protection beyond employee per-client PIN
quotas. No supplied rule established that authorized legacy Manager reads are
a vulnerability. Binary/compressed contents and the full optional legacy
business workflow were not exhaustively reviewed. Daybreak account access was
not granted; the advisory did not block local completion. Scan usage still had
a turn-in-progress warning, so final usage accounting is left to the host.


## Bug record TRUNKS-QA-20 — WebKit display-heading readability

- Severity: Medium; public menu and other Display-font headings can become hard
  to read in WebKit when the browser synthesizes bold for the static heavy face.
- Reproduction: Open the built customer menu in Playwright WebKit27.2 at320px.
  The letters in DRINK visually merge. Chrome158 remains readable.
- Root cause: Default heading weight700 triggers WebKit faux-bold over the
  already heavy static Display face. Disabling only synthesized font styles
  restores visible letter spacing without replacing the font or changing data.
- Fix: Add `font-synthesis:none` to the existing Display heading rule in both
  source stylesheets, then rebuild the isolated public output.
- Failing evidence: `trunks-display-font-27dzoxbl/result.json` records the original
  WebKit320px failure: zero background-only interior columns in DRINK. Four
  Chrome widths passed before the fix. The screenshots were visually inspected.
- Regression: `tests/public_display_font_check.py` checks actual rendered pixels,
  excluding outside whitespace, rather than checking for a CSS property string.
  After the fix, all eight Chrome/WebKit cases at320/390/768/1180px pass with
  at least three clear interior columns and no browser errors. Evidence:
  `trunks-display-font-rj0mso0j/result.json` and heading screenshots.
- Affected-feature verification: `tests/public_site_browser_check.py` now supports
  an explicit `--webkit` mode with touch/mobile emulation. The full Chrome run
  `trunks-public-quality-9e9em8yg` and WebKit run
  `trunks-public-quality-n_myhgr0` each pass four widths across normal, slow and
  failed-image modes, stalled-image retry, offline/reconnect, menu categories,
  gallery, events and contact/home navigation. Both separately verify24snapshot
  hashes,55internal targets,16private404s and200HTTP requests at concurrency50.
  WebKit's slow mode uses150ms actual local request delay; it does not claim
  Slow3G bandwidth emulation. The Chrome fixture retains its CDP network profile.
- Scope: WebKit emulation is additional browser evidence, not a completed native
  iPhone/iPad Safari acceptance test. The earlier native simulator remains partial.
  This CSS-only fix is outside the running frozen endurance snapshots; targeted
  current-style checks cover it without restarting their staff/backend workloads.
  Local verification is complete; publication verification is recorded separately.

The post-fix complete Python baseline passed190tests in55.246seconds
(182passed,8intentional legacy skips,0failed), with ResourceWarnings treated
as errors: `/tmp/trunks-font-fix-unit-results.txt`. The JavaScript suite passed
all27tests with no skips: `/tmp/trunks-font-fix-js-results.txt`. The public build
and `git diff --check` also passed. No business-rule, database or staff API code
changed in this fix.


### QA-20 publication verified

The Vercel devteam/trunks-bar preview `7PgKi33uVeUbe7pP2r9MDBHUnHMP`
finished Ready in22seconds from commit`f271766`. Its menu rendered the fix,
searching Paloma returned exactly Casamigos Paloma, and its browser console had
no warnings/errors. After that check, the same commit was pushed to Master.
The production dashboard then confirmed Ready deployment
`FAXwyNH2mjZFYqu4BtNerQLjStFX` serving **https://trunksbar.dev** from`f271766`.

Post-deployment read-only checks pass in `trunks-public-deployed-ra8cd02n`:
all24customer files are content-equivalent (21byte-identical; three normalized
calendar files), and all16private probes are denied. Actual live phone390px and
desktop1180px menu, event, contact and gallery interactions plus client-injected
failed-photo recovery pass with no unexpected browser errors in
`trunks-public-live-browser-gyd3ygzh`. The free Render staff trial remains on
its previously verified deployment; this public typography change did not alter
its database, authentication or hosting plan.


## Owner recovery viewport matrix — December9 evening

The existing detailed HTTP/database/browser fault fixture now accepts an explicit
owner viewport width (`--browser-failures 768`,1024or1180; default390 unchanged).
The authoritative final runs each passed all18named groups with clean command
exit: tablet768px `trunks-browser-failures-22psyke3`, narrow laptop1024px
`trunks-browser-failures-8rsjr5k1`, desktop1180px
`trunks-browser-failures-pfdeq355`. The earlier390px profile remains the phone
failure-recovery evidence. These are54group executions, not54unique behaviors.

Each final run repeats malformed/incomplete overviews and successful replies,
explicit PIN-reset confirmation,5/30-second replies, offline/reconnect,
refresh after a committed write, owner expiry and same-owner draft restoration,
competing correction/schedule versions, another-owner draft isolation and the
15-minute recovery-copy expiry. Existing employee checkout fault scenarios also
repeat, at their fixed768px employee viewport. Each run retains an additional
320/768/1180px200%-text/accessible-control-name sweep. These bounded AX checks
are not a full screen-reader or manual keyboard usability certification.

The first parameterization attempt failed before page creation because an inner
width loop shadowed the new argument; this was a test-harness failure, corrected
by using a separate viewport argument. An intermediate successful run reset the
owner back to390px after its readability sweep, so it is excluded from the new
width acceptance counts. The final fixture explicitly restores and asserts the
requested viewport before the recovery interactions. No product runtime files
were changed for this matrix. Bash syntax, Python compilation and diff checks
pass. Provider sign-in alone is stubbed; actual repository writes, HTTP routes,
audit checks and browser fault handling execute against isolated synthetic data.

These results close the named automated owner recovery width gap. Human owner
and employee discoverability, full assistive-technology checks, native mobile
Safari and production operations remain separate. The current Supabase trial
has no editable employee-profile form; the tested employee access changes are
PIN/setup/deactivation controls. No last-write-wins profile guarantee is inferred
for an absent editor. Schedule and correction conflicts retain their actual tests.


## Bug record TRUNKS-QA-21 — named report-summary accessibility group

- Severity: Low. The Owner Console report-summary `div` had an `aria-label`
  without a naming-compatible semantic role. The label was not exposed as a
  named group; this did not alter records or visible report amounts.
- Reproduction: With a completed synthetic timecard, request the Report summary
  group through the browser accessibility role/name. The original template fails
  in `trunks-staff-keyboard-cxcdc0jy`; the earlier keyboard profile
  `trunks-staff-keyboard-9ul6s678` independently records the axe
  `aria-prohibited-attr` incomplete entry for the same container.
- Fix: Give the existing summary container `role="group"`. Its current label,
  contents, layout, report values and authentication remain the same.
- Regression: `tests/staff_keyboard_fixture.py` now checks the role/name locator
  and Chrome's actual Accessibility.getFullAXTree. The final profile
  `trunks-staff-keyboard-8zmvnbrn` passes both at390and1180px. Its four selected
  WCAG A/AA axe4.14.1 scans have no violations; owner desktop retains two
  partially obscured table-cell contrast incomplete entries. They are not counted
  as passing automated contrast checks. The phone owner and both employee scans
  have no incomplete entries. This is bounded evidence, not full WCAG conformance.
- Full regression:190Python tests completed in56.657seconds (182passed,
  eight intentional legacy skips, zero failures), ResourceWarnings treated as
  errors, in `/tmp/trunks-summary-group-unit.txt`; all27JavaScript tests pass
  in `/tmp/trunks-summary-group-js.txt`. Bash syntax, Python compilation and
  diff whitespace checks pass. No database migration is required.

### Actual keyboard interactions

The new `--keyboard` fixture uses real Tab, typed text, Enter and native select
keyboard type-ahead for owner sign-in, adding a Bartender, selecting that employee,
setting their PIN with explicit confirmation, reviewing reports, downloading CSV,
and initiating print. Employee PIN sign-in, clock-in, a fresh sign-in, manual
POS10.25/cash0 checkout all complete using the keyboard. SQL verifies one closed
card and one exact report per employee; CSV money matches those rows. The report
scroll region receives real arrow keys and scrolls horizontally. Two captured
one-page Pride Ledgers contain the named employee and recorded amounts. These
PDF captures occur before the separate keyboard/native-preview request.

Browser plugin not available; the fixture uses owned local Playwright/Chrome
processes, isolated PostgreSQL and real application HTTP routes. Owner provider
sign-in alone is stubbed. Screenshots were visually inspected; no unexpected
browser errors or document-width overflow occurred. This is not an unassisted
human discoverability trial, a full keyboard test of every workflow, or a human
VoiceOver evaluation.

Earlier harness attempts assumed a different native select key behavior or an
employee heading without its employee ID; those assertions were corrected using
observed browser behavior. A second print request while native preview was active
returned Page-is-already-being-printed; waiting for native preview completion
then timed out. Neither is counted as a PDF/print pass. The final check records
only the actual beforeprint event after keyboard activation, and explicitly leaves
native print-dialog completion uncertified by this headless profile. Separate
Preview/physical-paper evidence remains unchanged.

The frozen endurance profiles retain their original template snapshots; this
one-attribute semantic fix is covered by targeted current-template checks without
restarting them. The user-authorized free synthetic Render trial may be updated
with this reviewed template after the local checks; deployment verification and
any rollback are recorded separately. Roll back to the previously verified staff
runtime if the health check, PIN sign-in, report download, or stored-data checks
fail after deployment. No real-staff production release is implied.


### QA-21 free trial deployment verified

Render service `trunks-staff-pilot` / `srv-dcd0tb29lscs73dk2ul0` remains Free.
The dashboard's Deploy-a-specific-commit flow selected exactly
`ee8e9fc39a97229596fae7b1cb2abaefb341786b`; deployment
`dep-dcd22ikipgvc739uoplg` finished **Deploy succeeded|Live** in2m11s after
starting December9at7:49:30PM Pacific. No environment variables, paid compute,
disk, credentials, schema, or auto-deploy setting changed.

Actual before/after checks in `trunks-trial-accessibility-deploy-b3_jak6a`
verify the pre-deployment owner session remains usable, persisted identity/time/
earnings fields for the two current timecards have the same hash, and13private
boundary probes retain their expected denials. Fresh real owner PIN sign-in,
the named group in Chrome's actual accessibility tree, filtered TB-9001 CSV
row counts and one-page Pride Ledger row IDs/money pass at390and1180px, with
no unexpected browser errors. The selected employee ID also appears once in
each PDF page header; an initial verifier assertion omitted that header and was
corrected after inspecting the actual extracted PDF. It was not a product defect.
Known synthetic employee PIN sign-in/sign-out also passes without new punches
or earnings writes. Sessions from the successful verification run are explicitly signed out; user
sessions are not revoked. No screenshot of the full live employee list was captured, since the
human trial may add data. Only the known synthetic worker was exported.

A separate fifteen-minute, low-frequency HTTPS `/healthz` watch is running.
Its intermediate200responses do not constitute a completed watch or a cloud
CPU/memory/capacity measurement. The two long isolated endurance processes
remain active; no restart was used to apply this presentation-only fix.


The post-deployment health watch completed **900.331seconds** with **31samples,
zero errors**, and a maximum observed HTTPS `/healthz` latency of0.3823seconds.
Evidence: `trunks-trial-accessibility-deploy-b3_jak6a/health-result.json` and
`health-samples.jsonl`. This is a bounded health observation, not a stress test,
Render resource measurement or guarantee of future uptime. The watcher exited
cleanly; it creates no standing automation. No rollback trigger was observed.

At the separate expanded endurance checkpoint of3,549.87seconds,113cycles have
created339completed synthetic cards, with12failed scheduled-write recoveries,
12offline recoveries, zero unexpected browser errors, one database connection,
no idle transactions and an unchanged original archive. It remains incomplete
until the requested14,400seconds and final restore comparison. The QA-18 frozen
profile is also still active, with its documented older wrapper limitation.


## Native Safari request-delay and connection-loss profile

Native **Safari27.2 on macOS** was exercised through CUA against the current
public-only build and the loopback-only fault server now preserved as
`tests/public_native_safari_fixture.py`. Evidence:
`trunks-safari-network-prvgk7k5/result.json`, station metadata, request journal,
AX snapshots and screenshots. The source stylesheet hash matches the QA-20 fix.

The gallery initially rendered with400ms actual per-request delay for HTML/JS.
The first large photograph showed Loading and eventually rendered; the journal
records an actual30.004-second completed image request. Its intermediate timeout
screen was not captured, so this profile does not claim to verify that timeout
UI. The second photograph's connection closed before any HTTP headers. Safari
made several network attempts, then showed the clear Photo unavailable message
and Try again. An explicit retry displayed the correct photograph. The third
photograph returned503and followed the same successful explicit-retry path.
The journal records eight closed connections, two503responses and two completed
retry requests; these are network events, not eight separate user scenarios.

Next remained usable between the failures. Escape closed the viewer and its AX
state confirmed focus returned to the original opening thumbnail. Native Safari
then navigated to the delayed menu and searching Trunks Bull returned exactly one
drink. The current Drink Menu heading was visually inspected and readable.
Only the newly opened test tab was closed; the prior Safari Start Page remained.
The owned local server exited on scoped SIGINT (expected exit130).

This adds actual native desktop Safari delayed-resource and dropped-connection
recovery evidence. It does not certify mobile Safari, an OS-wide offline state,
radio bandwidth, the native Safari console stream, or every customer workflow
under latency. No live site, Mac network setting, private record or credential
changed. Run `node scripts/build_public.cjs` then
`python3 tests/public_native_safari_fixture.py` to reproduce the fixture; use the
printed URL in a fresh Safari tab and record actual observed states.


## Contextual resolution of the two owner table contrast entries

`trunks-staff-keyboard-u6ta15fz` repeats the actual390/1180px keyboard workflow,
AX group, SQL/CSV/PDF and four selected axe scans successfully. The two desktop
Clock in cells still retain their original axe contrast incomplete classification
because of clipping; those entries are not rewritten as axe passes.

A separate measurement reads the actual rendered foreground and ancestor
background layers. It requires opaque text, a solid opaque background behind
transparent layers, no background images, and no opacity/filter/blending/backdrop
effects; unsupported cases fail instead of receiving an invented ratio.
Both cells use **rgb(247,241,233)** text on **rgb(9,9,13)** with a computed
relative-luminance contrast ratio of **17.7128:1**, exceeding4.5:1for small text.
Evidence: `owner-1180-solid-contrast.json`. This resolves the named color
measurement gap without a styling change or a claim that every clipped cell
is always visible. Real keyboard horizontal scrolling has separate evidence.
Full manual assistive-technology certification remains unclaimed.

`tests/accessibility_support.py` preserves this bounded measurement, used only
by the keyboard profile. Its engine scan remains intact. Python compilation,
Bash/diff checks and the full affected keyboard profile pass; no product runtime
or deployment configuration changed for this addition.


## Acrobat compatibility check — approved installation, macOS authorization pending

A fresh application-directory check found no Acrobat/Reader installation in
`/Applications` or the user's Applications folder. Adobe's official
[free Reader page](https://get.adobe.com/reader/) explicitly states that its
download button accepts Terms and Conditions, linked to the
[Reader license](https://www.adobe.com/cc-shared/assets/pdf/legal/licenses-terms/pdf/reader-eula-en-us-20220701.pdf).
The user subsequently explicitly approved the free Reader license and
installation. Adobe's official2026.003.22210DMG was downloaded and its image
checksum verified. Package verification identifies Adobe Inc. (JQ525L2MZD),
a trusted Developer ID Installer chain and successful Apple notarization;
Gatekeeper's installation assessment accepts it. The DMG SHA-256 is
`dc2e553692e4f8140ca5c200b7143a62a759b77594f945f6485674db21d5f1a3`.

The normal macOS Installer reached Standard Install on Macintosh HD, requiring
2.36GB. After Install, its log reports that authorization is being checked and
it is waiting for authorization. The CLI noninteractive attempt also stopped
because a password is required; it did not install the application. Native
control cannot access the protected SecurityAgent authentication app. Manual
takeover was requested for the user to authorize directly in macOS. No Mac
password was requested in chat, security bypass attempted or paid plan selected.
The installation and native Acrobat viewing result remain unverified until that
handoff is completed. This is distinct from the already granted legal approval;
do not ask the user to approve the Reader license again. Preview, browser PDF
and confirmed physical printing retain their separate evidence.


## QA-18 frozen four-hour workload completed — December 9, 8:44 PM Pacific

`trunks-soak-evidence-tn8bns1e/result.json` now records **14,405.71 seconds,
420 cycles, 1,260 completed timecards and 840 earnings reports**. The final
sixteen-table restore matches all persisted rows and reproduces the CSV exactly;
backed-up sessions are rejected. All420samples have exactly three completed
cards and two earnings reports per cycle, one database connection, no idle
transactions, no unexpected browser errors and one unchanged original archive
checksum: `65c1ad2b66e54ecc82a9a78ef085ce10a4ddf24adad5d29ef70b282df4838d6a`.

There are13,548measured HTTP requests:9,294successes,840validation denials,
2,951authentication denials,420route denials and43deliberately injected
DB-unavailable503s followed by recovery. The final local HTTP p50/p95/p99/max
is0.00620/0.09148/0.11396/2.70040seconds. Python peak RSS grew from108.81to
133.8MiB as the report grew from one to116pages. The independent OS observer
finished479samples and confirmed process exit; peak browser RSS was802.64MiB
and peak fixture subtree RSS983.67MiB, excluding the database daemon.

`resource-analysis.json` independently checks all420samples and their invariant
counts. First-/last-quarter median browser RSS is666.16/504.39MiB. Median cycle
interval grows31.665to36.690seconds while each interval includes a30-second
sleep and progressively larger reports; Python CPU per PDF page falls from
0.0744to0.0551seconds. These measurements describe this workload, not proof
that no memory leak can exist or a hosted Render resource/capacity test.

The application fixture and restore passed, **but the shell log ends with the
known unexpected-EOF runner error**. The outer logging command returned zero,
which does not override that diagnostic. An initial progress update incorrectly
called this a successful command exit; the log was then inspected and that
claim corrected. Preserve the distinction between passed workload evidence
and the failed old mutable shell wrapper. No fresh four-hour run was started
to hide this outcome. The already-running expanded workload uses the corrected
in-memory runner and still must finish independently.

This frozen profile predates QA-19 and the later repeated scheduled-write and
offline operations. Later coverage/UI fixes have their separate targeted checks;
this older pass does not certify them. At the separate expanded checkpoint,
179cycles/5,744.41seconds have completed537cards,358earnings reports and18of
each scheduled-write/offline recovery, with an unchanged original archive and
no unexpected browser errors. That checkpoint is incomplete four-hour evidence.


### Test-resource cleanup after the completed QA-18 run

The data volume had only2.6GiBavailable while the Reader installer and the
expanded endurance run were still pending. There were298isolated PostgreSQL
working directories from repeated rehearsals. Only225stopped clusters created
since this active goal began were eligible for cleanup. For each, ownership,
creation time, directory/symlink checks, absence of postmaster.pid and a real
`pg_ctl status` not-running result were checked again immediately before
removing only its `db` working subdirectory. Older directories and the active
cluster were excluded. No backup, collected evidence, source file, live website,
NFC station, user document or active database was removed.

The completed cleanup recovered12,033,978,368bytes (about11.2GiB), raising free
space from2,806,882,304to14,840,860,672bytes at measurement time. Its audit is
`trunks-test-resource-cleanup/result.json` in the safe evidence collection.
This addresses an observed test-host resource limit, not an application bug.
The expanded workload remained alive and progressed through cycle185afterward,
with555completed cards,370earnings reports and19ofeach scheduled-write/offline
recovery. Its live database was not restarted or changed by cleanup.


## Bug record TRUNKS-QA-22 — empty gallery recovery

- Severity: Low; a customer seeing an exported gallery with no curated entries
  received a blank grid without an explanation or an action in that location.
- Preconditions: An isolated public export patches only its exporter process's
  photograph list to empty. No approved photograph or saved customer content is
  removed. The normal deployed list still contains its curated photographs.
- Reproduction: `tests/public_empty_browser_check.py` exports synthetic empty
  events/menu/gallery state, opens Gallery at390px and requires an availability
  message. It failed at that exact assertion in `trunks-public-empty-1evsaaut`;
  `trunks-public-empty-tyv_a0tv/gallery-before-check-390.png` preserves the blank
  grid before the fix. The first diagnostic attempted to capture after the
  browser context had already closed; the later before-check image supplies
  the actual missing visual evidence.
- Root cause: `templates/gallery.html` rendered only the photograph loop, with
  no empty branch.
- Fix: Add a Photo availability section with “No photos are available right now.”
  and explicit links to Explore the drink menu and See upcoming events. Three
  scoped CSS rules span the gallery columns and wrap the links on narrow views.
  Source and saved public photography styles match byte for byte.
- Regression: A new isolated Flask test checks the message/public actions and
  absence of photo triggers/private routes. The actual export/browser fixture
  now verifies empty events, menu, happy hour and gallery at320/390/768/1180px,
  follows the menu recovery link and rejects unexpected console/page errors.
  `trunks-public-empty-a2d5q6lj/result.json` passes all four width groups. Its
  four selected axe4.14.1scans have zero violations; each retains one incomplete
  contrast entry for the existing WEST HOLLYWOOD SVG logo lettering. The new
  message and links have no reported violation; this is not full WCAG certification.
- Verification: Full Python191cases completed in54.860s:183passed/eight
  intentional skips/zero failures, with ResourceWarnings treated as errors.
  JavaScript27cases pass. Python compilation, byte comparison, build and diff
  checks pass. The current127-check role/resource matrix passes in
  `trunks-authorization-matrix-gvmtq7b6`. No staff runtime, schema, report amount,
  saved content or production record was changed by this fix.
- Broader browser verification: Chrome158and WebKit27.2each pass their twelve
  width/network groups in `trunks-public-quality-ga4fxuev` and
  `trunks-public-quality-cq4syghl`, including failed/stalled photograph retry and
  offline recovery. Each also verifies24snapshot files,55local link/image
  targets,16private404s and200local requests at concurrency50. These are
  separate bounded local profiles, not a live hosting load test.
- Release effect: Source/export behavior is fixed and verified. The current
  gallery remains populated; only an isolated empty export exercises the new
  branch. Public deployment verification is recorded separately in the safe
  evidence collection. The independent expanded four-hour run is not restarted
  for this unrelated presentation change and does not certify this later branch.

### Public HTML with JavaScript disabled

`tests/public_nojs_browser_check.py` preserves48actual page/engine/width groups:
home, menu, events, gallery, happy hour and groups at320/390/768/1180px in
installed Chrome and headless WebKit. `trunks-public-nojs-_pb1ybjk/result.json`
passes meaningful headings/content, page identity, no width overflow, readable
full drink list without prices, event detail/reload/back/forward/new-page deep
links, direct gallery image navigation and the call-link target. Search/category
enhancements remain disabled and hidden, so the full static list stays usable.
No contact form is enabled on the public build; the current group inquiry is a
call link, not a tested email/form submission. No social link is invented where
none is present. This is headless rendering and viewport coverage, not native
iOS Safari or a radio-bandwidth simulation.

The first no-JavaScript harness incorrectly searched for a visible enhancement
control; CSS intentionally hides it until scripting enables it. A later local
fixture used the default five-request listen backlog, producing a reset during
parallel lazy-image requests; the fixture now uses128, matching the established
public test server. These are harness corrections, not two additional product
findings. An exact browser-generated `/favicon.ico`404after direct-image viewing
is retained as one expected diagnostic event; all other console/HTTP failures
still fail the final profile. Earlier diagnostic results are retained and are
not counted as extra passes. The final code is reproducible without new browser
dependencies; Browser plugin is not available, so existing Playwright was used.

The promoted repository no-JavaScript fixture was then rerun unchanged in behavior
and again passed48groups in `trunks-public-nojs-razhwig7`. The earlier pass is
historical evidence, not48additional unique scenarios.

## Bug record TRUNKS-QA-23 — employee withdrawal of a coverage offer

- Severity: Medium. The specification requires the original employee to be able
  to cancel their coverage request, but the Supabase Team Clock had no sender
  withdrawal route or control. The initial API regression returned404.
- Fix: An authenticated employee may withdraw only their own future offer in
  Offered/Accepted state, while the shift remains assigned to them. The route
  requires the literal confirmation `withdraw: true`. It atomically closes the
  offer, appends an audit event, and notifies the two employees and active owners.
  It preserves the schedule assignment/version and all timecard/tip records.
  Repeating the same completed withdrawal returns its receipt without duplicate
  audit or notifications. Owner decisions, shift changes and expired sessions
  return safe conflicts or sign-in recovery. Session expiry is checked again
  after lock waits. Owner notification keys are locked before employee/schedule
  rows to match the existing owner operations' lock order.
- UI: **Withdraw offer** opens an inline explanation. **Keep offer** receives
  initial focus so pressing Enter does not confirm accidentally. A confirmed
  save refreshes the employee's current schedule. Corrupted/missing receipts
  do not claim success; retries are idempotent. After a previously unconfirmed
  offer is closed, a new offer receives a fresh request ID.
- Additional reproduced recovery defect: a delayed withdrawal reply could put
  the first employee's success message onto a kiosk now signed in as another
  employee. `trunks-coverage-browser-9rx8519t` fails that real delayed-reply check.
  The handler now captures and rechecks the submitting session before updating
  the current screen. The qualifying run waits for the old handler to finish;
  an earlier, premature handoff assertion is not counted as evidence.
- API/database evidence: `trunks-coverage-states-ih3nkb5y` passes14groups/88requests;
  `trunks-authorization-matrix-iq81s_n_` passes141matrix checks, including sender,
  recipient, peer, owner, cross-tenant and invalid/expired/disabled sessions.
  These include permitted controls and are not141denial-only checks.
  `trunks-coverage-withdraw-races-jlsu4ppb` passes100pairs each for withdrawal
  versus accept, owner approval, duplicate withdrawal and owner denial. Every
  pair verifies the winning status, assignment/version and exact audit/notice
  counts. The original500coverage race pairs also passed in this same run.
- Browser evidence: `trunks-coverage-browser-gag763cn` passes40groups at
  320/390/768/1180px using actual local HTTP/PostgreSQL. Pacific/Tokyo/London
  contexts cover approve/decline/deny/ignore/owner cancellation, withdrawal
  before/after acceptance, damaged receipts, stale approval conflicts, reoffer
  after an unconfirmed save, Enter-key cancellation and a true kiosk handoff.
  Sixteen selected axe scans report zero violations and zero incomplete rules;
  this is bounded automated accessibility evidence, not full conformance.
- Baseline:193Python cases (185passed, eightintentional skips) in55.902s and
  27JavaScript cases passed. Source/migration whitespace checks pass. The new
  timestamped migration replays twice before the14state-group check.
- Deployment: The associated QA-03 owner lock fix is already hash-verified in
  hosted Supabase. The withdrawal API/UI itself is local and awaits application
  security review and Render deployment. The four-hour endurance run uses its
  frozen earlier source snapshot; these targeted checks qualify the later patch
  separately and do not restart or relabel that long run.

### QA-23 follow-up: stale tabs, credential locks and assertion quality

The independent local patch review found a further recovery edge: tab A can
lose the creation receipt, tab B can withdraw the saved offer, and tab A can
retry without refreshing. The old SQL idempotency receipt returned the existing
UUID, which the API described as Offered even when the row was Cancelled.
`trunks-coverage-browser-g7_gdthx` reproduces the false **Coverage offered**
message. The repository now checks the persisted status inside its locked
transaction; a closed replay returns409 with `coverage_offer_closed`. The client
clears that matching pending ID directly and optionally refreshes. A deliberate
new submission uses a fresh UUID. Creation and recipient-response messages also
check the submitting session after asynchronous work, matching withdrawal.

The supporting PIN-reset/setup methods now explicitly lock the active owner
before the employee, with a compatible owner `FOR NO KEY UPDATE` guard. Tenant
checks, employee serialization, fresh access-version checks, reset revocation
and audit writes remain in the same transaction. Offline review found no change
to these authorization properties. The hypothesized additional joined-rowmark
deadlock was **not reproduced**:200ordinary concurrent withdrawal/reset/setup
pairs passed in `trunks-coverage-access-races-g2rp3qri` before this hardening.
An independent forced-cycle validation attempt was rejected for possible
cybersecurity risk and did not execute. The concern is not another counted bug.

Codex Security's native diff launcher rejected the valid local Git range before
creating a scan ID, reporting **Review changes requires a non-bare Git worktree
with a resolvable HEAD**. Local `git rev-parse` confirms a non-bare worktree and
both revisions. No replacement canonical scan/report was fabricated. Offline
assignments reviewed the changed SQL, API/repository and client/publication
paths; the parent reviewed the test/runner changes. These are bounded local
reviews, distinct from the earlier sealed Standard scan. Daybreak access was
not granted; that advisory did not gate local review.

The installed signed CodeRabbit CLI0.9.3 completed a review of all17changed
files in `fc41a29..46467e8`, reporting five minor test-quality issues, not five
new product vulnerabilities. The revised fixtures address them: exact request
UUID locators, exact notification destinations/IDs, winning endpoint/status
agreement, owner credentials issued near their API calls with renewal, and
natural session expiry after a proven lock wait. The strengthened state profile
`trunks-coverage-states-rzbtrzn5` passes14groups/94requests. Browser viewport
fixtures now retire their synthetic assignments between widths to stay within
the real30-upcoming-shift projection; older global-title/fixture-overflow
diagnostics are retained as harness failures, not product findings. A separate
follow-up CodeRabbit review of `46467e8..6be28fb` completed and identified one
major **test-harness** defect: renewal reused an existing provider session UUID,
so `ON CONFLICT DO NOTHING` could reject renewal on a long fixture run. The new
renewal regression reproduces that assertion failure without a ten-minute sleep.
The helper now creates a fresh synthetic provider session, verifies the new
application credential and revokes the previous test credential. This finding
does not change the product bug-severity totals. It did not occur during the
already completed100-repetition runs; those runs finished before renewal.

The final app baseline passes193Python cases (185passed/eightintentional skips)
in259.288s, while other local stress jobs shared the Mac, and27JavaScript cases.
`trunks-authorization-matrix-kfy__8kg` passes141checks. The latest full coverage
race profile passes the original500pairs,400withdrawal pairs in
`trunks-coverage-withdraw-races-n8paefcd`, and200ordinary credential/withdrawal
pairs in `trunks-coverage-access-races-fm1uv6c3`. Each family has100repetitions;
earlier reruns are not extra unique scenarios. A separate owner-conflict run
passes100PIN-reset,100setup-code and100schedule-edit pairs; its desktop/mobile
browser steps recover stale forms and redeem the winning setup code.

The strongest current browser evidence is `trunks-coverage-browser-4vh63h08`:
44groups at320/390/768/1180px,16selected axe scans, zero violations/incomplete
checks and zero unexpected browser errors. It includes an intentionally failed
status refresh after the terminal-offer conflict, followed by a successful
deliberate re-offer with a new UUID. Twelve exact expected409/503console events
are retained separately. The earlier44-group run `trunks-coverage-browser-u6vs52in`
had no axe engine supplied and therefore has **zero** accessibility scans; it is
not counted as16scans. The first axe-enabled attempt `trunks-coverage-browser-t53srxk9`
exposed a fixture timing race: a pending manual refresh could replace its
confirmation row. The qualifying harness waits for the refresh handler to
finish before acting. This was a harness synchronization fix, not an automatic
polling/product behavior change.

The renewal regression passes in `trunks-coverage-owner-renewal-2sqvlhp2`, using
two real local stored provider/application sessions and advancing only the
fixture's renewal-age marker. The old credential is revoked and the new one
resolves correctly. A short `--coverage-races 1` run then passes all11families;
this is focused renewal smoke coverage, **not another100-repetition run**. The
final CodeRabbit review of `6be28fb..cdc16ad` completes with zero findings across
its three changed files. Earlier reviews and their resolved test findings remain
retained, without inventing a replacement managed security scan.

The verified application changes are saved on Master in `46467e8` and `6be28fb`;
`cdc16ad` carries the final harness/evidence refinements. Publication to Git and
Render deployment are separate. The hosted Supabase migration is already
applied; the live Render application still runs `ee8e9fc` and does **not** have
the new withdrawal control yet. Customer snapshot/artwork files are unchanged
by this patch. Native desktop work remains paused for the user's pending macOS
Installer authorization; no desktop-control workaround was used.

## Bug record TRUNKS-QA-24 — expired coverage presentation

- Severity: Medium; a recoverable coverage-state/presentation error affecting
  the original employee and owner. The database already rejects acceptance or
  approval once the shift starts, but an unanswered/accepted offer still showed
  waiting text and an **Approve** button after refresh.
- Before evidence: `trunks-coverage-states-o_4fvn1c` fails because no expiry flag
  is projected. The actual browser profile `trunks-coverage-browser-evpmseck`
  displays **Waiting for teammate response** for an in-progress shift when the
  expected outcome is **Offer expired**. No late transfer or data corruption
  was demonstrated; the existing API time guard rejects the operation.
- Fix: The authenticated employee and owner projections derive expiry from
  PostgreSQL's server clock. Team Clock explains that the offer expired and the
  original assignment has not changed, and hides withdrawal for that expired
  offer. The owner's row says **Expired**, explains the consequence and offers
  **Close expired offer** instead of Approve. Closing uses the existing audited,
  idempotent denial action. No new schema, scheduled job, stored status, public
  route, grant, timecard write or tip calculation is introduced. The original
  Offered/Accepted history remains intact until the owner closes the request.
- API/database verification: `trunks-coverage-states-yr9qscz9` passes14groups and
  96requests, verifying the expired projection, no withdrawal, rejected late
  acceptance/approval, original assignment and unchanged audit before explicit
  owner closure. `trunks-authorization-matrix-e1514tal` passes141checks.
- Browser verification: `trunks-coverage-browser-j55r3t75` passes52groups across
  320/390/768/1180px with Pacific/Tokyo/London contexts. Both an in-progress
  unanswered offer and a completed-shift accepted offer display expiry; the
  recipient no longer has an incoming offer, approval is absent, and owner
  closure saves Denied while retaining the original employee. Sixteen selected
  axe scans report zero violations and zero incomplete checks; unexpected
  browser errors are zero. The baseline remains193Python cases (185passed,
  eightintentional skips) plus27passed JavaScript cases. Python time56.398s.
- Harness correction: `trunks-coverage-browser-mkcwkf9g` attempted to rewind
  two synthetic shifts into overlapping ranges, and the existing exclusion
  constraint correctly rejected that setup. The qualifying run uses separate
  in-progress and completed ranges. This diagnostic is not a product finding.
- Deployment: This expiry presentation fix is verified locally and awaits the
  application rollout, together with QA-23. The running endurance workload keeps
  its original frozen source; these targeted checks qualify the later display
  change separately. The full release decision remains NOT READY.

## Bug record TRUNKS-QA-25 — identify the shift before deciding coverage

- Severity: Medium; the Owner Console coverage row showed two names and a state
  but omitted the shift's dates, times, role and employee IDs. Multiple offers
  between the same people, or offers from employees sharing a name, were not
  clearly distinguishable before a decision. This is a decision-context defect;
  no incorrect database transfer was demonstrated in the before check.
- Reproduction: `trunks-coverage-browser-wep2jzbz` opens a real pending offer and
  fails the new **Shift:** assertion. Its visible row contains only names,
  Offered, Approve and Deny. The existing owner API already supplied timestamps,
  but the browser did not display them.
- Fix: The authenticated owner projection adds the two existing employee codes
  and scheduled role. The row displays those codes, role and full start/end
  dates/times in Pacific time, including PST/PDT. Optional new field types are
  checked; names/codes and timing strings use textContent. No permissions,
  approval policy, assignment write or tip/report calculation changes.
- Verification: `trunks-coverage-browser-_n5jxcme` passes56groups across
  320/390/768/1180px. Independent Python ZoneInfo expectations check both dates,
  clock times and zone labels while owner browsers use London time. Four added
  cases create simultaneous offers from two employees with identical names and
  matching shift times, then select the intended sender by employee ID. Only
  that request is approved/transferred; the other remains Offered with the
  original employee, and the approval audit identifies only the selected offer.
  The synthetic remainder is deliberately denied during cleanup.
- Accessibility/browser health:16selected axe scans report zero violations and
  zero incomplete checks; unexpected browser errors are zero. The390px duplicate
  row screenshot was visually inspected: IDs and dates wrap readably, both
  controls remain visible, and the two offers are distinguishable.
- Regression:193Python cases completed in72.772s (185passed/eightintentional
  skips),27JavaScript cases passed, and the141-check authorization profile
  `trunks-authorization-matrix-3rwij9fb` passed. These counts retain their scopes
  rather than adding earlier reruns as new unique tests.
- Review preparation: QA-24 and QA-25 were held locally for the free CodeRabbit
  window. The first review attempt for this
  continuation returned a free OSS rate limit with a29-minute wait, not a review
  result. Its retry is scheduled no earlier than December9,10:44PM Pacific and
  checks the intended commit before starting. Render CLI is not installed;
  native desktop work still waits for the user to return from Installer.

### December9,10:47PM Pacific — coverage review completed

The deferred review resumed at10:44PM after checking commit
`a83d846140b49da18b424ebb8c4608691e7fb241`, using base
`718159577fdc45ff072685cb21c285ce119c6d03`. It completed at10:47:29PM with
exit0 and zero findings across all seven changed files. The local tests and
bounded reviews now qualify the expiry/decision-context source for publication.
This is a CodeRabbit patch review, not a replacement managed Codex Security
scan or proof that the entire system is free of vulnerabilities.

Render application rollout remains separate and pending the native desktop
handoff. The four-hour workload subsequently completed with its own terminal
restore and actual runner-exit evidence below. The full release decision remains
NOT READY.

## Final expanded endurance result — December 9, 11:10 PM Pacific

This final result supersedes the earlier running/checkpoint notes for
`trunks-soak-evidence-mbgdedov`. The named endurance gate is closed. The fixture
ran for **14,408.724 seconds (4 hours and 8.724 seconds)**, completed its final
restore, and the existing runner handle67809 returned actual exit0. Observer
handle79577 also returned exit0. `runner-terminal.json` records both terminal
observations; completion was not inferred from a result file or an outer tee.
The expanded runner emitted no parse error. The older two wrapper failures
retain their historical failed-runner status.

| Measurement | Final observation |
| --- | --- |
| Completed cycles | 415 |
| Synthetic completed timecards / earnings reports | 1,245 /830 |
| HTTP requests | 13,825:9,610HTTP200;830HTTP400;2,928HTTP401;415HTTP404;42HTTP503 |
| Expected-status mismatches / unexpected browser errors | 0 /0; the non-200 responses are deliberate invalid, revoked, private-resource or outage cases, not13,825successful requests |
| Local HTTP p50 / p95 / p99 / maximum | 0.00630 /0.09180 /0.11510 /2.47687 seconds |
| Scheduled-write failure followed by next scheduled recovery | 42 |
| Browser offline/reconnect recoveries | 42; maximum0.87129seconds;42expected offline console entries kept separate |
| Approved-image loads | 415, checked against the approved bytes/hash |
| Owner session renewals | 23 |
| Final generated Pride Ledger | 114pages |
| Final database connections / idle transactions | 1 /0; sampled maxima also1 /0 |
| Isolated restore | All16staff tables equal; regenerated CSV equal |
| Original completed archive | Unchanged SHA-256 `bb6f664f3fd131412437fa40470ab5f1b5fe670307e8d82c287c3aaecff082c5` |
| Fixture samples / independent OS samples | 415 /478 |
| Initial / final Python peak RSS | 111.42 /138.30MiB |
| Peak sampled browser RSS / fixture subtree RSS | 990.80 /1,195.33MiB; database daemon excluded |
| First / last quarter median browser RSS | 560.64 /607.55MiB |
| First / last quarter median cycle interval | 31.60 /36.82seconds, including30-second sleep and growing report size |
| First / last quarter median Python CPU per PDF page | 0.0721 /0.0573seconds |
| Evidence growth during observer window | 5,450,564bytes;350to517files |

The run uses real local HTTP, PostgreSQL and Chromium, with provider login
stubbed and a stored database-backed owner session. It exercises punches,
earnings, corrections, coverage, reports, approved images, intermittent
dependency failure and restore. The manifest preserves its frozen source
hashes. Later withdrawal, expiry and owner decision-context patches have their
separate qualified race/API/browser evidence; this result is not four hours on
those later revisions.

Resource measurements do not prove an absence of memory leaks. Browser median
RSS increased about8.4%, while report data and PDF pages grew; cycle intervals
also include the fixed sleep. Python CPU per page did not increase in the
sampled quarters. No unclosed transaction or connection accumulation appeared
in the samples. The OS observer started after the fixture and covers its own
window, not every allocation. Browser RSS is client-side Chromium consumption,
not Render service RAM. These local measurements do not establish hosted
capacity, zero queue delay or full production session-retention behavior.

Safe collected files include `result.json`, `samples.jsonl`,
`process-observation-result.json`, `process-observations.jsonl`,
`resource-analysis.json`, `runner-terminal.json`, `manifest.json` and the
synthetic `latest-ledger.pdf` under the collected profile directory. Raw backup
dumps, station credentials and private session state are excluded.

### Current rollout and remaining acceptance checks

The source baseline remains220tests:185Python passes, eight intentional Python
skips and27JavaScript passes, with no failures in those latest full runs.
The latest focused coverage qualification has56browser groups,16selected axe
scans with no violations/incomplete checks,141role/resource checks and14state
groups/96requests. These scoped figures are not added to older reruns as unique
tests. There are24locally fixed findings (five high,15medium,four low); no
critical finding was established. Local fixes do not establish deployed fixes.

Read-only served-asset verification still matches the Render trial's prior
`ee8e9fc` client source, rather than the latest qualified coverage UI. The first
owner-script request timed out after30seconds; a bounded retry returned200for
both owner and clock scripts with their expected previous-source hashes. The
timeout's cause is unverified. Asset matching does not independently establish
the backend revision or current billing plan. The last native Render check
showed a Pro workspace with this service on Free compute; no paid compute or
storage was enabled. The approved free trial continues to exclude saved weekly
archives while retaining direct CSV/PDF downloads and Supabase records.

**Release decision: NOT READY.** Core local workflows, report agreement,
integrity, bounded authorization and recovery retain high confidence within
their stated profiles. Overall release confidence remains medium. Required
open checks are the actual owner's unassisted walkthrough, native Acrobat
viewing after the user returns desktop control and deployment/verification
of the latest qualified staff changes. These are verification/rollout gates,
not newly discovered application defects. The broader release also needs its
durable archive/scheduler operating arrangement; it is deliberately outside the
accepted free synthetic trial. Managed project/Auth recovery, full manual
accessibility and production capacity remain unverified operational scope.

The ACR122U and physical card already passed the isolated local reader test
with a new test employee. That does not enroll the card in the cloud PIN trial.
On-site iMac, physical keyfob and QR integration remain separate physical tests.
The HP OfficeJet8015e one-page paper test passed with the user's confirmation;
Preview and browser PDF checks do not substitute for Acrobat. No raw card UID,
PIN, credential or real employee record is included in the collected evidence.

Recommended next action: the user returns desktop control; finish native
Reader verification, deploy the reviewed staff
revision to the existing free trial, then record the owner's actual outcomes
before changing the release decision. No additional paid hosting purchase is
required for that approved synthetic trial.

## Installed Acrobat receipt — read-only follow-up

An independent read-only filesystem/package check after the final endurance
report found `/Applications/Adobe Acrobat DC/Adobe Acrobat.app`, version
26.003.22210, with its executable present. The application package receipt
records installation on December9 at9:01:59PM Pacific. Deep strict codesign
verification returned exit0; its Developer ID is Adobe Inc., teamJQ525L2MZD,
with a stapled notarization ticket. This supersedes the earlier observation
that installation was still unverified. The unified application bundle's
`com.adobe.Acrobat.Pro` identifier alone does not establish a paid entitlement;
no paid subscription, sign-in or activation was performed by this check.

No application was launched or controlled. Manual takeover remains pending
because the user has not explicitly returned desktop control. Native PDF
opening, rendering, first-launch prompts and print compatibility therefore
remain unverified. The read-only receipt cannot establish those outcomes or
substitute for the actual owner's walkthrough. Safe receipt:
`acrobat-installation-readonly.json` in the collected evidence directory.

## December 9 late evening — native PDF verification and Render update

The user explicitly returned desktop control and requested completion of the
PDF checks and Owner Console update. This section supersedes the earlier
pending native handoff, Acrobat and staff-rollout notes. The broader release
decision remains **NOT READY** until its separate human/operational gates are
met; those gates do not mean this requested deployment failed.

### Owner Console deployment

The existing `trunks-staff-pilot` Render service was manually deployed at the
exact reviewed Master revision
`f7b70c680deb35e0063e5ec650133138a691bd50`. Deployment
`dep-dcd580mq1p3s739m7ohg` started at **11:25:54 PM Pacific** and reached
**Deploy succeeded | Live at 11:27:24 PM**, a 1 minute 30 second deployment.
The dashboard and build/start logs identify that exact revision. The service
still shows **Free** compute. No environment variables, credentials, service
plan, disks or deployment protection were changed. Automatic deployment was
not enabled. The previous application revision remains `ee8e9fc` for rollback.

The deployed code includes sender withdrawal, rejection of stale terminal
coverage offers, explicit expiry presentation, and owner decision rows with
employee IDs, role and Pacific shift dates/times. These business paths retain
their earlier local qualification. The bounded hosted checks below do not
create coverage requests or claim to rerun the full race matrix on Render.

| Hosted check | Observed result |
| --- | --- |
| Reviewed owner/clock JavaScript and owner CSS | All three served files match the reviewed source bytes and SHA-256 |
| Owner PIN sign-in, desktop 1180px and phone 390px | Passed against actual Render HTTPS and Supabase-backed sessions |
| Known synthetic employee report | Two TB-9001 records; current CSV exactly matches the earlier deployment's CSV, including timestamps, durations and earnings |
| CSV and Pride Ledger downloads | Both viewports match POS $12.25, cash $3.50, total reported $15.75; each generated PDF is one nonblank page |
| Reload and sign-out | Reload requires a fresh PIN because bearer tokens stay in memory; reauthentication works and saved rows remain unchanged; explicit sign-out returns to login |
| Employee Team Clock, 390px | Known synthetic TB-9001 identity, PIN sign-in, outgoing coverage section, reload/fresh sign-in and sign-out pass; no punches created |
| Private resources | Nine private file/page paths return 404; four unauthenticated staff APIs return 401 with private no-store responses |
| Saved weekly archives | Still disabled for the user-selected free synthetic trial; direct CSV/PDF downloads remain available |
| Browser health | Zero unexpected errors in the completed owner checks; zero unexpected page errors in the employee check |

Only the already known synthetic TB-9001 report was exported. No employees,
schedules, coverage requests, punches or earnings were changed. Screenshots
capture the filtered report table, not the full employee directory. The fresh
checks do not establish continuity of a browser bearer session across the
deployment, because no before-cutover browser session was captured this time.
Existing persistence evidence and the exact prior CSV comparison retain their
separate scopes.

The temporary deployment harness initially made two incorrect assumptions:
reload would retain a memory-only bearer token, and rendered heading text would
retain mixed case. The harness was corrected to require fresh PIN entry,
verify unchanged saved rows and use the stable employee ID/accessible heading.
An independent live status check confirms the expected employee ID, code and
baseline name. These are recorded test-harness corrections, not additional
application findings. Browser plugin not available; the existing Playwright
fallback was used for the owned application smoke checks.

### Native Acrobat verification

Adobe Acrobat **26.003.22210** opened the actual local PDFs through its native
File/Open interface. An initial blank application window recovered after a
graceful restart and explicit File/Open. No application preferences, security
protections or paid activation were changed.

- The earlier one-page synthetic report renders its complete table, branding,
  two records and exact $12.25/$3.50/$15.75 values. Its native HP OfficeJet 8010
  queue print preview shows Letter landscape, 11 by 8.5 inches, page 1 of 1,
  with 93% shrink and no cut-off columns. The preview was cancelled; no extra
  paper job was submitted. The earlier user-confirmed HP 8015e paper test
  remains the physical-print evidence.
- Both pages of the edge report render. Long unbroken names wrap within their
  cells, accented and literal markup-like text remain legible, maximum amounts
  fit, and zero versus blank earnings remain distinct. The second page shows
  the owner review section and the manual-earnings note.
- The 47-page golden ledger was inspected at pages **1, 24 and 47**. Native
  navigation confirms 47 pages; the first-page totals, middle-page repeated
  headers and corrected 4h05m record, role-specific blank earnings, and final
  owner review page render correctly. This is a native sample inspection,
  not a claim that all 47 pages were manually inspected.
- The new PDF generated by the deployed `f7b70c6` console was also opened in
  native Acrobat. All table columns, two synthetic records, 22-second duration,
  exact earnings, generated timestamp, review lines and manual-earnings note
  render legibly. No PDF file was edited or uploaded.

Safe evidence is in `trunks-render-reviewed-update-olpgdj8t`: `deployment.json`,
`result.json`, `acrobat-native-result.json`, `harness-adjustments.json`, filtered
CSV/PDF files and browser report screenshots. Native visual screenshots and
accessibility observations are in this chat; no saved native screenshot file
is claimed. The post-deployment health watch completed **900.202 seconds**, with
**31 samples, zero failed/invalid responses and maximum latency 0.6118 seconds**.
The actual command handle89597 returned exit0. `health-result.json` and
`health-samples.jsonl` preserve the observations. This is bounded HTTPS health
monitoring, not a memory/CPU/capacity guarantee. No rollback trigger occurred.

The requested native PDF testing and existing free Owner Console update are
complete. The broader acceptance report still awaits the actual owner's
unassisted results and its separately scoped operating arrangements.

---
name: nfcfix
description: Diagnose and restore the ACR122U NFC reader for the TrunksBar Team Clock on the owner iMac, without a TrunksBar project checkout.
---

# NFC fix

Use this skill when the operator invokes `$nfcfix` in Codex from any directory, or asks to fix NFC scanning on the owner iMac. Work toward a successful authorized test scan, and report the exact blocker if physical access or operator action is needed. The bundled [reader bridge](scripts/reader_bridge.py) needs only Python's standard library and macOS PC/SC; a TrunksBar project checkout is not required on the iMac.

## Establish the right machine and flow

- Identify the machine with `system_profiler SPHardwareDataType` before interpreting USB, process, or dependency results. The owner iMac is the target. If Codex is running on another Mac, use an already authorized connection to the iMac if one exists; otherwise ask the operator to run Codex on the iMac. Never present another Mac's results as iMac findings.
- The normal Team Clock bookmark is `https://team.trunksbar.dev/api/staff/team/clock`. Its NFC button requests `http://127.0.0.1:8765/scan` on that same Mac. The bundled bridge is local. `http://127.0.0.1:8765/clock` is a fallback kiosk page if the hosted page's browser request to the bridge is blocked; do not describe it as the normal bookmark.

## Isolate the failure

1. Check USB and PC/SC visibility with `system_profiler SPUSBDataType` and `system_profiler SPSmartCardsDataType`. If needed, use `ioreg -p IOUSB -w 0` and enumerate PC/SC reader **names** using the system framework. Never print a card UID. The expected model is ACS ACR122U. An installed driver alone does not prove that the reader is attached.
2. If the reader is absent from USB, ask the operator to reseat it, try a direct port or known working data adapter, then recheck. If it still does not enumerate, report a hardware, cable, port, or adapter blocker. Do not try to repair this with Python packages.
3. Check that Python 3 is available and whether port 8765 has a listener (`lsof -nP -iTCP:8765 -sTCP:LISTEN`). The bundled bridge calls macOS PC/SC through `ctypes`; it does not need `pyscard` or project dependencies. Identify the process behind an existing listener before starting a second bridge.
4. When the reader is visible, run `scripts/reader_bridge.py` adjacent to this `SKILL.md` with Python 3 on the iMac. Keep it running during the scan. The bridge binds only to `127.0.0.1:8765` and is configured for `https://team.trunksbar.dev`.
5. On the iMac, test **Start NFC scan** at the normal hosted bookmark. Distinguish a failed local request, a bridge response reporting no reader, a 15-second scan with no card, and a badge sign-in failure. Use the browser's Network or Console details when needed. If the hosted page cannot reach the local bridge because of browser policy, test the local `/clock` fallback before changing browser or server security settings.
6. Use an authorized test card or keyfob to confirm detection. A successful reader scan is separate from badge enrollment and from a production clock punch. Do not create production attendance records while diagnosing.

## Fix and stop conditions

- Apply reversible local fixes supported by the findings, such as selecting the working interpreter or starting the bundled bridge. Ask before installing software, editing project or skill files, or enabling a persistent startup service. Review the concrete proposed change before requesting that approval.
- Never expose owner PINs, tokens, credentials, or raw card identifiers in commands, logs, or the report. Do not enroll, disable, or replace badges as a diagnostic shortcut.
- Stop when an authorized test scan works, or when a specific physical, access, approval, or backend blocker prevents further progress. Report PASS, FAIL, or NOT TESTED for USB detection, PC/SC enumeration, bridge listener, browser scan, and badge sign-in; include the relevant error, changes made, remaining action, and how to undo any local change.

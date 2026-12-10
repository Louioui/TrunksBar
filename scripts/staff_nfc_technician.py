"""Enroll or disable a pilot NFC badge from the technician's Mac.

Run with: python3 scripts/staff_nfc_technician.py enroll TB-0001 card
"""

import argparse
import getpass
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nfc_bridge import MacReader, credential  # noqa: E402


PILOT = "https://trunks-staff-pilot.onrender.com"


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api(opener, path, *, token=None, payload=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = Request(PILOT + "/api/staff/" + path, headers=headers,
                      data=json.dumps(payload).encode() if payload is not None else None)
    try:
        with opener.open(request, timeout=75) as response:
            return json.load(response)
    except HTTPError as error:
        try:
            detail = json.load(error).get("error", "Request failed")
        except (ValueError, AttributeError):
            detail = "Request failed"
        raise RuntimeError(f"{detail} (HTTP {error.code})") from None
    except URLError:
        raise RuntimeError("Cannot reach the staff pilot. Check the connection.") from None


def find_employee(overview, code):
    matches = [employee for employee in overview.get("employees", [])
               if employee.get("employee_code", "").upper() == code.upper()]
    if len(matches) != 1:
        raise RuntimeError("Active employee ID not found in this owner's organization.")
    return matches[0]


def read_card(reader, timeout=15):
    print("Hold the new NFC card or keyfob on the ACR122U reader…")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        uid = reader.read_uid()
        if uid:
            return credential(uid)
        time.sleep(0.2)
    raise RuntimeError("No card detected. Check the reader and try again.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enroll", "disable"))
    parser.add_argument("employee_code", help="Employee ID such as TB-0001")
    parser.add_argument("kind", choices=("card", "keyfob"))
    args = parser.parse_args()
    if not args.employee_code.startswith("TB-") or not args.employee_code[3:].isdigit():
        parser.error("Supply an employee ID such as TB-0001")
    kind = "NFC_CARD" if args.kind == "card" else "NFC_KEYFOB"
    opener = build_opener(NoRedirects())
    token = None
    try:
        pin = getpass.getpass("Owner authorization PIN: ")
        try:
            token = api(opener, "owner/sign-in", payload={"pin": pin})["token"]
        finally:
            del pin
        employee = find_employee(api(opener, "owner/overview", token=token), args.employee_code)
        if args.action == "enroll":
            scanned = read_card(MacReader())
            result = api(opener, f"owner/technician/nfc/{employee['id']}", token=token,
                         payload={"kind": kind, "credential": scanned})
            print(f"{args.employee_code.upper()}: {args.kind} {result['status'].replace('_', ' ')}.")
        else:
            result = api(opener, f"owner/technician/nfc/{employee['id']}/disable", token=token,
                         payload={"kind": kind})
            print(f"{args.employee_code.upper()}: {args.kind} {result['status'].replace('_', ' ')}.")
    except (RuntimeError, KeyError, ValueError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        if token:
            try:
                api(opener, "owner/sign-out", token=token, payload={})
            except RuntimeError:
                pass


if __name__ == "__main__":
    main()

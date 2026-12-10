# Live NFC pilot on a Mac

The ACR122U can read either an NFC card or an NFC keyfob. The badge must be enrolled once before it signs an employee into the hosted Team Clock. The owner console does not show badge controls; the technician uses the command line. The physical UID is never stored in Supabase. The staff server stores a keyed digest and links it to an employee.

## Enroll a card or keyfob

Connect the reader to the Mac. In this repository, with Python dependencies installed, run:

```sh
python3 scripts/staff_nfc_technician.py enroll TB-0001 card
python3 scripts/staff_nfc_technician.py enroll TB-0001 keyfob
```

Use the employee ID shown in the Owner Console. Enter the owner authorization PIN privately when prompted, then hold the badge on the reader. Re-enrolling a new badge of the same type disables the old one and ends sessions started with it. A retired badge cannot be assigned to someone else. To disable a lost badge:

```sh
python3 scripts/staff_nfc_technician.py disable TB-0001 card
```

The employee's PIN remains usable if the reader or badge is unavailable.

## Run the reader at the Team Clock Mac

The reader bridge runs only on that Mac, bound to `127.0.0.1`. Keep it running while employees use NFC:

```sh
python3 nfc_bridge.py --origin https://trunks-staff-pilot.onrender.com
```

Open [Team Clock](https://trunks-staff-pilot.onrender.com/api/staff/team/clock) in a browser on the **same Mac**. Choose **Start NFC scan**, hold the card or keyfob on the reader, and the employee's name and available clock action will appear. The bridge accepts requests only from that exact website origin. If the page says the reader is unavailable, check the USB connection and bridge process. Use the personal PIN while the reader is down.

For the workplace iMac, install the same code and Python dependencies, connect the ACR122U, start the bridge with the same origin, and test an enrolled badge on that iMac. The bridge is local to each kiosk; the Supabase records and staff website remain hosted.

This is a synthetic owner trial. Before real payroll use, complete the workplace hardware test and owner acceptance test. NFC card UIDs can be copied, so review timecards and correct exceptions through the Owner Console.

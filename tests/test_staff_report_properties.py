"""Seeded report checks with independent date, money and duration expectations."""

import csv
import io
import random
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from staff_reports import timecards_csv


class GeneratedReportTests(unittest.TestCase):
    def test_1200_generated_timecards_preserve_dates_money_and_literal_text(self):
        rng = random.Random(20261209)
        pacific = ZoneInfo("America/Los_Angeles")
        anchors = [
            datetime(2026, 3, 8, 9, 59, tzinfo=timezone.utc),
            datetime(2026, 11, 1, 8, 59, tzinfo=timezone.utc),
            datetime(2028, 2, 29, 7, 59, tzinfo=timezone.utc),
            datetime(2027, 1, 1, 7, 59, tzinfo=timezone.utc),
        ]
        names = ['Zoë, "Demo"', "Two\nLines", "=1+1", "  +literal", "\ttext", "Worker O'Neil"]
        rows = []
        for index in range(1200):
            role = ("Bartender", "Barback", "Security")[index % 3]
            start = rng.choice(anchors) + timedelta(minutes=rng.randint(-1440, 1440))
            seconds = rng.randint(0, 16 * 3600)
            end = None if index % 11 == 0 else start + timedelta(seconds=seconds)
            reported = end is not None and index % 7 != 0 and role != "Security"
            amount = Decimal(0) if index % 5 == 0 else Decimal(rng.randrange(100000)) / 100
            pos = amount if reported and role == "Bartender" else None
            cash = amount / 2 // Decimal("0.01") * Decimal("0.01") if pos is not None else None
            barback = amount if reported and role == "Barback" else None
            total = pos + cash if pos is not None else barback
            rows.append({
                "full_name": names[index % len(names)], "employee_code": f"TB-{index:04}",
                "shift_role": role, "clock_in_at": start, "clock_out_at": end,
                "elapsed_seconds": seconds if end else None, "pos_tips": pos,
                "cash_tips": cash, "barback_earnings": barback, "total_reported": total,
                "corrected": end is not None and index % 13 == 0,
                "private_marker": "NEVER_EXPORT_THIS_TEST_VALUE",
            })
        output = timecards_csv(rows)
        self.assertNotIn("NEVER_EXPORT_THIS_TEST_VALUE", output)
        reader = csv.DictReader(io.StringIO(output.removeprefix("\ufeff")))
        self.assertEqual(tuple(reader.fieldnames), (
            "Employee", "Employee ID", "Role", "Clock in (Pacific)", "Clock out (Pacific)",
            "Duration", "Duration hours", "Duration minutes", "POS tips",
            "Total reported", "Tip entry type", "Record status", "Corrected", "Elapsed seconds",
            "Break start (Pacific)", "Break end (Pacific)", "Break seconds",
        ))
        exported = list(reader)
        self.assertEqual(len(exported), len(rows))
        self.assertEqual(len({row["Employee ID"] for row in exported}), len(rows))
        for source, actual in zip(rows, exported):
            with self.subTest(employee=source["employee_code"]):
                self.assertNotIn(None, actual, "Malformed row or unescaped newline")
                name = source["full_name"]
                expected_name = "'" + name if name in ("=1+1", "  +literal", "\ttext") else name
                self.assertEqual(actual["Employee"], expected_name)
                self.assertEqual(actual["Role"], source["shift_role"])
                for key, column in (("clock_in_at", "Clock in (Pacific)"), ("clock_out_at", "Clock out (Pacific)")):
                    stamp = source[key]
                    if stamp is None:
                        self.assertEqual(actual[column], "")
                        continue
                    local = stamp.astimezone(pacific)
                    expected = f"{local:%b} {local.day}, {local.year}, {local.hour % 12 or 12}:{local.minute:02} {local:%p %Z}"
                    self.assertEqual(actual[column], expected)
                if source["clock_out_at"] is None:
                    self.assertEqual(actual["Duration"], "")
                    self.assertEqual(actual["Elapsed seconds"], "")
                else:
                    minutes = int((source["clock_out_at"] - source["clock_in_at"]).total_seconds()) // 60
                    self.assertEqual(int(actual["Duration hours"]) * 60 + int(actual["Duration minutes"]), minutes)
                    exact_seconds = int((source["clock_out_at"] - source["clock_in_at"]).total_seconds())
                    self.assertEqual(int(actual["Elapsed seconds"]), exact_seconds)
                    readable = f'{minutes // 60}h {minutes % 60:02d}m'
                    if exact_seconds % 60:
                        readable += f' {exact_seconds % 60:02d}s'
                    self.assertEqual(actual['Duration'], readable)
                tip_key = "barback_earnings" if source["shift_role"] == "Barback" else "pos_tips"
                for key, column in ((tip_key, "POS tips"), ("total_reported", "Total reported")):
                    self.assertEqual(actual[column], "" if source[key] is None else f"{source[key]:.2f}")
                self.assertEqual(actual["Corrected"], "Yes" if source["corrected"] else "No")
                self.assertEqual(actual["Record status"], "Corrected" if source["corrected"] else
                                 "Complete" if source["clock_out_at"] else "Open")


if __name__ == "__main__":
    unittest.main()

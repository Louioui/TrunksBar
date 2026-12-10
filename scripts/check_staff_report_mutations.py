"""Prove report regressions are detected using temporary copies of the serializer.

No application module in the worktree is changed. Each mutant runs in its own
temporary interpreter directory. A mutant is killed only by an assertion failure;
syntax errors, import errors and timeouts do not count as successful detection.
"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MUTATIONS = {
    "Pacific changed to UTC": ('ZoneInfo("America/Los_Angeles")', 'ZoneInfo("UTC")'),
    "blank tips changed to zero": ('return "" if value is None else f"{Decimal(value):.2f}"',
                                    'return "0.00" if value is None else f"{Decimal(value):.2f}"'),
    "duration rounded up": ('divmod(seconds // 60, 60)', 'divmod((seconds + 59) // 60, 60)'),
    "correction flag lost": ('corrected = row["corrected"]', 'corrected = False'),
    "total omitted": ('"barback_earnings", "total_reported")]', '"barback_earnings", "barback_earnings")]'),
    "spreadsheet literal protection removed": ('return "\'" + value', 'return value'),
    "CSV column renamed": ('"Employee", "Employee ID", "Role",', '"Name", "Employee ID", "Role",'),
}


def main():
    original = (ROOT / "staff_reports.py").read_text()
    command = [sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"),
               "-p", "test_staff_report_properties.py"]
    failures = []
    for label, replacement in [("baseline", None), *MUTATIONS.items()]:
        source = original
        if replacement is not None:
            before, after = replacement
            if source.count(before) != 1:
                raise RuntimeError(f"Mutation anchor must occur once: {label}")
            source = source.replace(before, after, 1)
        compile(source, "staff_reports.py", "exec")
        with tempfile.TemporaryDirectory(prefix="trunks-report-mutation-") as directory:
            (Path(directory) / "staff_reports.py").write_text(source)
            env = dict(os.environ, PYTHONPATH=directory, PYTHONDONTWRITEBYTECODE="1")
            result = subprocess.run(command, cwd=directory, env=env, capture_output=True, text=True, timeout=30)
        if replacement is None:
            passed = result.returncode == 0 and "Ran 1 test" in result.stderr
        else:
            passed = result.returncode != 0 and "AssertionError" in result.stderr and "errors=" not in result.stderr
        print(f"{label}: {'PASS' if passed else 'FAIL'}", flush=True)
        if not passed:
            failures.append(label)
            print(result.stderr[-2000:], file=sys.stderr)
    if failures:
        raise SystemExit(f"Undetected or invalid mutations: {', '.join(failures)}")
    print(f"Baseline passed and all {len(MUTATIONS)} report mutations were detected.")


if __name__ == "__main__":
    main()

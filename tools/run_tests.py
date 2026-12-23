#!/usr/bin/env python3
"""Run each repository test file in its own process, several at a time.

Uses the kit's release runner, so every file leaves its output and one receipt
in a new directory. Any failed, timed-out or empty test file fails the run.
"""
import argparse
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Blitz/evals"))
from run_all import run_checks


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for the results")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--timeout", type=float, default=600, help="seconds allowed for each file")
    parser.add_argument("names", nargs="*", help="test modules, for example test_release; default all")
    args = parser.parse_args(argv)
    if args.timeout <= 0 or args.jobs < 1:
        parser.error("--timeout and --jobs must be positive")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    known = sorted(path.stem for path in (ROOT / "tests").glob("test_*.py"))
    unknown = sorted(set(args.names) - set(known))
    if unknown:
        parser.error("unknown test module: " + ", ".join(unknown))
    checks = [(name, ["-m", "unittest", name]) for name in known if not args.names or name in args.names]
    try:
        return run_checks(checks, ROOT / "tests", args.out, args.timeout, args.jobs)
    except (OSError, ValueError) as exc:
        print("repository tests failed: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

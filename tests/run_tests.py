#!/usr/bin/env python3
"""Test driver for DB SVG2Roto.

Runs every fixture in a separate Nuke process, so a hanging parser is caught by
a timeout instead of blocking the whole run.

    python3 tests/run_tests.py
    python3 tests/run_tests.py --case=hole_evenodd
    python3 tests/run_tests.py --case=hole_evenodd --dump
    python3 tests/run_tests.py --nuke=/path/to/Nuke17.0 --timeout=60

Nuke is located in this order: --nuke, the NUKE_BIN environment variable, `nuke`
on PATH, then the highest installed macOS Nuke application bundle.
"""

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys


TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(TESTS_DIR)
SVG_DIR = os.path.join(TESTS_DIR, "svg")
CHECKS_SCRIPT = os.path.join(TESTS_DIR, "nuke_checks.py")

DEFAULT_TIMEOUT = 120


def find_nuke(explicit=None):
    if explicit:
        return explicit

    from_env = os.environ.get("NUKE_BIN")
    if from_env:
        return from_env

    on_path = shutil.which("nuke")
    if on_path:
        return on_path

    skipped = ("Non-Commercial", "Indie", "Assist", "Studio")
    candidates = []
    for path in glob.glob("/Applications/Nuke*/Nuke*.app/Contents/MacOS/Nuke*"):
        if any(word in path for word in skipped):
            continue
        name = os.path.basename(path)
        match = re.match(r"^Nuke(\d+)\.(\d+)(?:v(\d+))?$", name)
        if not match or not os.path.isfile(path):
            continue
        version = tuple(int(part or 0) for part in match.groups())
        candidates.append((version, path))

    if candidates:
        candidates.sort()
        return candidates[-1][1]

    return None


def fixture_names():
    names = []
    for path in sorted(glob.glob(os.path.join(SVG_DIR, "*.svg"))):
        names.append(os.path.splitext(os.path.basename(path))[0])
    return names


def run_case(nuke_bin, name, timeout, dump):
    command = [nuke_bin, "-t", "-q", CHECKS_SCRIPT, "--case=%s" % name]
    if dump:
        command.append("--dump")

    try:
        result = subprocess.run(
            command, cwd=ROOT_DIR, timeout=timeout,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired as expired:
        output = expired.output or b""
        return "HANG", output.decode("utf-8", "replace"), timeout

    output = result.stdout.decode("utf-8", "replace")
    if result.returncode == 0:
        return "PASS", output, 0
    if result.returncode == 1:
        return "FAIL", output, 0
    return "ERROR", output, 0


def indent(text, prefix="       "):
    lines = [line.rstrip() for line in text.strip().splitlines()]
    return "\n".join(prefix + line for line in lines if line)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", action="append", default=None,
                        help="run only the given fixture (repeatable)")
    parser.add_argument("--nuke", default=None, help="path to the Nuke executable")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help="per-fixture timeout in seconds (default: %(default)s)")
    parser.add_argument("--dump", action="store_true",
                        help="print the converted curve tree for each fixture")
    parser.add_argument("--verbose", action="store_true",
                        help="always print the Nuke output, not only on failure")
    args = parser.parse_args()

    nuke_bin = find_nuke(args.nuke)
    if not nuke_bin:
        print("Could not find Nuke. Pass --nuke=/path/to/Nuke or set NUKE_BIN.")
        return 2

    names = args.case or fixture_names()
    if not names:
        print("No fixtures found in %s" % SVG_DIR)
        return 2

    print("Nuke:    %s" % nuke_bin)
    print("Fixtures: %d" % len(names))
    print("")

    counts = {"PASS": 0, "FAIL": 0, "HANG": 0, "ERROR": 0}
    failures = []

    for name in names:
        state, output, elapsed = run_case(nuke_bin, name, args.timeout, args.dump)
        counts[state] += 1
        print("[%s] %s" % (state, name))
        if state != "PASS" or args.verbose or args.dump:
            if output.strip():
                print(indent(output))
        if state != "PASS":
            failures.append(name)

    total = sum(counts.values())
    print("")
    print("%d fixtures: %d passed, %d failed, %d timed out, %d setup errors"
          % (total, counts["PASS"], counts["FAIL"], counts["HANG"], counts["ERROR"]))

    if failures:
        print("Failing: %s" % ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

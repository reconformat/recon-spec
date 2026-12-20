# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Run a reader against every conformance fixture.

    python tools/check.py COMMAND...

COMMAND is run once per fixture with the fixture's path appended, and must
print the file's canonical JSON (fixtures/README.md) on stdout. For example:

    python tools/check.py recon dump                          # pyrecon
    python tools/check.py python tools/reference_reader.py    # the reference reader

For error fixtures the command must exit non-zero; for corrupt fixtures it may
either exit non-zero or match the expected output. Exit status is the number of
failing fixtures (0 when all pass).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from compare import compare, compare_checks  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "fixtures")


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    with open(os.path.join(FIXTURES, "index.json"), encoding="utf-8") as fp:
        index = json.load(fp)["fixtures"]
    failed = 0
    for f in index:
        path = os.path.normpath(os.path.join(FIXTURES, f["file"]))
        proc = subprocess.run(argv + [path], capture_output=True)
        if f.get("error"):
            ok = proc.returncode != 0
            problems = [] if ok else ["expected the reader to fail, but it exited 0"]
        elif proc.returncode != 0 and f.get("corrupt"):
            problems = []                # 9.2: reporting the file as corrupt is allowed
        elif proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
            problems = ["reader exited %d: %s" % (proc.returncode, err[-1] if err else "")]
        else:
            try:
                actual = json.loads(proc.stdout.decode("utf-8"))
            except ValueError as e:
                problems = ["output is not JSON: %s" % e]
            else:
                if "expected" in f:
                    with open(os.path.join(FIXTURES, f["expected"]), encoding="utf-8") as fp:
                        problems = compare(json.load(fp), actual)
                else:
                    with open(os.path.join(FIXTURES, f["checks"]), encoding="utf-8") as fp:
                        problems = compare_checks(json.load(fp), actual)
        if problems:
            failed += 1
            print("FAIL %s" % f["name"])
            for p in problems[:10]:
                print("     " + p)
        else:
            print("ok   %s" % f["name"])
    print("%d of %d fixtures passed" % (len(index) - failed, len(index)))
    return failed


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

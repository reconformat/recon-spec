# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Cross-implementation read/write matrix (matrix/README.md).

    python tools/matrix.py --writer NAME=COMMAND ... --reader NAME=COMMAND ... [--out DIR]

Every writer writes every scenario in matrix/scenarios/ as a wall and as a meld:
COMMAND SCENARIO.msgpack OUT.wll|OUT.mld (exit 0 written, exit 3 not supported, anything
else a failure). Every reader then dumps every file written (COMMAND FILE, printing the
canonical JSON of fixtures/README.md) and the dump is compared with what the scenario says
the file holds. COMMAND is split like a shell command line.

Prints a summary table (also to $GITHUB_STEP_SUMMARY when set) and the details of every
failure. Exit status is the number of failures; unsupported scenarios are not failures.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import struct
import subprocess
import sys
import tempfile
from typing import Any

import msgpack

sys.path.insert(0, os.path.dirname(__file__))
from compare import compare  # noqa: E402
from reference_reader import parse_transform  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir)
SCENARIOS = os.path.join(ROOT, "matrix", "scenarios")
UNSUPPORTED = 3
TYPES = ("float64", "float32", "int", "bool", "string")


def load_scenario(path: str) -> dict:
    with open(path, encoding="utf-8") as fp:
        s = json.load(fp)
    s.setdefault("metadata", {})
    s.setdefault("tables", [])
    s.setdefault("objects", [])
    for t in s["tables"]:
        t.setdefault("metadata", {})
        t.setdefault("aliases", [])
        t.setdefault("rows", [])
        for v in t["signals"] + t["aliases"]:
            v.setdefault("metadata", {})
        for v in t["signals"]:
            if v["type"] not in TYPES:
                raise ValueError("%s: unknown type %r" % (path, v["type"]))
        for a in t["aliases"]:
            a.setdefault("transform", None)
        n = len(t["signals"])
        for row in t["rows"]:
            if len(row) != n:
                raise ValueError("%s: a row of %s has %d values for %d signals"
                                 % (path, t["name"], len(row), n))
            for k, sig in enumerate(t["signals"]):
                row[k] = _typed(row[k], sig["type"])
    for o in s["objects"]:
        o.setdefault("metadata", {})
    return s


def _typed(value: Any, vtype: str) -> Any:
    if vtype in ("float64", "float32"):
        return float(value)
    if vtype == "int":
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError("not an integer: %r" % (value,))
        return value
    if vtype == "bool":
        return bool(value)
    return str(value)


def to_msgpack(s: dict) -> bytes:
    """The scenario as writers read it: the JSON structure, floats always float 64."""
    out = {k: v for k, v in s.items() if k != "description"}
    return msgpack.packb(out, use_bin_type=True, use_single_float=False)


def _f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def expected(s: dict, fmt: str) -> dict:
    """The canonical JSON (fixtures/README.md) of a file holding the scenario."""
    tables = {}
    for t in s["tables"]:
        columns = {}
        variables = {}
        for k, sig in enumerate(t["signals"]):
            col = [row[k] for row in t["rows"]]
            if sig["type"] == "float32":
                col = [_f32(x) for x in col]
            columns[sig["name"]] = col
            variables[sig["name"]] = {"metadata": sig["metadata"], "values": col}
        for a in t["aliases"]:
            f = parse_transform(a["transform"])
            col = columns[a["of"]]
            variables[a["name"]] = {"metadata": a["metadata"],
                                    "values": col if f is None else [f(x) for x in col]}
        tables[t["name"]] = {"metadata": t["metadata"], "variables": variables}
    objects = {}
    for o in s["objects"]:
        fields: dict = {}
        for entry in o["fields"]:
            fields.update(entry)        # 5.1.5: later entries replace earlier keys
        objects[o["name"]] = {"metadata": o["metadata"], "fields": fields}
    return {"format": fmt, "metadata": s["metadata"], "tables": tables, "objects": objects}


def _named(specs: list[str], what: str) -> list[tuple[str, list[str]]]:
    out = []
    for spec in specs:
        name, sep, command = spec.partition("=")
        if not sep or not name or not command:
            raise SystemExit("%s must be NAME=COMMAND, not %r" % (what, spec))
        out.append((name, shlex.split(command, posix=os.name != "nt")))
    return out


def _last_line(data: bytes) -> str:
    lines = data.decode("utf-8", "replace").strip().splitlines()
    return lines[-1] if lines else ""


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[1],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--writer", action="append", default=[], metavar="NAME=COMMAND")
    p.add_argument("--reader", action="append", default=[], metavar="NAME=COMMAND")
    p.add_argument("--scenario", action="append", default=[],
                   help="only these scenarios (by name)")
    p.add_argument("--out", help="keep the files written here (default: a temporary directory)")
    p.add_argument("--timeout", type=float, default=300)
    args = p.parse_args(argv)
    writers = _named(args.writer, "--writer")
    readers = _named(args.reader, "--reader")
    if not writers or not readers:
        p.error("give at least one --writer and one --reader")

    names = sorted(f[:-5] for f in os.listdir(SCENARIOS) if f.endswith(".json"))
    if args.scenario:
        names = [n for n in names if n in args.scenario]
    work = args.out or tempfile.mkdtemp(prefix="recon-matrix-")
    os.makedirs(work, exist_ok=True)

    failures: list[str] = []
    # results[(writer, reader)] = [passed, failed]; written[writer] = [written, unsupported]
    results = {(w, r): [0, 0] for w, _ in writers for r, _ in readers}
    unsupported: dict[str, list[str]] = {w: [] for w, _ in writers}
    for name in names:
        scenario = load_scenario(os.path.join(SCENARIOS, name + ".json"))
        spath = os.path.join(work, name + ".msgpack")
        with open(spath, "wb") as fp:
            fp.write(to_msgpack(scenario))
        for fmt, ext in (("wall", ".wll"), ("meld", ".mld")):
            want = expected(scenario, fmt)
            for wname, wcmd in writers:
                out = os.path.join(work, "%s-%s%s" % (name, wname, ext))
                if os.path.exists(out):
                    os.remove(out)
                case = "%s %s by %s" % (name, fmt, wname)
                try:
                    proc = subprocess.run(wcmd + [spath, out], capture_output=True,
                                          timeout=args.timeout)
                except (subprocess.TimeoutExpired, OSError) as e:
                    failures.append("%s: the writer did not run: %s" % (case, e))
                    for rname, _ in readers:
                        results[(wname, rname)][1] += 1
                    continue
                if proc.returncode == UNSUPPORTED:
                    unsupported[wname].append("%s %s (%s)" % (name, fmt, _last_line(proc.stderr)
                                                              or _last_line(proc.stdout)))
                    continue
                if proc.returncode != 0 or not os.path.exists(out):
                    failures.append("%s: the writer exited %d: %s" % (
                        case, proc.returncode, _last_line(proc.stderr) or _last_line(proc.stdout)))
                    for rname, _ in readers:
                        results[(wname, rname)][1] += 1
                    continue
                for rname, rcmd in readers:
                    rcase = "%s, read by %s" % (case, rname)
                    try:
                        rp = subprocess.run(rcmd + [out], capture_output=True,
                                            timeout=args.timeout)
                    except (subprocess.TimeoutExpired, OSError) as e:
                        problems = ["the reader did not run: %s" % e]
                    else:
                        if rp.returncode != 0:
                            problems = ["the reader exited %d: %s"
                                        % (rp.returncode, _last_line(rp.stderr))]
                        else:
                            try:
                                problems = compare(want, json.loads(rp.stdout.decode("utf-8")))
                            except ValueError as e:
                                problems = ["output is not JSON: %s" % e]
                    if problems:
                        results[(wname, rname)][1] += 1
                        failures.append("%s:\n    %s" % (rcase, "\n    ".join(problems[:10])))
                    else:
                        results[(wname, rname)][0] += 1

    lines = ["## recon read/write matrix", "",
             "Rows write, columns read: files read correctly of those written "
             "(%d scenarios, as wall and meld)." % len(names), "",
             "| writer \\ reader | " + " | ".join(r for r, _ in readers) + " | not supported |",
             "|---|" + "---|" * (len(readers) + 1)]
    for wname, _ in writers:
        cells = []
        for rname, _ in readers:
            ok, bad = results[(wname, rname)]
            cells.append("%d/%d%s" % (ok, ok + bad, "" if bad == 0 else " ❌"))
        lines.append("| %s | %s | %d |" % (wname, " | ".join(cells), len(unsupported[wname])))
    summary = "\n".join(lines) + "\n"
    if any(unsupported.values()):
        summary += "\nNot supported by the writer:\n\n"
        for wname, items in unsupported.items():
            for item in items:
                summary += "- %s: %s\n" % (wname, item)
    if failures:
        summary += "\nFailures:\n\n```\n" + "\n".join(failures) + "\n```\n"
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(summary)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a", encoding="utf-8") as fp:
            fp.write(summary)
    return len(failures)


if __name__ == "__main__":
    sys.exit(min(main(sys.argv[1:]), 125))

# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Compare a reader's canonical JSON with an expected one (fixtures/README.md).

Numbers compare by value, so 1 and 1.0 are equal (JSON readers in some
languages cannot tell them apart), but booleans are never numbers. Integers
compare exactly, so JSON parsers must keep 64-bit integers exact.
"""
from __future__ import annotations

from typing import Any


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def compare(expected: Any, actual: Any, path: str = "$") -> list[str]:
    """Return a list of differences (empty when the two match)."""
    if _is_number(expected) and _is_number(actual):
        return [] if expected == actual else ["%s: expected %r, got %r" % (path, expected, actual)]
    if type(expected) is not type(actual):
        return ["%s: expected %s %r, got %s %r" % (path, type(expected).__name__, expected,
                                                   type(actual).__name__, actual)]
    if isinstance(expected, dict):
        out = []
        for k in expected.keys() - actual.keys():
            out.append("%s: missing key %r" % (path, k))
        for k in actual.keys() - expected.keys():
            out.append("%s: unexpected key %r" % (path, k))
        for k in sorted(expected.keys() & actual.keys()):
            out += compare(expected[k], actual[k], "%s.%s" % (path, k))
        return out
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return ["%s: expected %d items, got %d" % (path, len(expected), len(actual))]
        out = []
        for i, (e, a) in enumerate(zip(expected, actual)):
            out += compare(e, a, "%s[%d]" % (path, i))
            if len(out) > 20:
                return out + ["%s: ..." % path]
        return out
    return [] if expected == actual else ["%s: expected %r, got %r" % (path, expected, actual)]


def compare_checks(checks: dict, actual: dict) -> list[str]:
    """Compare a full canonical dump with a sampled checks.json."""
    out = compare(checks["format"], actual.get("format"), "$.format")
    out += compare(checks["metadata"], actual.get("metadata"), "$.metadata")
    out += compare(checks["objects"], actual.get("objects"), "$.objects")
    tables = actual.get("tables", {})
    out += compare(sorted(checks["tables"]), sorted(tables), "$.tables")
    for name, tc in checks["tables"].items():
        variables = tables.get(name, {}).get("variables", {})
        p = "$.tables.%s" % name
        out += compare(tc["variable_count"], len(variables), p + ".variable_count")
        for v, s in tc["samples"].items():
            got = variables.get(v)
            if got is None:
                out.append("%s: missing variable %r" % (p, v))
                continue
            vals = got["values"]
            if tc["row_count"] is not None:
                out += compare(tc["row_count"], len(vals), "%s.%s.row_count" % (p, v))
            out += compare(s["metadata"], got["metadata"], "%s.%s.metadata" % (p, v))
            out += compare(s["first"], vals[:3], "%s.%s.first" % (p, v))
            out += compare(s["last"], vals[-3:], "%s.%s.last" % (p, v))
    return out

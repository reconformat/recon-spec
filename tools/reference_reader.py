# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Reference reader for recon v01, written from CLARIFICATIONS.md alone.

It reads a wall or meld file into the canonical structure described in
fixtures/README.md. It is deliberately small and slow: its job is to check
the conformance fixtures, not to be used.

    python tools/reference_reader.py FILE     # prints canonical JSON

Needs msgpack (pip install msgpack).
"""
from __future__ import annotations

import bz2
import gzip
import json
import re
import struct
import sys
from typing import Any

import msgpack

WALL_ID = b"recon:wall:v01"
MELD_ID = b"recon:meld:v01"


class ReconError(Exception):
    pass


def _unpack(data: bytes) -> Any:
    # 2.1: str in every format, legacy raw decodes the same; invalid UTF-8 must
    # not stop the file opening. 2.2: all widths. strict_map_key=False because
    # metadata values may be maps with any keys.
    return msgpack.unpackb(data, raw=False, strict_map_key=False,
                           unicode_errors="replace")


def _map(value: Any) -> dict:
    """3.3: absent, nil and {} are the same."""
    return {} if value is None else value


# 8.1 grammar, after removing spaces (8.1.1)
_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_AFF = re.compile(r"aff\((" + _NUMBER + r"),(" + _NUMBER + r")\)")


def parse_transform(t: Any):
    """Return a function applying the transform, or None for no transform."""
    if t is None:
        return None
    if not isinstance(t, str):
        raise ReconError("transform is not a string: %r" % (t,))
    t = t.replace(" ", "")
    if t == "":
        return None
    if t == "inv":
        return _inv
    m = _AFF.fullmatch(t)
    if m:
        s, o = float(m.group(1)), float(m.group(2))
        return lambda x: _aff(x, s, o)
    raise ReconError("invalid transform %r" % (t,))


def _inv(x):
    # 8.2: booleans are not numbers
    if isinstance(x, bool):
        return not x
    if isinstance(x, (int, float)):
        return -x
    return x


def _aff(x, s, o):
    if isinstance(x, bool):
        return x
    if isinstance(x, (int, float)):
        return float(x) * s + o  # 8.2.1, 8.2.2
    return x


def _apply(f, values):
    return values if f is None else [f(v) for v in values]


def _header(data: bytes, ident: bytes):
    if data[:14] != ident:
        raise ReconError("bad identifier %r" % (data[:14],))
    if len(data) < 18:
        raise ReconError("file too short")
    (hlen,) = struct.unpack(">I", data[14:18])
    if 18 + hlen > len(data):
        raise ReconError("header runs past the end of the file")
    return hlen, _unpack(data[18:18 + hlen])


def read_wall(data: bytes) -> tuple[dict, bool]:
    """Return (canonical, truncated)."""
    hlen, header = _header(data, WALL_ID)
    tabs = _map(header.get("tabs"))
    objs = _map(header.get("objs"))

    rows = {name: [] for name in tabs}
    fields = {name: {} for name in objs}
    pos = 18 + hlen
    truncated = False
    while pos < len(data):
        if len(data) - pos < 4:          # 9.1
            truncated = True
            break
        (elen,) = struct.unpack(">I", data[pos:pos + 4])
        if elen > len(data) - pos - 4:   # 9.1
            truncated = True
            break
        try:
            entry = _unpack(data[pos + 4:pos + 4 + elen])
        except ValueError:               # 9.2: this reader chooses to stop
            truncated = True
            break
        pos += 4 + elen
        if not isinstance(entry, dict) or len(entry) != 1:
            raise ReconError("wall entry is not a one-key map")
        (name, value), = entry.items()
        if name in tabs:                 # 5.1.2
            sigs = tabs[name]["sigs"]
            if not isinstance(value, list) or len(value) != len(sigs):
                raise ReconError("row for %r has the wrong length" % (name,))
            rows[name].append(value)
        elif name in objs:               # 5.1.3, 5.1.5
            fields[name].update(value)
        # 5.1.4: anything else is ignored

    tables = {}
    for name, tab in tabs.items():
        sigs = tab["sigs"]
        als = _map(tab.get("als"))
        vmeta = _map(tab.get("vmeta"))
        columns = {s: [r[i] for r in rows[name]] for i, s in enumerate(sigs)}
        variables = {s: {"metadata": _map(vmeta.get(s)), "values": columns[s]} for s in sigs}
        for a, spec in als.items():
            base = spec["s"]
            if base not in columns:       # 5.2.1
                raise ReconError("alias %r of unknown signal %r" % (a, base))
            f = parse_transform(spec.get("t"))
            variables[a] = {"metadata": _map(vmeta.get(a)), "values": _apply(f, columns[base])}
        tables[name] = {"metadata": _map(tab.get("tmeta")), "variables": variables}
    objects = {name: {"metadata": _map(meta), "fields": fields[name]}
               for name, meta in objs.items()}
    return ({"format": "wall", "metadata": _map(header.get("fmeta")),
             "tables": tables, "objects": objects}, truncated)


def _unshuffle(raw: bytes) -> bytes:
    """7.7: an array header, then the byte planes of n records of one float width."""
    first = raw[0]
    if 0x90 <= first <= 0x9F:
        n, head = first & 0x0F, 1
    elif first == 0xDC:
        n, head = struct.unpack(">H", raw[1:3])[0], 3
    elif first == 0xDD:
        n, head = struct.unpack(">I", raw[1:5])[0], 5
    else:
        raise ReconError("a shuffled block is not an array (7.7)")
    if n == 0:
        return raw[:head]
    size = (len(raw) - head) // n
    planes = raw[head:]
    if size not in (5, 9) or len(planes) != size * n or planes[:n] != bytes([0xCA if size == 5 else 0xCB]) * n:
        raise ReconError("a shuffled block is not a column of floats of one width (7.7)")
    out = bytearray(raw[:head])
    for k in range(n):
        out += bytes(planes[p * n + k] for p in range(size))
    return bytes(out)


def read_meld(data: bytes) -> dict:
    hlen, header = _header(data, MELD_ID)
    comp = header.get("comp")    # 3, 7.1

    def decompress(raw: bytes) -> bytes:
        if comp is None or comp is False:
            return raw
        if comp is True:
            return bz2.decompress(raw)
        if comp == "gzip":
            return gzip.decompress(raw)
        raise ReconError("unknown codec %r (7.5)" % (comp,))

    def block(i, l, f=None):
        if not isinstance(i, int) or not isinstance(l, int) or isinstance(i, bool):
            raise ReconError("offset is not an integer (6.4)")
        if i < 18 + hlen or i + l > len(data):
            raise ReconError("block outside the file (1.3)")
        raw = decompress(data[i:i + l])
        if f is not None:
            if f != "shuffle" or not isinstance(comp, str):
                raise ReconError("unknown filter %r (7.7)" % (f,))
            raw = _unshuffle(raw)
        return _unpack(raw)

    tables = {}
    for name, tab in _map(header.get("tabs")).items():
        toff = tab["toff"]
        vmeta = _map(tab.get("vmeta"))
        variables = {}
        for v in tab["vars"]:
            off = toff[v]
            f = parse_transform(off.get("t"))
            variables[v] = {"metadata": _map(vmeta.get(v)),
                            "values": _apply(f, block(off["i"], off["l"], off.get("f")))}
        lengths = {len(x["values"]) for x in variables.values()}
        if len(lengths) > 1:
            raise ReconError("columns of %r differ in length (5.3.4)" % (name,))
        tables[name] = {"metadata": _map(tab.get("tmeta")), "variables": variables}
    objects = {}
    for name, obj in _map(header.get("objs")).items():
        objects[name] = {"metadata": _map(obj.get("ometa")),
                         "fields": block(obj["i"], obj["l"])}
    return {"format": "meld", "metadata": _map(header.get("fmeta")),
            "tables": tables, "objects": objects}


def read(data: bytes) -> tuple[dict, bool]:
    """Read either format. Returns (canonical, truncated)."""
    if data[:14] == WALL_ID:
        return read_wall(data)
    if data[:14] == MELD_ID:
        return read_meld(data), False
    raise ReconError("not a recon file")


def dumps(canonical: dict) -> str:
    return json.dumps(canonical, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    with open(sys.argv[1], "rb") as fp:
        result, truncated = read(fp.read())
    if truncated:
        print("warning: file is truncated after its last complete entry", file=sys.stderr)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(dumps(result))

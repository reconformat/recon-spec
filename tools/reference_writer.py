# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
A reference writer for the read/write matrix (matrix/README.md), written from
CLARIFICATIONS.md with the fixture generator's encoders.

    python tools/reference_writer.py SCENARIO.msgpack OUT.wll|OUT.mld
"""
from __future__ import annotations

import os
import struct
import sys

import msgpack

sys.path.insert(0, os.path.dirname(__file__))
from make_fixtures import F32, WALL_ID, Block, meld_bytes, pack, pack_column  # noqa: E402


def _column(values: list, vtype: str) -> list:
    return [F32(v) for v in values] if vtype == "float32" else values


def _vmeta(t: dict) -> dict:
    return {v["name"]: v["metadata"] for v in t["signals"] + t["aliases"] if v["metadata"]}


def _alias(a: dict) -> dict:
    return {"s": a["of"]} if not a.get("transform") else {"s": a["of"], "t": a["transform"]}


def write_wall(s: dict) -> bytes:
    header = {"fmeta": s["metadata"], "tabs": {}, "objs": {}}
    for t in s["tables"]:
        header["tabs"][t["name"]] = {"tmeta": t["metadata"],
                                     "sigs": [v["name"] for v in t["signals"]],
                                     "als": {a["name"]: _alias(a) for a in t["aliases"]},
                                     "vmeta": _vmeta(t)}
    for o in s["objects"]:
        header["objs"][o["name"]] = o["metadata"]
    entries = []
    for t in s["tables"]:
        types = [v["type"] for v in t["signals"]]
        for row in t["rows"]:
            entries.append({t["name"]: [F32(x) if ty == "float32" else x
                                        for x, ty in zip(row, types)]})
    for o in s["objects"]:
        for f in o["fields"]:
            entries.append({o["name"]: f})
    # rows are packed element by element, so float 32 values stay float 32
    h = pack(header)
    out = [WALL_ID, struct.pack(">I", len(h)), h]
    for e in entries:
        (name, value), = e.items()
        b = b"\x81" + pack(name) + (pack_column(value) if isinstance(value, list) else pack(value))
        out += [struct.pack(">I", len(b)), b]
    return b"".join(out)


def write_meld(s: dict) -> bytes:
    header = {"fmeta": s["metadata"], "tabs": {}, "objs": {}}
    blocks = {}
    for t in s["tables"]:
        toff = {}
        for k, v in enumerate(t["signals"]):
            key = "%s\0%s" % (t["name"], v["name"])
            blocks[key] = Block(_column([row[k] for row in t["rows"]], v["type"]))
            toff[v["name"]] = {"block": key}
        for a in t["aliases"]:
            ref = {"block": "%s\0%s" % (t["name"], a["of"])}
            if a.get("transform"):
                ref["t"] = a["transform"]
            toff[a["name"]] = ref
        header["tabs"][t["name"]] = {"tmeta": t["metadata"],
                                     "vars": [v["name"] for v in t["signals"] + t["aliases"]],
                                     "toff": toff, "vmeta": _vmeta(t)}
    for o in s["objects"]:
        fields: dict = {}
        for f in o["fields"]:
            fields.update(f)
        key = "\0object\0" + o["name"]
        blocks[key] = Block(fields, column=False)
        header["objs"][o["name"]] = {"block": key, "ometa": o["metadata"]}
    return meld_bytes(header, blocks, comp=False)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[0], "rb") as fp:
        s = msgpack.unpackb(fp.read(), raw=False, strict_map_key=False)
    data = write_wall(s) if argv[1].endswith(".wll") else write_meld(s)
    with open(argv[1], "wb") as fp:
        fp.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

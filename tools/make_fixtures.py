# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Generate the conformance fixtures in fixtures/.

    python tools/make_fixtures.py [--legacy-source DIR]

Each generated fixture is written byte by byte from CLARIFICATIONS.md with
msgpack; it does not use any recon implementation. The expected canonical
JSON is built from the content the fixture is meant to hold, and then checked
against tools/reference_reader.py, so every expected.json has two independent
derivations.

The legacy fixtures are byte-exact copies, or byte-exact prefixes, of files
written by the original implementations. They are copied from
--legacy-source (the directory holding jrecon's src/test/resources/samples)
only when that option is given; otherwise the copies already in fixtures/
are kept and only checked.

Running this twice gives identical output.
"""
from __future__ import annotations

import argparse
import bz2
import gzip
import json
import os
import shutil
import struct
import sys
import zlib
from typing import Any, Callable

import msgpack

sys.path.insert(0, os.path.dirname(__file__))
import reference_reader  # noqa: E402
from compare import compare  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), os.pardir, "fixtures")

WALL_ID = b"recon:wall:v01"
MELD_ID = b"recon:meld:v01"


# ---------------------------------------------------------------- encoding

def pack(obj: Any, single: bool = False) -> bytes:
    return msgpack.packb(obj, use_bin_type=True, use_single_float=single)


class F32(float):
    """A float to be encoded as float 32 inside a column (2.2.1)."""


def f32(x: float) -> float:
    """The value a float 32 encoding of x decodes to, as a double."""
    return struct.unpack(">f", struct.pack(">f", x))[0]


def pack_column(values: list) -> bytes:
    """An array whose elements may individually be float 32 (F32) or not."""
    n = len(values)
    if n < 16:
        head = bytes([0x90 | n])
    elif n < 65536:
        head = b"\xdc" + struct.pack(">H", n)
    else:
        head = b"\xdd" + struct.pack(">I", n)
    return head + b"".join(pack(v, single=isinstance(v, F32)) for v in values)


def decoded(values: list) -> list:
    """What a reader gets back for a column written by pack_column."""
    return [f32(v) if isinstance(v, F32) else v for v in values]


def wall_bytes(header: dict, entries: list[dict], tail: bytes = b"") -> bytes:
    h = pack(header)
    out = [WALL_ID, struct.pack(">I", len(h)), h]
    for e in entries:
        b = pack(e)
        out += [struct.pack(">I", len(b)), b]
    out.append(tail)
    return b"".join(out)


class Block:
    """A meld data block, referred to by name from the header template."""

    def __init__(self, data: Any, column: bool = True, shuffle: bool = False):
        self.raw = pack_column(data) if column else pack(data)
        if shuffle:
            self.raw = shuffled(self.raw, len(data))


def shuffled(raw: bytes, n: int) -> bytes:
    """7.7: a column of n floats of one width as its array header, then its byte planes."""
    size = (len(raw) - (1 if n < 16 else 3 if n < 65536 else 5)) // n
    head, records = raw[:len(raw) - size * n], raw[len(raw) - size * n:]
    assert size in (5, 9) and all(records[k * size] == (0xCA if size == 5 else 0xCB) for k in range(n))
    return head + b"".join(records[p::size] for p in range(size))


def compress(raw: bytes, comp: Any) -> bytes:
    """A block stored as comp says (7.1); an unknown codec's blocks are left as they are."""
    if comp is True:
        return bz2.compress(raw)
    if comp == "gzip":
        return gzip_member(raw)
    return raw


def gzip_member(raw: bytes) -> bytes:
    """
    A gzip member (RFC 1952) whose deflate data (RFC 1951) is one fixed-Huffman block of
    literals. zlib's output varies between builds (zlib, zlib-ng), so the fixtures use this
    instead: valid, compressed with Huffman codes, and the same bytes everywhere.
    """
    out, acc, nbits = bytearray(), 0, 0

    def put(value: int, n: int) -> None:     # n bits, least significant first
        nonlocal acc, nbits
        acc |= value << nbits
        nbits += n
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8

    def code(value: int, n: int) -> None:    # a Huffman code, most significant bit first
        put(int(format(value, "0%db" % n)[::-1], 2), n)

    put(1, 1)                                # BFINAL
    put(1, 2)                                # BTYPE 01: fixed Huffman codes
    for b in raw:
        if b < 144:
            code(0x30 + b, 8)
        else:
            code(0x190 + b - 144, 9)
    code(0, 7)                               # end of block
    if nbits:
        out.append(acc & 0xFF)
    head = b"\x1f\x8b\x08\x00" + b"\0\0\0\0" + b"\x00\xff"   # no flags, mtime 0, OS unknown
    trailer = struct.pack("<II", zlib.crc32(raw), len(raw) & 0xFFFFFFFF)
    member = head + bytes(out) + trailer
    assert gzip.decompress(member) == raw
    return member


PLACEHOLDER = {5: "\0\0\0\0", 9: 2 ** 64 - 1}  # 6.1: 5-byte fixstr, 9-byte uint 64


def meld_bytes(header: dict, blocks: dict[str, Block], comp: Any,
               width: int = 5, stale_padding: bool = False) -> bytes:
    """
    Lay out a meld as a real writer does (6): write the header with
    placeholders for every i and l, append the blocks, then rewrite the header
    with the real offsets. header uses {"block": name} where i/l go; a dict
    with "block" and other keys (such as "t") keeps the other keys.
    """
    data = {k: compress(b.raw, comp) for k, b in blocks.items()}

    def fill(node, offsets):
        if isinstance(node, dict):
            if "block" in node:
                rest = {k: fill(v, offsets) for k, v in node.items() if k != "block"}
                i, l = offsets(node["block"])
                return {"i": i, "l": l, **rest}
            return {k: fill(v, offsets) for k, v in node.items()}
        if isinstance(node, list):
            return [fill(v, offsets) for v in node]
        return node

    if comp is not None:
        header = {**header, "comp": comp}
    first = pack(fill(header, lambda name: (PLACEHOLDER[width], PLACEHOLDER[width])))
    start = 18 + len(first)
    offsets, pos, body = {}, start, []
    for name, raw in data.items():      # blocks in insertion order (1.3.3)
        offsets[name] = (pos, len(raw))
        body.append(raw)
        pos += len(raw)
    final = pack(fill(header, lambda name: offsets[name]))
    assert len(final) <= len(first), "rewritten header grew"
    padding = len(first) - len(final)
    # 6.3: stale bytes from the first header, as existing writers leave them
    pad = first[len(final):] if stale_padding else b"\0" * padding
    return MELD_ID + struct.pack(">I", len(final)) + final + pad + b"".join(body)


# ---------------------------------------------------------------- expected

def var(values: list, metadata: dict | None = None) -> dict:
    return {"metadata": metadata or {}, "values": values}


def canonical(fmt: str, tables: dict, objects: dict | None = None,
              metadata: dict | None = None) -> dict:
    return {"format": fmt, "metadata": metadata or {}, "tables": tables,
            "objects": objects or {}}


def table(variables: dict, metadata: dict | None = None) -> dict:
    return {"metadata": metadata or {}, "variables": variables}


def obj(fields: dict, metadata: dict | None = None) -> dict:
    return {"metadata": metadata or {}, "fields": fields}


FIXTURES: list[dict] = []


def fixture(name: str, file: str, description: str, covers: list[str],
            truncated: bool = False):
    def register(fn: Callable[[], tuple[bytes, dict]]):
        FIXTURES.append({"name": name, "file": file, "description": description,
                         "covers": covers, "truncated": truncated, "make": fn})
        return fn
    return register


# ---------------------------------------------------------------- wall fixtures

@fixture("wall-basic", "basic.wll",
         "One table of float 64 signals; every optional header key omitted.",
         ["1.1", "1.2", "3"])
def wall_basic():
    time = [i * 0.25 for i in range(5)]
    x = [t * t for t in time]
    header = {"tabs": {"T": {"sigs": ["time", "x"]}}, "objs": {}}
    entries = [{"T": [t, v]} for t, v in zip(time, x)]
    return (wall_bytes(header, entries),
            canonical("wall", {"T": table({"time": var(time), "x": var(x)})}))


@fixture("wall-full", "full.wll",
         "Aliases with inv and aff on floats, ints, booleans and strings, transform strings "
         "with spaces and exponents, objects with nested values and replaced fields, and "
         "metadata at every level.",
         ["3", "5.1", "5.2", "8.1", "8.2"])
def wall_full():
    time = [0.0, 0.5, 1.0, 1.5]
    n = [0, 1, -2, 3]
    flag = [True, False, True, False]
    label = ["a", "b", "c", "d"]
    pos = [0.0, 0.125, -0.5, 2.0]
    header = {
        "fmeta": {"title": "full", "version": 1, "tags": ["a", "b"]},
        "tabs": {"run": {
            "tmeta": {"solver": "dassl", "tolerance": 1e-6},
            "sigs": ["time", "n", "flag", "label", "pos"],
            "als": {
                "neg_pos": {"s": "pos", "t": "inv"},
                "pos_mm": {"s": "pos", "t": "aff(1000,0)"},
                "neg_n": {"s": "n", "t": "inv"},
                "n_scaled": {"s": "n", "t": " aff( 2.5e0 , -1 ) "},
                "notflag": {"s": "flag", "t": "inv"},
                "flag_aff": {"s": "flag", "t": "aff(2,1)"},
                "label2": {"s": "label"},
                "label_inv": {"s": "label", "t": "inv"},
            },
            "vmeta": {"time": {"units": "s"},
                      "pos": {"units": "m", "desc": "position"},
                      "pos_mm": {"units": "mm"}},
        }},
        "objs": {"params": {"source": "model.mo"}, "result": {}},
    }
    rows = [{"run": list(r)} for r in zip(time, n, flag, label, pos)]
    entries = [rows[0],
               {"params": {"k": 1.5, "nested": {"a": 1, "b": [1, 2]}}},
               rows[1], rows[2],
               {"params": {"nested": {"c": 3}, "name": "x"}},
               {"result": {"ok": True, "err": None}},
               rows[3]]
    variables = {
        "time": var(time, {"units": "s"}),
        "n": var(n), "flag": var(flag), "label": var(label),
        "pos": var(pos, {"units": "m", "desc": "position"}),
        "neg_pos": var([-p for p in pos]),
        "pos_mm": var([p * 1000.0 + 0.0 for p in pos], {"units": "mm"}),
        "neg_n": var([-i for i in n]),
        "n_scaled": var([float(i) * 2.5 - 1.0 for i in n]),
        "notflag": var([not f for f in flag]),
        "flag_aff": var(flag),
        "label2": var(label),
        "label_inv": var(label),
    }
    return (wall_bytes(header, entries), canonical(
        "wall",
        {"run": table(variables, {"solver": "dassl", "tolerance": 1e-6})},
        {"params": obj({"k": 1.5, "nested": {"c": 3}, "name": "x"}, {"source": "model.mo"}),
         "result": obj({"ok": True, "err": None})},
        {"title": "full", "version": 1, "tags": ["a", "b"]}))


@fixture("wall-interleaved", "interleaved.wll",
         "Two tables written at different rates, with object entries between their rows.",
         ["5.1"])
def wall_interleaved():
    header = {"tabs": {"fast": {"sigs": ["t", "v"]}, "slow": {"sigs": ["t", "w"]}},
              "objs": {"status": {}}}
    entries, fast, slow = [], [], []
    for i in range(6):
        t = i * 0.1
        entries.append({"fast": [t, float(i)]})
        fast.append((t, float(i)))
        if i % 3 == 2:
            entries.append({"slow": [t, -float(i)]})
            slow.append((t, -float(i)))
            entries.append({"status": {"step": i}})
    return (wall_bytes(header, entries), canonical("wall", {
        "fast": table({"t": var([a for a, _ in fast]), "v": var([b for _, b in fast])}),
        "slow": table({"t": var([a for a, _ in slow]), "w": var([b for _, b in slow])}),
    }, {"status": obj({"step": 5})}))


@fixture("wall-tolerant", "tolerant.wll",
         "What readers must accept from existing writers: nil for optional maps, unknown "
         "header keys at every level, and an entry for an undeclared name.",
         ["3.3", "3.4", "5.1.4"])
def wall_tolerant():
    header = {"fmeta": None, "future": {"x": 1},
              "tabs": {"T": {"sigs": ["a"], "tmeta": None, "vmeta": None,
                             "als": {"b": {"s": "a", "t": "inv", "note": "extra"}},
                             "units": "SI"}},
              "objs": {"o": None}}
    entries = [{"T": [1]}, {"ghost": [1, 2, 3]}, {"T": [2]}, {"o": {"x": 1}}]
    return (wall_bytes(header, entries), canonical("wall", {
        "T": table({"a": var([1, 2]), "b": var([-1, -2])})}, {"o": obj({"x": 1})}))


@fixture("wall-truncated-entry", "truncated-entry.wll",
         "The last entry's length runs past the end of the file, as when a writer is "
         "interrupted. Readers return the complete rows and should report the truncation.",
         ["9.1"], truncated=True)
def wall_truncated_entry():
    header = {"tabs": {"T": {"sigs": ["t"]}}, "objs": {}}
    tail = struct.pack(">I", 100) + pack({"T": [2.0]})
    return (wall_bytes(header, [{"T": [0.0]}, {"T": [1.0]}], tail),
            canonical("wall", {"T": table({"t": var([0.0, 1.0])})}))


@fixture("wall-truncated-length", "truncated-length.wll",
         "The file ends two bytes into an entry length.",
         ["9.1"], truncated=True)
def wall_truncated_length():
    header = {"tabs": {"T": {"sigs": ["t"]}}, "objs": {}}
    return (wall_bytes(header, [{"T": [0.0]}], b"\0\0"),
            canonical("wall", {"T": table({"t": var([0.0])})}))


@fixture("wall-empty", "empty.wll",
         "A table with no rows, a table with no signals, and an object with no fields.",
         ["5.1"])
def wall_empty():
    header = {"tabs": {"T": {"sigs": ["a"]}, "E": {"sigs": []}}, "objs": {"o": {}}}
    return (wall_bytes(header, []), canonical(
        "wall", {"T": table({"a": var([])}), "E": table({})}, {"o": obj({})}))


# ---------------------------------------------------------------- meld fixtures

def _simple_meld(values: dict[str, list], comp: bool | None = False, **kw):
    header = {
        "fmeta": {"source": "recon-spec"},
        "tabs": {"T": {"tmeta": {"model": "M"}, "vars": list(values),
                       "toff": {v: {"block": v} for v in values},
                       "vmeta": {"time": {"units": "s"}}}},
        "objs": {"info": {"block": "info", "ometa": {"kind": "summary"}}},
    }
    blocks = {v: Block(x) for v, x in values.items()}
    blocks["info"] = Block({"rows": len(next(iter(values.values())))}, column=False)
    expected = canonical("meld", {"T": table(
        {v: var(decoded(x), {"units": "s"} if v == "time" else None) for v, x in values.items()},
        {"model": "M"})},
        {"info": obj({"rows": len(next(iter(values.values())))}, {"kind": "summary"})},
        {"source": "recon-spec"})
    return meld_bytes(header, blocks, comp, **kw), expected


@fixture("meld-float64", "float64.mld",
         "Float 64 columns, an object, metadata at every level, comp written as false.",
         ["1.3", "2.2", "6", "5.4"])
def meld_float64():
    time = [i * 0.1 for i in range(8)]
    return _simple_meld({"time": time, "x": [t * 3.0 - 1.0 for t in time],
                         "y": [1.0 / (t + 1.0) for t in time]})


@fixture("meld-float32", "float32.mld",
         "Float 32 columns; readers return the float 32 values exactly, widened to double.",
         ["2.2.1"])
def meld_float32():
    time = [i * 0.1 for i in range(8)]
    return _simple_meld({"time": [F32(t) for t in time],
                         "x": [F32(t * 3.0 - 1.0) for t in time]})


@fixture("meld-compressed", "compressed.mld",
         "comp true: every block is an independent bzip2 stream; aliases share a block.",
         ["7", "5.3.3"])
def meld_compressed():
    time = [i * 0.5 for i in range(10)]
    x = [float(i * i) for i in range(10)]
    header = {"tabs": {"T": {
        "vars": ["time", "x", "minus_x", "x_plus"],
        "toff": {"time": {"block": "time"}, "x": {"block": "x"},
                 "minus_x": {"block": "x", "t": "inv"},
                 "x_plus": {"block": "x", "t": "aff(1,0.5)"}}}},
        "objs": {"o": {"block": "o"}}}
    blocks = {"time": Block(time), "x": Block(x), "o": Block({"a": [1, 2, 3]}, column=False)}
    return (meld_bytes(header, blocks, comp=True), canonical("meld", {"T": table({
        "time": var(time), "x": var(x), "minus_x": var([-v for v in x]),
        "x_plus": var([v * 1.0 + 0.5 for v in x])})}, {"o": obj({"a": [1, 2, 3]})}))


@fixture("meld-gzip", "gzip.mld",
         "comp \"gzip\": every block is an independent gzip member; aliases share a block.",
         ["7.1", "7.6", "5.3.3"])
def meld_gzip():
    time = [i * 0.5 for i in range(10)]
    x = [float(i * i) for i in range(10)]
    header = {"tabs": {"T": {
        "vars": ["time", "x", "minus_x", "n"],
        "toff": {"time": {"block": "time"}, "x": {"block": "x"},
                 "minus_x": {"block": "x", "t": "inv"}, "n": {"block": "n"}}}},
        "objs": {"o": {"block": "o"}}}
    blocks = {"time": Block(time), "x": Block(x), "n": Block(list(range(10))),
              "o": Block({"a": [1, 2, 3]}, column=False)}
    return (meld_bytes(header, blocks, comp="gzip"), canonical("meld", {"T": table({
        "time": var(time), "x": var(x), "minus_x": var([-v for v in x]),
        "n": var(list(range(10)))})}, {"o": obj({"a": [1, 2, 3]})}))


@fixture("meld-gzip-shuffle", "shuffle.mld",
         "comp \"gzip\" with the shuffle filter on float 64 and float 32 columns (one of 20 "
         "values, past a fixarray header), an alias of a shuffled signal, and an unfiltered "
         "integer column.",
         ["7.7", "5.3.3"])
def meld_gzip_shuffle():
    time = [i * 0.25 for i in range(20)]
    y = [F32(1.0 + i / 8) for i in range(20)]
    header = {"tabs": {"T": {
        "vars": ["time", "y", "minus_y", "n"],
        "toff": {"time": {"block": "time", "f": "shuffle"},
                 "y": {"block": "y", "f": "shuffle"},
                 "minus_y": {"block": "y", "f": "shuffle", "t": "inv"},
                 "n": {"block": "n"}}}},
        "objs": {"o": {"block": "o"}}}
    blocks = {"time": Block(time, shuffle=True), "y": Block(y, shuffle=True),
              "n": Block(list(range(20))), "o": Block({"a": 1.5}, column=False)}
    return (meld_bytes(header, blocks, comp="gzip"), canonical("meld", {"T": table({
        "time": var(time), "y": var([float(v) for v in y]),
        "minus_y": var([-float(v) for v in y]), "n": var(list(range(20)))})},
        {"o": obj({"a": 1.5})}))


@fixture("meld-types", "types.mld",
         "Columns of booleans, integers across the full 64-bit range, strings of every msgpack "
         "string width (including str 8), maps, arrays and nil, and one column mixing float 32 "
         "and float 64. Aliases apply aff to an integer column (float results).",
         ["2.1", "2.2", "2.3", "8.2"])
def meld_types():
    cols = {
        "b": [True, False, True, True, False, False, True],
        "i": [0, -1, 127, 128, -32769, 2 ** 63 - 1, -2 ** 63],
        "u": [2 ** 64 - 1, 2 ** 32, 255, 256, 65535, 65536, 0],
        "s": ["", "a", "x" * 31, "y" * 32, "z" * 255, "w" * 256, "ünïcødé ✓"],
        "m": [{"a": 1}, {}, {"nested": {"k": [1, "two", None]}}, {"x": True},
              {"f": 0.5}, {"s": "t"}, {"": 0}],
        "arr": [[1, 2], [], [[1], [2, [3]]], ["a"], [None], [True, 1.5], [{"k": 1}]],
        "nil": [None] * 7,
        "mixed": [F32(0.1), 0.1, F32(1.5), 2.25, F32(-3.3), -3.3, 0.0],
        "small": [1, 2, 3, 4, 5, 6, 7],
    }
    header = {"tabs": {"T": {
        "vars": list(cols) + ["small_aff", "small_inv", "b_inv"],
        "toff": {**{c: {"block": c} for c in cols},
                 "small_aff": {"block": "small", "t": "aff(0.5,0)"},
                 "small_inv": {"block": "small", "t": "inv"},
                 "b_inv": {"block": "b", "t": "inv"}}}},
        "objs": {}}
    blocks = {c: Block(v) for c, v in cols.items()}
    variables = {c: var(decoded(v)) for c, v in cols.items()}
    variables["small_aff"] = var([float(x) * 0.5 + 0.0 for x in cols["small"]])
    variables["small_inv"] = var([-x for x in cols["small"]])
    variables["b_inv"] = var([not x for x in cols["b"]])
    return (meld_bytes(header, blocks, comp=False),
            canonical("meld", {"T": table(variables)}))


@fixture("meld-unicode", "unicode.mld",
         "Table, variable, object and metadata names outside ASCII.",
         ["2.1", "4"])
def meld_unicode():
    header = {"fmeta": {"modèle": "Müller"},
              "tabs": {"結果": {"vars": ["時間", "température", "🚀"],
                              "toff": {"時間": {"block": "a"}, "température": {"block": "b"},
                                       "🚀": {"block": "b", "t": "aff(1,-273.15)"}},
                              "vmeta": {"température": {"unité": "K"}}}},
              "objs": {"Ωbject": {"block": "o"}}}
    blocks = {"a": Block([0.0, 1.0]), "b": Block([300.0, 301.5]),
              "o": Block({"clé": "valeur"}, column=False)}
    return (meld_bytes(header, blocks, comp=False), canonical("meld", {"結果": table({
        "時間": var([0.0, 1.0]), "température": var([300.0, 301.5], {"unité": "K"}),
        "🚀": var([300.0 - 273.15, 301.5 - 273.15])})},
        {"Ωbject": obj({"clé": "valeur"})}, {"modèle": "Müller"}))


@fixture("meld-empty", "empty.mld",
         "A table of zero-length columns, a table with no variables, and no objects.",
         ["5.3"])
def meld_empty():
    header = {"tabs": {"Z": {"vars": ["a", "b"], "toff": {"a": {"block": "a"},
                                                          "b": {"block": "b"}}},
                       "N": {"vars": [], "toff": {}}},
              "objs": {}}
    return (meld_bytes(header, {"a": Block([]), "b": Block([])}, comp=False),
            canonical("meld", {"Z": table({"a": var([]), "b": var([])}), "N": table({})}))


@fixture("meld-jrecon-style", "jrecon-style.mld",
         "The shape jrecon writes: no comp key, \"t\": \"\" on untransformed variables, a vmeta "
         "entry for every variable, and stale header bytes in the padding.",
         ["3", "6.3", "8.1.4"])
def meld_jrecon_style():
    time = [0.0, 0.5, 1.0]
    header = {"fmeta": {}, "tabs": {"T": {
        "tmeta": {}, "vars": ["time", "x", "neg_x"],
        "toff": {"time": {"block": "time", "t": ""}, "x": {"block": "x", "t": ""},
                 "neg_x": {"block": "x", "t": "inv"}},
        "vmeta": {"time": {}, "x": {}, "neg_x": {}}}},
        "objs": {}}
    blocks = {"time": Block(time), "x": Block([2.0, 4.0, 8.0])}
    return (meld_bytes(header, blocks, comp=None, stale_padding=True),
            canonical("meld", {"T": table({"time": var(time), "x": var([2.0, 4.0, 8.0]),
                                           "neg_x": var([-2.0, -4.0, -8.0])})}))


@fixture("meld-wide-reservation", "wide-reservation.mld",
         "Header space reserved with 9-byte placeholders, as for files that may reach 4 GiB, "
         "so the rewritten header is followed by a long run of zero padding.",
         ["6.1", "6.2"])
def meld_wide_reservation():
    return _simple_meld({"time": [0.0, 1.0, 2.0], "x": [5.0, 6.0, 7.0]}, width=9)


@fixture("meld-tolerant", "tolerant.mld",
         "nil for every optional map, and unknown keys in the header, a table, a variable's "
         "offsets and an object.",
         ["3.3", "3.4"])
def meld_tolerant():
    header = {"fmeta": None, "x-future": [1, 2],
              "tabs": {"T": {"tmeta": None, "vmeta": None, "vars": ["a"],
                             "toff": {"a": {"block": "a", "crc": 12345}}, "rate": 10}},
              "objs": {"o": {"block": "o", "ometa": None, "kind": "z"}}}
    return (meld_bytes(header, {"a": Block([1, 2, 3]), "o": Block({}, column=False)}, comp=False),
            canonical("meld", {"T": table({"a": var([1, 2, 3])})}, {"o": obj({})}))


# ---------------------------------------------------------------- legacy fixtures

LEGACY = [
    {"name": "legacy-pyrecon-py2-meld", "file": "fullRobot.mld", "source": "fullRobot.mld",
     "description": "Written by the Python 2 implementation (dsres2meld on a Modelica robot "
                    "model): legacy msgpack raw strings, float 32 data, 5-byte placeholders. "
                    "Too large for an expected.json, so checks.json samples it.",
     "covers": ["2.1.2", "2.2.1", "6"]},
    {"name": "legacy-crecon-wall", "file": "crecon.wll", "source": "test.wll", "entries": 50,
     "description": "The first 50 entries of a wall written by crecon (msgpack-c 0.5.6, raw "
                    "strings): 100 signals and 100 aliases using inv and aff. A byte-exact "
                    "prefix of jrecon's test.wll ending on an entry boundary.",
     "covers": ["2.1.2", "8.2"]},
    {"name": "legacy-crecon-broken-wall", "file": "crecon-broken.wll",
     "source": "broken_test.wll", "entries": 1, "extra": 64,
     "description": "A byte-exact prefix of jrecon's broken_test.wll. Its first entry has "
                    "length 0, which is not valid msgpack; the bytes after it, read as a length, "
                    "give 2175233401. Readers may stop there with no rows (as expected.json "
                    "shows) or report the file as corrupt.",
     "covers": ["9.2"], "truncated": True, "corrupt": True},
]


def _entry_end(data: bytes, entries: int) -> int:
    (hlen,) = struct.unpack(">I", data[14:18])
    pos = 18 + hlen
    for _ in range(entries):
        (elen,) = struct.unpack(">I", data[pos:pos + 4])
        pos += 4 + elen
    return pos


def checks_for(canon: dict) -> dict:
    """Sampled checks for a file too large for a full expected.json."""
    tables = {}
    for name, tab in canon["tables"].items():
        names = sorted(tab["variables"])
        picked = names[:3] + names[len(names) // 2:len(names) // 2 + 2] + names[-3:]
        rows = {len(v["values"]) for v in tab["variables"].values()}
        tables[name] = {
            "variable_count": len(names),
            "row_count": rows.pop() if len(rows) == 1 else None,
            "samples": {v: {"metadata": tab["variables"][v]["metadata"],
                            "first": tab["variables"][v]["values"][:3],
                            "last": tab["variables"][v]["values"][-3:]}
                        for v in dict.fromkeys(picked)},
        }
    return {"format": canon["format"], "metadata": canon["metadata"], "tables": tables,
            "objects": canon["objects"]}


# ---------------------------------------------------------------- driver

def write(path: str, data: bytes | str) -> None:
    mode = "wb" if isinstance(data, bytes) else "w"
    kw = {} if isinstance(data, bytes) else {"encoding": "utf-8", "newline": "\n"}
    with open(path, mode, **kw) as fp:
        fp.write(data)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--legacy-source", help="directory with fullRobot.mld, test.wll, broken_test.wll")
    args = ap.parse_args()

    index = []
    failures = 0
    for f in FIXTURES:
        data, expected = f["make"]()
        got, truncated = reference_reader.read(data)
        problems = compare(expected, got)
        if truncated != f["truncated"]:
            problems.append("truncated: expected %s, reference reader says %s"
                            % (f["truncated"], truncated))
        if problems:
            failures += 1
            print("FAIL %s:\n  %s" % (f["name"], "\n  ".join(problems)))
        d = os.path.join(ROOT, f["name"])
        os.makedirs(d, exist_ok=True)
        write(os.path.join(d, f["file"]), data)
        write(os.path.join(d, "expected.json"), reference_reader.dumps(expected))
        index.append({"name": f["name"], "file": f["name"] + "/" + f["file"],
                      "expected": f["name"] + "/expected.json", "truncated": f["truncated"],
                      "covers": f["covers"], "description": f["description"]})

    for f in LEGACY:
        d = os.path.join(ROOT, f["name"])
        os.makedirs(d, exist_ok=True)
        target = os.path.join(d, f["file"])
        if args.legacy_source:
            with open(os.path.join(args.legacy_source, f["source"]), "rb") as fp:
                src = fp.read()
            if "entries" in f:
                src = src[:_entry_end(src, f["entries"]) + f.get("extra", 0)]
            write(target, src)
        with open(target, "rb") as fp:
            data = fp.read()
        canon, truncated = reference_reader.read(data)
        if truncated != f.get("truncated", False):
            failures += 1
            print("FAIL %s: truncated is %s" % (f["name"], truncated))
        entry = {"name": f["name"], "file": f["name"] + "/" + f["file"],
                 "truncated": f.get("truncated", False), "covers": f["covers"],
                 **({"corrupt": True} if f.get("corrupt") else {}),
                 "description": f["description"]}
        if len(data) > 1_000_000:
            write(os.path.join(d, "checks.json"), reference_reader.dumps(checks_for(canon)))
            entry["checks"] = f["name"] + "/checks.json"
        else:
            write(os.path.join(d, "expected.json"), reference_reader.dumps(canon))
            entry["expected"] = f["name"] + "/expected.json"
        index.append(entry)

    d = os.path.join(ROOT, "error-bad-identifier")
    os.makedirs(d, exist_ok=True)
    write(os.path.join(d, "bad-identifier.mld"), b"recon:meld:v99" + b"\0\0\0\x01\x80")
    index.append({"name": "error-bad-identifier", "file": "error-bad-identifier/bad-identifier.mld",
                  "error": True, "covers": ["1.1.4", "11.2"],
                  "description": "A future version identifier: readers must reject the file."})

    d = os.path.join(ROOT, "error-unknown-codec")
    os.makedirs(d, exist_ok=True)
    header = {"tabs": {"T": {"vars": ["x"], "toff": {"x": {"block": "x"}}}}}
    write(os.path.join(d, "unknown-codec.mld"),
          meld_bytes(header, {"x": Block([1.0, 2.0])}, comp="lzma"))
    index.append({"name": "error-unknown-codec", "file": "error-unknown-codec/unknown-codec.mld",
                  "error": True, "data_only": True, "covers": ["7.4", "7.5"],
                  "description": "comp names a codec no reader knows (\"lzma\"), its block "
                                 "uncompressed msgpack: readers must refuse the data, not read "
                                 "it as uncompressed. The header may be read."})

    write(os.path.join(ROOT, "index.json"),
          json.dumps({"version": "v01", "fixtures": index}, indent=1, ensure_ascii=False) + "\n")
    print("%d fixtures written, %d failed" % (len(index), failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

# Recon format v01: clarifications

Status: normative. Applies to files identified as `recon:wall:v01` and `recon:meld:v01`.

[SPEC.md](SPEC.md) describes the `wall` and `meld` formats but leaves a number of points open.
The Python, Java and C implementations have resolved those points differently, and some of
their files cannot be read by the others. This document settles each point. Where it and
SPEC.md differ, this document takes precedence.

None of these clarifications changes the format identifier. The rules are chosen so that the
files existing implementations actually produce stay readable. Where an existing writer
produced something these rules no longer allow, the reader rules still accept it. The writer
rules apply to new files.

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are to be interpreted as described in
[RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and
[RFC 8174](https://www.rfc-editor.org/rfc/rfc8174) when, and only when, they appear in all capitals.

"msgpack" refers to the current [MessagePack specification](https://github.com/msgpack/msgpack/blob/master/spec.md).

## 1. File layout

### 1.1 Leading bytes

1. A file starts with 14 ASCII bytes: `recon:wall:v01` or `recon:meld:v01`.
2. These are followed by the header length: an unsigned 32-bit integer in big-endian byte order.
   It counts the bytes of the msgpack-encoded header only. It does not count the 14 identifier
   bytes, the 4 length bytes or any padding.
3. The header occupies the bytes immediately after the length, starting at offset 18.
4. A reader MUST reject a file whose first 14 bytes are not the identifier it expects.

### 1.2 Wall entries

1. In a wall file, the first entry starts immediately after the header. There is no padding.
2. Each entry is an unsigned 32-bit big-endian length followed by that many bytes of msgpack
   data. The length does not count its own 4 bytes.
3. Entries continue to the end of the file.

### 1.3 Meld data blocks

1. In a meld file, data blocks follow the header, possibly after padding (section 6).
2. Each block is located only through an `i` (offset) and `l` (length) pair in the header.
   `i` is an absolute byte offset from the start of the file. `l` is the block's length in bytes
   as stored, so compressed if the file is compressed (section 7).
3. Blocks MAY appear in any order. Two variables MAY refer to the same block (section 5.3).
   A block MUST lie entirely within the file and MUST NOT overlap the header.

## 2. msgpack encoding

### 2.1 Strings

1. Every name (tables, objects, variables, fields) and every header key MUST be encoded as a
   msgpack `str`. Its bytes MUST be valid UTF-8.
2. Readers MUST accept every `str` format: fixstr, str 8, str 16 and str 32. Files written
   before the `str`/`bin` split in msgpack encode strings with the legacy "raw" type. Its byte
   formats are identical to fixstr, str 16 and str 32, so they need no special handling.
3. Writers MAY use str 8 (`0xd9`). Readers that cannot decode it do not conform to this
   document.
4. Some legacy files may contain string values that are not valid UTF-8. A reader SHOULD NOT
   fail to open such a file. It SHOULD decode those values in a way that loses no other data,
   for example by substituting replacement characters.
5. Names are compared byte for byte, with no Unicode normalisation or case folding.

### 2.2 Numbers

1. Floating-point values MAY be encoded as float 32 or float 64. Readers MUST accept both,
   including a mix of both within one column.
2. Writers SHOULD use float 64 unless the producer has chosen single precision for the file.
   A writer MUST NOT silently narrow float 64 data to float 32.
3. Integers MAY use any msgpack integer format. Readers MUST decode the full signed and
   unsigned 64-bit ranges without error. If the platform has no 64-bit integer type, the value
   MUST be represented exactly, for example as a BigInt in JavaScript.

### 2.3 Other types

1. Table values, field values and metadata values MAY be of any msgpack type except `ext`,
   including nil, arrays and maps.
2. This document defines no `ext` types. A reader MAY reject data containing them.
3. Metadata maps MUST use `str` keys.

## 3. Optional keys, nil and unknown keys

SPEC.md asks writers to omit optional keys rather than write nil. Existing writers have written
optional keys as nil, as empty maps, and, for transforms, as empty strings. The following rules
cover all three.

1. Writers MUST NOT write nil as the value of any header key. An optional key with no value
   MUST be omitted.
2. Writers MAY write an empty map for an optional metadata map (`fmeta`, `tmeta`, `vmeta`,
   `ometa`, an object's metadata in a wall header, or one variable's entry in `vmeta`).
3. Readers MUST treat an absent key, nil and, for metadata maps, an empty map identically.
4. Readers MUST ignore header keys they do not recognise, at every level of the header.
   This keeps v01 readers compatible with additive extensions.
5. Writers MUST NOT write header keys other than those defined in SPEC.md and this document.
   Extensions are reserved for future versions.

The keys, and whether each is required:

| Where | Key | Required | Value |
|---|---|---|---|
| wall header | `fmeta` | no | map: file metadata |
| wall header | `tabs` | yes | map: table name → wall table |
| wall header | `objs` | yes | map: object name → object metadata map |
| wall table | `sigs` | yes | array of signal names |
| wall table | `als` | no | map: alias name → `{"s": base, "t": transform}` |
| wall table | `tmeta` | no | map: table metadata |
| wall table | `vmeta` | no | map: variable name → metadata map |
| wall alias | `s` | yes | base signal name |
| wall alias | `t` | no | transform string (section 8) |
| meld header | `fmeta` | no | map: file metadata |
| meld header | `tabs` | yes | map: table name → meld table |
| meld header | `objs` | yes | map: object name → meld object |
| meld header | `comp` | no | `true` (bzip2), `"gzip"`, or absent or `false` (uncompressed) (section 7) |
| meld table | `vars` | yes | array of variable names |
| meld table | `toff` | yes | map: variable name → `{"i", "l", "t"}` |
| meld table | `tmeta` | no | map: table metadata |
| meld table | `vmeta` | no | map: variable name → metadata map |
| meld variable | `i`, `l` | yes | unsigned integers (sections 1.3 and 6) |
| meld variable | `t` | no | transform string (section 8) |
| meld variable | `f` | no | filter: `"shuffle"` (section 7.7) |
| meld object | `i`, `l` | yes | unsigned integers |
| meld object | `ometa` | no | map: object metadata |

Readers SHOULD tolerate an absent `tabs` or `objs` by treating it as empty.

## 4. Names and structure

1. Tables and objects share one namespace: a name MUST NOT be used for both a table and an
   object, and MUST NOT be used twice.
2. Within a table, signal and alias names share one namespace: a name MUST NOT appear in both
   `sigs` and `als`, or twice in either.
3. Names SHOULD be non-empty. Hierarchy is expressed in names, such as `a.b.c`; the format gives
   no meaning to the separator.
4. Keys in a table's `vmeta` MUST be names of variables in that table.

## 5. Tables, aliases and objects

### 5.1 Wall entries

1. Each entry MUST be a msgpack map with exactly one key. A reader MAY reject an entry with more
   than one key.
2. If the key is a table name, the value MUST be an array with exactly one element per name in
   that table's `sigs`, in the same order. This is a row entry.
3. If the key is an object name, the value MUST be a map from field names to values. This is a
   field entry.
4. Readers MUST ignore entries whose key is neither a declared table nor a declared object.
5. An object's value is found by applying its field entries in file order, field by field. A
   later value for a field replaces an earlier one. Nested maps are replaced, not merged. A nil
   field value is a value, not a removal.

### 5.2 Wall aliases

1. An alias's `s` MUST name a signal in the same table's `sigs`. It MUST NOT name an alias, and
   aliases of aliases are not permitted.
2. An alias's value in each row is its base signal's value in that row, with the alias's
   transform applied (section 8).

### 5.3 Meld tables

1. `vars` lists every variable in the table, signals and aliases alike, in the order the writer
   chooses for presentation.
2. Every name in `vars` MUST have an entry in `toff`, and every key in `toff` MUST appear in
   `vars`.
3. A meld file does not record which variables are aliases. A writer stores an alias by giving
   it the same `i` and `l` as its base signal, plus the alias's transform as `t`. It MUST NOT
   store a second copy of the data, and the stored block MUST hold the untransformed values of
   the base signal.
4. Each variable's block decodes to an array holding that variable's values, first row first.
   All variables of one table MUST have the same number of values. A reader MAY reject a table
   whose columns differ in length.

### 5.4 Meld objects

An object's block decodes to a map from field names to field values.

## 6. Meld header reservation and padding

A meld writer usually writes the header before the data, because it does not yet know the
offsets. It then rewrites the header in place once the offsets are known. The rewritten header
MUST NOT be longer than the space the first one reserved.

1. Before the offsets are known, a writer reserves space by writing a placeholder for each `i`
   and `l`. Each placeholder MUST encode to at least as many bytes as the final value will.
   A placeholder of 5 bytes covers values below 2^32 (uint 32). A placeholder of 9 bytes covers
   all values (uint 64). Writers that may produce files of 4 GiB or more MUST reserve 9 bytes.
   The placeholder MAY be any msgpack value of the required size. A writer MAY instead write
   the provisional values compactly and add the difference as padding after the header.
   pyrecon uses a 4-character string (5 bytes); jrecon uses the padding approach.
2. When the header is rewritten, the header length field (1.1) is updated to the new, possibly
   shorter, length. The bytes between the end of the header and the first data block are
   padding.
3. Padding content is unspecified. Writers SHOULD write zero bytes. Readers MUST NOT interpret
   padding: existing writers leave stale bytes from the first header there.
4. In a complete file, every `i` and `l` MUST be an unsigned integer. A reader that finds any
   other value, for example a placeholder left by an interrupted writer, MUST treat that
   variable's or object's data as missing. It MUST NOT treat the value as an offset.

## 7. Compression (meld only)

1. `comp` names how every data block of the file is stored:

   | `comp` | Blocks |
   |---|---|
   | absent, `false` or nil | uncompressed msgpack |
   | `true` | each a complete, independent bzip2 stream, starting with `BZh` |
   | `"gzip"` | each a complete, independent gzip member ([RFC 1952](https://www.rfc-editor.org/rfc/rfc1952)), starting with `1F 8B` |

   A compressed block decompresses to the block's msgpack bytes (or, with a filter, to the
   bytes 7.6 describes).
2. The header is never compressed.
3. All blocks in one file are stored the same way. Wall files are never compressed.
4. A reader that cannot decompress a file's codec MUST report an error when asked for its data.
   It MUST NOT return undecoded bytes. It MAY still give access to the header, which holds names
   and metadata.
5. A reader MUST treat any other value of `comp` (another string, a number, ...) as a codec it
   cannot decompress (7.4). It MUST NOT read such blocks as uncompressed. Future codecs are
   added to 7.1 by name; this rule is what lets them keep the v01 identifier (11).
6. Readers MUST support gzip. They SHOULD support bzip2, which older files use. Writers that
   compress SHOULD write gzip; they MAY write bzip2 for readers that predate it.
7. Filters. In a file whose `comp` is a string, a meld variable's entry in `toff` MAY carry
   `"f": "shuffle"`. Its block, after decompression, is then the msgpack array header of a
   column of n values that are all float 64 (or all float 32), followed by the column's records
   (`CB` and 8 bytes, or `CA` and 4) split into byte planes: the first byte of every record,
   then the second byte of every record, and so on. Reading it means putting the records back
   together. An alias MUST carry the same `f` as its base signal, as it shares its block (5.3.3).
   Objects are never filtered. A reader that finds an `f` other than `"shuffle"` MUST treat the
   variable's data as unreadable (7.4). Filters are only allowed with a string `comp`, so a
   reader that predates them always refuses the file's data before it could misread a block.

## 8. Transforms

### 8.1 Syntax

A transform string is one of the following, written here as ABNF ([RFC 5234](https://www.rfc-editor.org/rfc/rfc5234)):

```
transform = "inv" / "aff(" number "," number ")"
number    = [ "+" / "-" ] ( 1*DIGIT [ "." *DIGIT ] / "." 1*DIGIT ) [ exponent ]
exponent  = ( "e" / "E" ) [ "+" / "-" ] 1*DIGIT
```

1. Space characters (U+0020) MAY appear anywhere in the string. Readers MUST ignore them.
2. Numbers use `.` as the decimal separator, whatever the locale. Readers MUST NOT parse them
   in a locale-dependent way.
3. Writers MUST NOT write non-finite numbers (`inf`, `nan`) or numbers outside this grammar.
4. An empty string means no transform. Writers MUST omit `t` rather than write an empty string.

### 8.2 Meaning

A transform applies to each value independently:

| Transform | Boolean | Integer | Float | Any other type |
|---|---|---|---|---|
| `inv` | logical not | negation | negation | unchanged |
| `aff(s,o)` | unchanged | `x*s + o` as a float | `x*s + o` | unchanged |

1. The affine transform multiplies by the scale and then adds the offset: `x*s + o`.
   It does not compute `(x + o)*s`.
2. Affine arithmetic MUST be done in at least double precision, whatever the stored precision
   of `x`. The result is a floating-point value even when `x` is an integer.
3. Booleans are not numbers for this purpose: `aff` leaves them unchanged, and `inv` applies a
   logical not rather than a negation.

### 8.3 Invalid transforms

A reader that finds a transform string it cannot parse:

1. MUST NOT apply it as if it were some other transform;
2. SHOULD report it to the user;
3. MAY either return the base values untransformed or refuse access to that variable. It MUST
   NOT refuse access to the rest of the file.

## 9. Incomplete wall files

A wall file grows while a simulation runs. A writer that is interrupted can leave an incomplete
last entry.

1. If fewer than 4 bytes remain where an entry length is expected, or an entry's length
   exceeds the bytes remaining in the file, the reader MUST treat the file as ending after the
   previous complete entry. It SHOULD report that the file was truncated.
2. If a complete entry cannot be decoded as msgpack, the reader MAY either stop there, as in
   item 1, or report the file as corrupt.
3. A reader MUST NOT return a partial row.

## 10. Remote access (informative)

A meld file is designed to be read over HTTP using `Range` requests:

1. Read the header length, bytes 14 to 17. A reader can instead fetch a larger first range,
   for example 64 KiB, which often contains the whole header in one request.
2. Read the header, starting at byte 18.
3. For each variable or object, read the block `[i, i + l)`: one request per column.

Servers that ignore `Range` and answer `200` with the whole file are common. Readers SHOULD
detect this and use the full response rather than fail.

## 11. Versioning

1. These clarifications do not change the identifiers. Files written under these rules remain
   `recon:wall:v01` and `recon:meld:v01`.
2. A change that a conforming v01 reader could not handle MUST use a new identifier, such as
   `v02`.

## Appendix A. Known deviations in existing implementations (informative)

This list comes from reading each implementation's source as of December 2026. Each item is a
known incompatibility with this document, to be fixed in that implementation.

### pyrecon (Python, reference)

- The meld writer always stores floats as float 32 (2.2.2).
- The wall writer stores a table's metadata as nil when none is given (3.1).
- The wall and meld readers require `fmeta`, `tmeta`, `vmeta` and `comp` to be present (3.3),
  so they cannot open melds written by jrecon, which have no `comp` key.
- Placeholders are 5 bytes, so meld files are limited to 4 GiB (6.1).
- String values that are not valid UTF-8 make the file fail to open (2.1.4).
- `dsres2meld` gives some aliases the wrong sign when their base signal is itself negated in
  the source `.mat` file. This is a conversion error rather than a format question.

### jrecon (Java)

- The meld writer omits `comp` (3), writes `"t": ""` (8.1.4), and writes a `vmeta` entry for
  every variable (allowed by 3.2).
- `wall2meld` stores alias data that has already been transformed, and stores the transform as
  well, so aliases are transformed twice. It also stores the data a second time (5.3.3).
- The wall writer does not write alias metadata.
- Offsets and lengths are 32-bit signed integers (2.2.3, 6.1). Reading an integer value outside
  the 32-bit range fails (2.2.3).
- Readers reject unknown keys in a table definition (3.4), and fail on nil metadata (3.3),
  which pyrecon's wall writer produces.
- Affine numbers are parsed with a locale-dependent parser (8.1.2). The affine transform on an
  integer truncates the scale and returns an integer (8.2.2). An unknown transform aborts the
  read (8.3).

### crecon (C)

- It bundles msgpack-c 0.5.6, which cannot decode str 8 (2.1.3), so it cannot read strings of
  32 to 255 bytes written by modern msgpack libraries.
- The affine transform is applied as `(x + o)*s` (8.2.1).
- File, table and variable metadata are always written as empty maps; the metadata API is
  declared but not implemented.
- Header keys are matched by prefix rather than exactly (2.1.5).
- It implements wall only. It has no meld support.

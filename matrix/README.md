# Read/write matrix

The conformance fixtures (`../fixtures`) check that every implementation *reads* the same files
the same way. The read/write matrix checks the other half: that every implementation reads what
every other implementation *writes*. Each writer writes each scenario in `scenarios/` as a wall
and as a meld; each reader dumps every file written; each dump is compared with what the
scenario says the file holds.

```sh
python tools/matrix.py \
  --writer reference="python tools/reference_writer.py" --writer pyrecon="recon write" \
  --reader reference="python tools/reference_reader.py" --reader pyrecon="recon dump"
```

`tools/matrix.py` prints a table of files read correctly (writer by reader), then the details of
every failure; with `$GITHUB_STEP_SUMMARY` set it writes the table there too. Its exit status is
the number of failures. `.github/workflows/matrix.yml` builds pyrecon, jrecon, crecon, tsrecon,
mrecon, ReconFormat.jl and csrecon and runs them all, with the reference writer and reader, on every pull
request, every week, and on demand with any ref of each implementation.

## What an implementation provides

- A **writer**: `COMMAND SCENARIO OUT`. `SCENARIO` is the scenario as msgpack (below); `OUT` is
  the file to write, a wall if it ends in `.wll` and otherwise a meld. Exit 0 when written; exit
  **3** when the scenario needs something the implementation cannot write (such as float 32
  columns), with the reason on stderr; anything else is a failure.
- A **reader**: `COMMAND FILE`, printing the file as the canonical JSON of
  `../fixtures/README.md` (the same command `tools/check.py` runs on the fixtures).

| Implementation | Writer | Reader |
|---|---|---|
| reference | `python tools/reference_writer.py` | `python tools/reference_reader.py` |
| pyrecon | `recon write` | `recon dump` |
| jrecon | `java -cp CP io.github.reconformat.recon.Write` | `java -cp CP io.github.reconformat.recon.Dump` |
| crecon | `recon-write` | `recon-dump` |
| tsrecon | `recon-write` (`dist/cli/recon-write.mjs`) | `recon-dump` |
| mrecon | `tools/recon-write` (Octave) | `tools/recon-dump` |
| ReconFormat.jl | `julia --project=. bin/recon-write.jl` | `julia --project=. bin/recon-dump.jl` |
| csrecon | `dotnet tools/ReconWrite/bin/Release/net8.0/ReconWrite.dll` | `dotnet tools/ReconDump/bin/Release/net8.0/ReconDump.dll` |

A writer exits 3 rather than writing something else: a float 32 column written as float 64, or
an integer column written as floats, would be read back differently and fail.

## Scenarios

`scenarios/*.json`, given to writers as msgpack (`tools/matrix.py` converts them, filling in
absent keys: a float signal's values become float 64, whatever the JSON shows, and every other
float is float 64 too):

```json
{
  "description": "what the scenario covers",
  "metadata": {"title": "file metadata"},
  "tables": [{
    "name": "T",
    "metadata": {},
    "signals": [{"name": "time", "type": "float64", "metadata": {"units": "s"}}],
    "aliases": [{"name": "neg", "of": "time", "transform": "inv", "metadata": {}}],
    "rows": [[0.0], [0.5]]
  }],
  "objects": [{"name": "O", "metadata": {}, "fields": [{"a": 1}, {"a": 2, "b": "x"}]}]
}
```

- A signal's `type` is `float64`, `float32`, `int`, `bool` or `string`: how its values are
  stored. `rows` hold one value per signal, in order.
- An alias's `transform` is `inv`, `aff(s,o)` or absent (CLARIFICATIONS.md 8).
- An object's `fields` are wall field entries, in order. A meld object holds them merged, a later
  value of a field replacing an earlier one (5.1.5).

What a file must read as follows from the scenario: float 32 values rounded to float 32,
transforms applied as CLARIFICATIONS.md 8.2 says, object fields merged. Comparison is that of
`tools/compare.py`, exact, so no tolerance is needed.

| Scenario | Covers |
|---|---|
| `basic` | float 64 signals, `inv` and `aff` aliases, metadata at every level, an object written in two field entries |
| `float32` | every float signal float 32, with an `aff` alias, and no float object field (so writers that narrow a whole meld can write it) |
| `types` | integers (beyond 2^53 too), booleans and strings, with `inv` aliases of an integer and a boolean |
| `tables` | two tables of different lengths and two objects |
| `unicode` | names and metadata outside ASCII, including outside the Basic Multilingual Plane |
| `sizes` | a table with no rows, a table of one row (a meld column of one value is still an array), a table of one signal |

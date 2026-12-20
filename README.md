# recon-spec

Specification of the **recon** file formats: `wall` and `meld`, two
[msgpack](https://msgpack.org)-based formats for storing simulation results (time series,
objects and metadata) in a way that suits networks and the web.

- **wall** (`recon:wall:v01`) is optimised for writing. It is an append-only journal that a
  simulation can write rows and object fields to as it runs, for several tables at once.
- **meld** (`recon:meld:v01`) is optimised for reading. Each column and object is stored
  contiguously, with its offset in the header, so a client can fetch one signal with a single
  HTTP `Range` request.

## Documents

| Document | Status |
|---|---|
| [SPEC.md](SPEC.md) | The original specification and design rationale (2014). |
| [CLARIFICATIONS.md](CLARIFICATIONS.md) | **Normative** clarifications to v01 that resolve points SPEC.md leaves open. Takes precedence where the two differ. |

Implementers should read both documents: SPEC.md for the layout and CLARIFICATIONS.md for
the exact rules.

## Conformance fixtures

[`fixtures/`](fixtures/README.md) holds sample files covering CLARIFICATIONS.md, each with the
canonical JSON a reader must produce. `tools/` has the generator, a small reference reader written
from CLARIFICATIONS.md, and `check.py`, which runs any implementation's dump command against every
fixture:

```
pip install msgpack
python tools/check.py recon dump
```

## Read/write matrix

[`matrix/`](matrix/README.md) checks that every implementation reads what every other one writes:
each writes the scenarios in `matrix/scenarios/` as walls and melds, each reads every file
written, and `tools/matrix.py` compares. A workflow runs it on every implementation (with a
reference writer, `tools/reference_writer.py`) on each pull request and weekly.

## Implementations

| Language | Repository |
|---|---|
| Python (reference) | [reconformat/pyrecon](https://github.com/reconformat/pyrecon) |
| Java | [reconformat/jrecon](https://github.com/reconformat/jrecon) |
| C | [reconformat/crecon](https://github.com/reconformat/crecon) |
| TypeScript (Node and browsers) | [reconformat/tsrecon](https://github.com/reconformat/tsrecon) |
| MATLAB and GNU Octave | [reconformat/mrecon](https://github.com/reconformat/mrecon) |
| Julia (with SciML, ModelingToolkit and Dyad) | [reconformat/ReconFormat.jl](https://github.com/reconformat/ReconFormat.jl) |
| C# / .NET (.NET Framework 4.8, .NET 8 and later; compatible with Aras Innovator) | [reconformat/csrecon](https://github.com/reconformat/csrecon) |

## History

The formats were designed by Michael Tiller and Peter Harman and presented at the Modelica
Conference 2014. SPEC.md was moved here from `pyrecon/docs/SPEC.md`, with its history.

## License

[MIT](LICENSE). Copyright (c) 2013 Michael M. Tiller (the original specification) and
Copyright (c) 2026 CAE Tech Limited (the clarifications, fixtures, matrix and tools).

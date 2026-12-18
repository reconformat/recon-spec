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

Conformance fixtures will live in `fixtures/`: sample files with the content each reader is
expected to produce.

## Implementations

| Language | Repository |
|---|---|
| Python (reference) | [reconformat/pyrecon](https://github.com/reconformat/pyrecon) |
| Java | [reconformat/jrecon](https://github.com/reconformat/jrecon) |
| C | [reconformat/crecon](https://github.com/reconformat/crecon) (wall only) |

## History

The formats were designed by Michael Tiller and Peter Harman and presented at the Modelica
Conference 2014. SPEC.md was moved here from `pyrecon/docs/SPEC.md`, with its history.

## License

[MIT](LICENSE)

# csvclean

A small, dependency-free CSV cleaning CLI in pure Python (standard library
only, Python 3.9+).

It cleans the mess that spreadsheets and exports tend to leave behind:

- **Trims** leading/trailing whitespace from every field
  (inner whitespace is left alone).
- **Drops blank rows** — empty lines and rows whose fields are all empty.
- **Removes duplicate rows**, keeping the first occurrence, so the order
  of the surviving rows matches the input. Comparison happens after
  trimming, so ` alice ,30` and `alice,30` are duplicates.
- **Unifies line endings** to LF (or CRLF with `--newline crlf`),
  whatever mix the input used.
- **Reports statistics** — rows read/written, blank and duplicate rows
  removed, cells trimmed — on stderr, so stdout stays pipe-clean.

Quoted fields are handled properly via Python's `csv` module, including
fields containing the delimiter, double quotes, or embedded newlines.
A UTF-8 BOM on the input is stripped.

## Safety: your input is never overwritten

- With no `-o`, cleaned CSV goes to **stdout**.
- `-o FILE` writes to a **new** file. If `FILE` already exists, csvclean
  refuses unless you pass `--force`.
- Writing over the **input file itself is always refused**, even with
  `--force` — including via a different spelling of the same path
  (`./in.csv` vs `in.csv`) or a symlink to it.

## Usage

```console
$ python3 csvclean.py people.csv
name,age
alice,30
bob,25
csvclean: rows read: 5, rows written: 3, blank rows removed: 1, duplicate rows removed: 1, cells trimmed: 3
```

(The statistics line goes to stderr; the CSV goes to stdout.)

```console
# Write to a new file instead of stdout
$ python3 csvclean.py people.csv -o people-clean.csv

# Pipe through it
$ cat people.csv | python3 csvclean.py - > people-clean.csv

# Semicolon-delimited, CRLF output, machine-readable stats
$ python3 csvclean.py export.csv --delimiter ';' --newline crlf --stats-json

# Turn individual steps off
$ python3 csvclean.py people.csv --no-dedupe --keep-blank --no-trim -q
```

### Options

| Option | Effect |
| --- | --- |
| `-o, --output FILE` | Write to `FILE` instead of stdout |
| `--force` | Allow overwriting an existing output file (never the input) |
| `--no-dedupe` | Keep duplicate rows |
| `--keep-blank` | Keep blank rows |
| `--no-trim` | Do not trim whitespace around fields |
| `--delimiter CHAR` | Field delimiter, one character (default `,`) |
| `--encoding ENC` | Input encoding (default `utf-8-sig`, strips a BOM) |
| `--newline lf\|crlf` | Output line ending (default `lf`) |
| `--stats-json` | Report statistics as JSON on stderr |
| `-q, --quiet` | Do not report statistics |
| `--version` | Print version and exit |

Exit code is `0` on success and `2` on any error (missing input,
overwrite refusal, bad delimiter, undecodable input, …), with the reason
on stderr and no traceback.

## Library API

`csvclean.py` is also importable:

```python
from csvclean import CleanOptions, clean_rows, clean_file

rows, stats = clean_rows([[" a ", "1"], ["a", "1"], []])
assert rows == [["a", "1"]]
print(stats.summary())

# Clean a file into a new file; raises ValueError rather than
# overwriting the input or an existing output (unless force=True).
stats = clean_file("in.csv", "out.csv")

# Opt out of individual steps:
stats = clean_file("in.csv", "out.csv",
                   options=CleanOptions(dedupe=False))
```

`clean_stream(source, sink, ...)` cleans between two text streams.

## Notes and limits

- A row of only empty fields (e.g. `,,`) counts as blank and is dropped
  by default; use `--keep-blank` if empty rows are meaningful to you.
- Deduplication is exact-match on the whole row, after trimming. There
  is no fuzzy matching, type coercion, or column reordering.
- The whole file is held in memory; this is a tool for everyday CSVs,
  not multi-gigabyte streams.

## Tests

```console
$ python3 -m unittest discover -s tests -v
```

25 tests cover order-preserving deduplication, blank-row removal,
whitespace trimming, quoted fields (delimiter, quotes, embedded
newlines), line-ending unification, statistics, BOM stripping, and the
overwrite-refusal rules.

## License

MIT — see [LICENSE](LICENSE).

#!/usr/bin/env python3
"""csvclean — a small, dependency-free CSV cleaning CLI.

Cleans a CSV file by, by default:

* trimming leading/trailing whitespace from every field,
* dropping blank rows (empty lines, or rows whose fields are all empty),
* removing duplicate rows while preserving first-occurrence order,
* writing with a single, consistent line ending (LF by default).

The input file is never overwritten. Output goes to stdout unless ``-o``
names a *new* file; writing over an existing file requires ``--force``,
and writing over the input file is refused even with ``--force``.

Cleaning statistics are reported on stderr so stdout stays pipe-clean.

Library use::

    from csvclean import clean_rows, clean_file

    rows, stats = clean_rows([[" a ", "1"], ["a", "1"], []])
    # rows == [["a", "1"]]

    stats = clean_file("in.csv", "out.csv")

Only the Python standard library is used. Requires Python 3.9+.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, TextIO, Tuple, Union

__version__ = "0.1.0"

__all__ = [
    "CleanOptions",
    "CleanStats",
    "clean_rows",
    "clean_stream",
    "clean_file",
    "main",
    "__version__",
]

PathLike = Union[str, Path]


@dataclass(frozen=True)
class CleanOptions:
    """Switches controlling what :func:`clean_rows` does."""

    dedupe: bool = True
    drop_blank: bool = True
    trim: bool = True


@dataclass
class CleanStats:
    """Counts describing one cleaning run."""

    rows_read: int = 0
    rows_written: int = 0
    blank_rows_removed: int = 0
    duplicate_rows_removed: int = 0
    cells_trimmed: int = 0

    def as_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        return (
            f"rows read: {self.rows_read}, "
            f"rows written: {self.rows_written}, "
            f"blank rows removed: {self.blank_rows_removed}, "
            f"duplicate rows removed: {self.duplicate_rows_removed}, "
            f"cells trimmed: {self.cells_trimmed}"
        )


def _is_blank(row: Sequence[str]) -> bool:
    return len(row) == 0 or all(field == "" for field in row)


def clean_rows(
    rows: Iterable[Sequence[str]],
    options: Optional[CleanOptions] = None,
) -> Tuple[List[List[str]], CleanStats]:
    """Clean an iterable of rows, returning ``(cleaned_rows, stats)``.

    Order of operations per row: trim fields, drop the row if it is then
    blank, then drop it if an identical row was already kept. Deduplication
    therefore compares trimmed values, and the first occurrence wins, so
    the relative order of surviving rows matches the input.

    A row counts as blank when it has no fields or every field is empty
    (after trimming, when trimming is enabled; a row of only spaces is
    blank either way because its fields are whitespace-only — see below).
    """
    opts = options or CleanOptions()
    stats = CleanStats()
    cleaned: List[List[str]] = []
    seen = set()

    for raw in rows:
        stats.rows_read += 1
        row = list(raw)

        if opts.trim:
            trimmed = [field.strip() for field in row]
            stats.cells_trimmed += sum(
                1 for before, after in zip(row, trimmed) if before != after
            )
            row = trimmed

        # A whitespace-only row is blank even when trimming is off;
        # otherwise "--no-trim" would keep invisible junk rows.
        if opts.drop_blank and (
            _is_blank(row) or all(field.strip() == "" for field in row)
        ):
            stats.blank_rows_removed += 1
            continue

        if opts.dedupe:
            key = tuple(row)
            if key in seen:
                stats.duplicate_rows_removed += 1
                continue
            seen.add(key)

        cleaned.append(row)

    stats.rows_written = len(cleaned)
    return cleaned, stats


def clean_stream(
    source: TextIO,
    sink: TextIO,
    *,
    options: Optional[CleanOptions] = None,
    delimiter: str = ",",
    lineterminator: str = "\n",
) -> CleanStats:
    """Clean CSV read from ``source`` and write it to ``sink``.

    Quoted fields (including fields containing the delimiter, quotes, or
    embedded newlines) are parsed and re-emitted with the standard
    :mod:`csv` module using minimal quoting.
    """
    if len(delimiter) != 1:
        raise ValueError("delimiter must be a single character")
    reader = csv.reader(source, delimiter=delimiter)
    rows, stats = clean_rows(reader, options)
    writer = csv.writer(
        sink,
        delimiter=delimiter,
        lineterminator=lineterminator,
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writerows(rows)
    return stats


def clean_file(
    input_path: PathLike,
    output_path: Optional[PathLike] = None,
    *,
    options: Optional[CleanOptions] = None,
    delimiter: str = ",",
    encoding: str = "utf-8-sig",
    output_encoding: str = "utf-8",
    lineterminator: str = "\n",
    force: bool = False,
) -> CleanStats:
    """Clean ``input_path`` into ``output_path`` (or stdout if omitted).

    The input is read as ``encoding`` (``utf-8-sig`` by default, so a BOM
    is stripped) and written as ``output_encoding``.

    Raises:
        ValueError: if ``output_path`` is the input file, or already
            exists and ``force`` is false.
        OSError: if the input cannot be read or the output cannot be
            written.
    """
    src = Path(input_path)

    if output_path is None:
        with src.open("r", encoding=encoding, newline="") as handle:
            return clean_stream(
                handle,
                sys.stdout,
                options=options,
                delimiter=delimiter,
                lineterminator=lineterminator,
            )

    dst = Path(output_path)
    # resolve() without strict=True also normalises symlinks/relative
    # spellings of the same file, so "in.csv" vs "./in.csv" is caught.
    if dst.resolve() == src.resolve():
        raise ValueError(f"refusing to overwrite the input file: {src}")
    if dst.exists() and not force:
        raise ValueError(
            f"output file already exists (use --force to overwrite): {dst}"
        )

    # Read fully before opening the destination, so a read error can
    # never leave a truncated output file behind.
    with src.open("r", encoding=encoding, newline="") as handle:
        text = handle.read()

    buffer = io.StringIO()
    stats = clean_stream(
        io.StringIO(text, newline=""),
        buffer,
        options=options,
        delimiter=delimiter,
        lineterminator=lineterminator,
    )
    dst.write_text(buffer.getvalue(), encoding=output_encoding, newline="")
    return stats


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="csvclean",
        description=(
            "Clean a CSV file: trim field whitespace, drop blank rows, "
            "remove duplicate rows (first occurrence kept), and unify "
            "line endings. The input file is never overwritten."
        ),
    )
    parser.add_argument(
        "input",
        help="input CSV file, or '-' to read from stdin",
    )
    parser.add_argument(
        "-o",
        "--output",
        metavar="FILE",
        help="write to FILE instead of stdout (must not be the input; "
        "an existing file needs --force)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="allow overwriting an existing output file "
        "(the input file is still never overwritten)",
    )
    parser.add_argument(
        "--no-dedupe",
        dest="dedupe",
        action="store_false",
        help="keep duplicate rows",
    )
    parser.add_argument(
        "--keep-blank",
        dest="drop_blank",
        action="store_false",
        help="keep blank rows",
    )
    parser.add_argument(
        "--no-trim",
        dest="trim",
        action="store_false",
        help="do not trim whitespace around fields",
    )
    parser.add_argument(
        "--delimiter",
        default=",",
        metavar="CHAR",
        help="field delimiter, a single character (default: ',')",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8-sig",
        help="input encoding (default: utf-8-sig, which strips a BOM)",
    )
    parser.add_argument(
        "--newline",
        choices=("lf", "crlf"),
        default="lf",
        help="output line ending (default: lf)",
    )
    parser.add_argument(
        "--stats-json",
        action="store_true",
        help="report statistics as JSON on stderr instead of plain text",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="do not report statistics",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point. Returns a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if len(args.delimiter) != 1:
        parser.error("--delimiter must be a single character")

    options = CleanOptions(
        dedupe=args.dedupe,
        drop_blank=args.drop_blank,
        trim=args.trim,
    )
    lineterminator = "\r\n" if args.newline == "crlf" else "\n"

    try:
        if args.input == "-":
            if args.output is None:
                stats = clean_stream(
                    sys.stdin,
                    sys.stdout,
                    options=options,
                    delimiter=args.delimiter,
                    lineterminator=lineterminator,
                )
            else:
                dst = Path(args.output)
                if dst.exists() and not args.force:
                    raise ValueError(
                        "output file already exists "
                        f"(use --force to overwrite): {dst}"
                    )
                buffer = io.StringIO()
                stats = clean_stream(
                    sys.stdin,
                    buffer,
                    options=options,
                    delimiter=args.delimiter,
                    lineterminator=lineterminator,
                )
                dst.write_text(buffer.getvalue(), encoding="utf-8", newline="")
        else:
            stats = clean_file(
                args.input,
                args.output,
                options=options,
                delimiter=args.delimiter,
                encoding=args.encoding,
                lineterminator=lineterminator,
                force=args.force,
            )
    except (OSError, ValueError, UnicodeDecodeError, csv.Error) as exc:
        print(f"csvclean: error: {exc}", file=sys.stderr)
        return 2

    if not args.quiet:
        if args.stats_json:
            print(json.dumps(stats.as_dict()), file=sys.stderr)
        else:
            print(f"csvclean: {stats.summary()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

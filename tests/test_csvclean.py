"""Tests for csvclean. Run from the project root:

    python -m unittest discover -s tests -v
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import csvclean
from csvclean import CleanOptions, clean_file, clean_rows, clean_stream, main


class CleanRowsTests(unittest.TestCase):
    def test_dedupe_preserves_first_occurrence_order(self):
        rows = [["b", "2"], ["a", "1"], ["b", "2"], ["c", "3"], ["a", "1"]]
        cleaned, stats = clean_rows(rows)
        self.assertEqual(cleaned, [["b", "2"], ["a", "1"], ["c", "3"]])
        self.assertEqual(stats.duplicate_rows_removed, 2)
        self.assertEqual(stats.rows_read, 5)
        self.assertEqual(stats.rows_written, 3)

    def test_dedupe_compares_after_trimming(self):
        cleaned, stats = clean_rows([[" a ", "1"], ["a", "1"]])
        self.assertEqual(cleaned, [["a", "1"]])
        self.assertEqual(stats.duplicate_rows_removed, 1)

    def test_no_dedupe_keeps_duplicates(self):
        cleaned, stats = clean_rows(
            [["a"], ["a"]], CleanOptions(dedupe=False)
        )
        self.assertEqual(cleaned, [["a"], ["a"]])
        self.assertEqual(stats.duplicate_rows_removed, 0)

    def test_blank_rows_removed(self):
        rows = [["a", "1"], [], ["", ""], ["   ", "\t"], ["b", "2"]]
        cleaned, stats = clean_rows(rows)
        self.assertEqual(cleaned, [["a", "1"], ["b", "2"]])
        self.assertEqual(stats.blank_rows_removed, 3)

    def test_keep_blank_rows(self):
        cleaned, stats = clean_rows(
            [["a"], [], ["b"]], CleanOptions(drop_blank=False)
        )
        self.assertEqual(cleaned, [["a"], [], ["b"]])
        self.assertEqual(stats.blank_rows_removed, 0)

    def test_whitespace_trimmed_and_counted(self):
        cleaned, stats = clean_rows([["  alice ", "\t30 "], ["bob", "25"]])
        self.assertEqual(cleaned, [["alice", "30"], ["bob", "25"]])
        self.assertEqual(stats.cells_trimmed, 2)

    def test_no_trim_leaves_fields_alone(self):
        cleaned, stats = clean_rows(
            [["  alice ", "30"]], CleanOptions(trim=False)
        )
        self.assertEqual(cleaned, [["  alice ", "30"]])
        self.assertEqual(stats.cells_trimmed, 0)

    def test_inner_whitespace_is_preserved(self):
        cleaned, _ = clean_rows([["  hello   world  "]])
        self.assertEqual(cleaned, [["hello   world"]])

    def test_stats_on_empty_input(self):
        cleaned, stats = clean_rows([])
        self.assertEqual(cleaned, [])
        self.assertEqual(stats.as_dict(), {
            "rows_read": 0,
            "rows_written": 0,
            "blank_rows_removed": 0,
            "duplicate_rows_removed": 0,
            "cells_trimmed": 0,
        })


class CleanStreamTests(unittest.TestCase):
    def clean(self, text, **kwargs):
        sink = io.StringIO()
        stats = clean_stream(io.StringIO(text, newline=""), sink, **kwargs)
        return sink.getvalue(), stats

    def test_quoted_fields_survive(self):
        text = 'name,note\n"Smith, Ann","said ""hi"""\n"Smith, Ann","said ""hi"""\n'
        output, stats = self.clean(text)
        self.assertEqual(output, 'name,note\n"Smith, Ann","said ""hi"""\n')
        self.assertEqual(stats.duplicate_rows_removed, 1)

    def test_quoted_field_with_embedded_newline(self):
        text = 'a,b\n"line1\nline2",x\n'
        output, stats = self.clean(text)
        self.assertEqual(output, 'a,b\n"line1\nline2",x\n')
        self.assertEqual(stats.rows_written, 2)

    def test_mixed_line_endings_unified_to_lf(self):
        output, _ = self.clean("a,b\r\nc,d\re,f\n")
        self.assertEqual(output, "a,b\nc,d\ne,f\n")
        self.assertNotIn("\r", output)

    def test_crlf_output_on_request(self):
        output, _ = self.clean("a,b\nc,d\n", lineterminator="\r\n")
        self.assertEqual(output, "a,b\r\nc,d\r\n")

    def test_blank_lines_in_text_removed(self):
        output, stats = self.clean("a,b\n\n,,\nc,d\n\n")
        self.assertEqual(output, "a,b\nc,d\n")
        self.assertEqual(stats.blank_rows_removed, 3)

    def test_custom_delimiter(self):
        output, _ = self.clean("a; b \na;b\n", delimiter=";")
        self.assertEqual(output, "a;b\n")

    def test_bad_delimiter_rejected(self):
        with self.assertRaises(ValueError):
            self.clean("a,b\n", delimiter=",,")


class CleanFileAndCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.src = self.dir / "in.csv"
        self.src.write_text(
            "name, age\n alice , 30 \n\nalice,30\nbob,25\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_file_to_new_file(self):
        dst = self.dir / "out.csv"
        stats = clean_file(self.src, dst)
        self.assertEqual(
            dst.read_text(encoding="utf-8"), "name,age\nalice,30\nbob,25\n"
        )
        self.assertEqual(stats.rows_read, 5)
        self.assertEqual(stats.rows_written, 3)
        self.assertEqual(stats.blank_rows_removed, 1)
        self.assertEqual(stats.duplicate_rows_removed, 1)
        self.assertEqual(stats.cells_trimmed, 3)
        # Original untouched.
        self.assertIn(" alice ", self.src.read_text(encoding="utf-8"))

    def test_refuses_to_overwrite_input(self):
        original = self.src.read_text(encoding="utf-8")
        with self.assertRaises(ValueError):
            clean_file(self.src, self.src)
        # Even with force, and even via a different spelling of the path.
        with self.assertRaises(ValueError):
            clean_file(self.src, self.dir / "." / "in.csv", force=True)
        self.assertEqual(self.src.read_text(encoding="utf-8"), original)

    def test_refuses_existing_output_without_force(self):
        dst = self.dir / "out.csv"
        dst.write_text("previous\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            clean_file(self.src, dst)
        self.assertEqual(dst.read_text(encoding="utf-8"), "previous\n")
        clean_file(self.src, dst, force=True)
        self.assertIn("alice,30", dst.read_text(encoding="utf-8"))

    def test_bom_is_stripped(self):
        bom_src = self.dir / "bom.csv"
        bom_src.write_bytes(b"\xef\xbb\xbfname,age\nalice,30\n")
        dst = self.dir / "bom-out.csv"
        clean_file(bom_src, dst)
        self.assertEqual(
            dst.read_text(encoding="utf-8"), "name,age\nalice,30\n"
        )

    def test_cli_stdout_and_stats_on_stderr(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([str(self.src)])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "name,age\nalice,30\nbob,25\n")
        self.assertIn("rows read: 5", err.getvalue())
        self.assertIn("duplicate rows removed: 1", err.getvalue())

    def test_cli_stats_json(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([str(self.src), "--stats-json"])
        self.assertEqual(code, 0)
        stats = json.loads(err.getvalue())
        self.assertEqual(stats["rows_written"], 3)
        self.assertEqual(stats["blank_rows_removed"], 1)

    def test_cli_refuses_overwrite_and_reports_error(self):
        original = self.src.read_text(encoding="utf-8")
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = main([str(self.src), "-o", str(self.src), "--force"])
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite", err.getvalue())
        self.assertEqual(self.src.read_text(encoding="utf-8"), original)

    def test_cli_missing_input_is_clean_error(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = main([str(self.dir / "nope.csv")])
        self.assertEqual(code, 2)
        self.assertIn("error", err.getvalue())

    def test_cli_flags(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = main(
                [str(self.src), "--no-dedupe", "--keep-blank", "--no-trim", "-q"]
            )
        self.assertEqual(code, 0)
        self.assertEqual(
            out.getvalue(),
            "name, age\n alice , 30 \n\nalice,30\nbob,25\n",
        )


if __name__ == "__main__":
    unittest.main()

import csv
import json
from pathlib import Path
import tempfile
import unittest

from batchlanding.profiles import ProfileError, profile_files


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "private-anchor"
        self.root.mkdir()

    def put(self, name, rows, *, dialect=",", bom=False):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
            csv.writer(f, delimiter=dialect, lineterminator="\r\n").writerows(rows)
        return p

    def raw(self, name, content):
        p = self.root / name
        p.write_bytes(content)
        return p

    def check_error(self, paths, code, **kw):
        with self.assertRaises(ProfileError) as ctx:
            profile_files(paths, root=self.root, **kw)
        error = ctx.exception
        self.assertEqual(error.code, code, error)
        self.assertNotIn(str(self.root), str(error))
        return error

    def test_twelve_source_profile_is_stable_for_reversed_generator_and_mixed_layouts(self):
        paths = []
        for i in range(12):
            if i == 7:
                rows = [["when", "id", "extra"], ["2024-02-29", "0007", "private value: 7"]]
            else:
                rows = [["id", "note", "when"], [str(i), f"secret number {i}\nsecond line", "2024-02-29"]]
            paths.append(self.put(f"sources/{i:02}.csv", rows, bom=i % 2 == 0))
        a = profile_files((p for p in reversed(paths)), root=self.root)
        b = profile_files([p.relative_to(self.root) for p in paths], root=self.root)
        self.assertEqual(a, b)
        self.assertEqual(a["baseline"], "sources/00.csv")
        self.assertEqual(len(a["sources"]), 12)
        self.assertEqual(sum(s["rows"] for s in a["sources"]), 12)
        self.assertEqual([s["source"] for s in a["sources"]], [f"sources/{i:02}.csv" for i in range(12)])
        drift = a["sources"][7]["drift"]
        self.assertEqual(drift["added"], ["extra"])
        self.assertEqual(drift["missing"], ["note"])
        self.assertTrue(drift["reordered"])
        self.assertEqual(drift["new_leading_zero_risk"], ["id"])
        self.assertEqual(drift["kind_changes"], [])
        serial = json.dumps(a)
        for value in ["private value:", "secret number", "second line", "2024-02-29", "0007", str(self.root)]:
            self.assertNotIn(value, serial)

    def test_strict_dates_signed_digits_zero_and_whitespace_are_distinct(self):
        values = ["", " ", "00", "-001", "+03", "0", "+0", "-45", "００", " 7", "3.0",
                  "2024-02-29", "2023-02-29", "2024-2-3", "20240229", "0000-01-01", "2024-W01-1"]
        p = self.put("strict.csv", [["value"], *[[v] for v in values]])
        source = profile_files([p])["sources"][0]
        self.assertEqual(source["rows"], len(values))
        self.assertEqual(source["columns"]["value"], {
            "nonempty": 16, "empty": 1, "integer": 7, "iso_date": 1,
            "leading_zero": 3, "whitespace_only": 1, "other": 8,
        })
        self.assertEqual(source["drift"]["mixed_kinds"], ["value"])
        self.assertEqual(source["source"], "strict.csv")

    def test_explicit_semicolon_preserves_quoted_newlines_and_does_not_guess(self):
        p = self.put("semi.csv", [["id", "note"], ["0001", 'literal; and "quoted"\ncontinuation']],
                     dialect=";", bom=True)
        s = profile_files([p], dialect="semicolon")["sources"][0]
        self.assertEqual((s["header"], s["rows"]), (["id", "note"], 1))
        comma = self.raw("no-guess.csv", b"id;note\n0001;plain\n")
        self.assertEqual(profile_files([comma])["sources"][0]["header"], ["id;note"])
        self.check_error([p], "unsupported_dialect", dialect="auto")

    def test_reordering_considers_only_shared_columns_and_exposes_kind_changes(self):
        a = self.put("a.csv", [["keep", "gone", "same"], ["1", "", "2024-01-01"]])
        b = self.put("b.csv", [["add", "keep", "same"], ["z", "zzz", ""]])
        d = profile_files([b, a])["sources"][1]["drift"]
        self.assertFalse(d["reordered"])
        self.assertEqual(d["kind_changes"], [
            {"column": "keep", "baseline": ["integer"], "current": ["other"]},
            {"column": "same", "baseline": ["iso_date"], "current": []},
        ])

    def test_empty_file_header_only_and_blank_record(self):
        self.check_error([self.raw("empty.csv", b"")], "empty_file")
        self.check_error([self.raw("bom.csv", b"\xef\xbb\xbf")], "empty_file")
        s = profile_files([self.put("header.csv", [["id", "note"]])])["sources"][0]
        self.assertEqual(s["rows"], 0)
        self.assertEqual(sum(s["columns"]["id"].values()), 0)
        e = self.check_error([self.raw("blank-row.csv", b"id,note\n\n")], "row_width")
        self.assertEqual((e.record, e.line, e.expected, e.actual), (1, 2, 2, 0))

    def test_duplicate_blank_nonprintable_and_case_sensitive_headers(self):
        for i, (header, code) in enumerate([
            (["id", "id"], "duplicate_header"), (["id", ""], "blank_header"),
            (["id", "  "], "blank_header"), (["x\ny"], "nonprintable_header"),
        ]):
            with self.subTest(header=header):
                err = self.check_error([self.put(f"head{i}.csv", [header])], code)
                self.assertEqual(err.record, 0)
        self.assertEqual(profile_files([self.put("case.csv", [["id", "ID"]])])["sources"][0]["header"], ["id", "ID"])

    def test_csv_syntax_distinct_from_record_width_and_reports_logical_vs_physical(self):
        narrow = self.raw("short.csv", b'id,note\r\n1,"alpha\r\nbeta"\r\nprivate-value\r\n')
        err = self.check_error([narrow], "row_width")
        self.assertEqual((err.record, err.line, err.expected, err.actual), (2, 4, 2, 1))
        self.assertNotIn("private-value", str(err))
        broken = self.raw("broken.csv", b'id,note\n1,"open\nprivate-value')
        err = self.check_error([broken], "csv_syntax")
        self.assertEqual((err.record, err.line), (1, 3))
        self.assertNotIn("private-value", str(err))
        self.assertIsNone(err.__context__)
        # Strict csv.reader rejects junk between a closing quote and delimiter.
        self.check_error([self.raw("junk.csv", b'id,note\n1,"z"junk\n')], "csv_syntax")

    def test_invalid_encoding_and_io_have_separate_sanitized_diagnostics(self):
        err = self.check_error([self.raw("encoding.csv", b"id\nsecret\xff\n")], "invalid_utf8")
        self.assertEqual(err.to_dict(), {"code": "invalid_utf8", "source": "encoding.csv"})
        self.assertIsNone(err.__context__)
        err = self.check_error(["missing.csv"], "read_error")
        self.assertEqual(err.to_dict(), {"code": "read_error", "source": "missing.csv"})
        self.assertIsNone(err.__context__)

    def test_duplicate_inputs_and_root_escape_are_rejected_without_absolute_paths(self):
        p = self.put("child/one.csv", [["id"]])
        self.check_error(["child/one.csv", p], "duplicate_source")
        self.check_error([self.root.parent / "outside.csv"], "outside_root")
        self.check_error(["../outside.csv"], "outside_root")
        self.check_error([], "no_sources")
        self.check_error(str(p), "invalid_paths")

    def test_reports_not_associated_with_consumer_changed_cwd_if_root_given(self):
        p = self.put("nested/sample.csv", [["id"], ["a"]])
        a = profile_files(["nested/sample.csv"], root=self.root)
        b = profile_files([p], root=self.root)
        self.assertEqual(a, b)
        self.assertEqual(a["sources"][0]["source"], "nested/sample.csv")


if __name__ == "__main__":
    unittest.main()

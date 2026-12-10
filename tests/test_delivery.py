import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import duckdb

from batchlanding.contracts import HeaderError
from batchlanding.delivery import DeliveryError, deliver, verify
from batchlanding.fixtures import make_fixture


SPEC={"id_column":"account_id","columns":[{"name":"account_id","type":"text","nullable":False},{"name":"units","type":"integer","nullable":False},{"name":"observed_on","type":"date_iso"},{"name":"note","type":"text"}]}


class DeliveryTests(unittest.TestCase):
    def test_parquet_and_quarantine_reconcile_with_independent_expectations(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/"source";make_fixture(src)
            stored=root/"delivered";receipt=deliver(src,stored,SPEC)
            self.assertEqual(receipt["totals"],{"input":1200,"accepted":1198,"rejected":2})
            self.assertEqual(verify(stored),receipt)
            with duckdb.connect() as db:
                row=db.execute("SELECT count(*), count(DISTINCT account_id), sum(units), count(*) FILTER(WHERE observed_on IS NULL), count(*) FILTER(WHERE length(account_id)=8 AND account_id LIKE '0%') FROM read_parquet(?)",[str(stored/"data.parquet")]).fetchone()
            self.assertEqual(row,(1198,1198,68162,158,1198))
            rejects=[json.loads(x) for x in (stored/"rejects.jsonl").read_text().splitlines()]
            self.assertEqual([(r["source"],r["record"]) for r in rejects],[("batch-04.csv",37),("batch-09.csv",14)])
            self.assertNotIn("pending",(stored/"rejects.jsonl").read_text())
            with self.assertRaises(FileExistsError):deliver(src,stored,SPEC)
            (stored/"rejects.jsonl").write_text("",encoding="utf-8")
            with self.assertRaises(DeliveryError):verify(stored)

    def test_structural_defects_block_before_publication(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for variant in ("malformed_csv","mismatched_header","duplicate_header"):
                with self.subTest(variant=variant):
                    src=root/variant;dest=root/("out-"+variant);make_fixture(src,variant=variant)
                    with self.assertRaises((DeliveryError,HeaderError,csv.Error)):deliver(src,dest,SPEC)
                    self.assertFalse(dest.exists())

    def test_output_inside_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/"src";make_fixture(src)
            with self.assertRaises(DeliveryError):deliver(src,src/"data",SPEC)


class ReceiptValidationTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        src = self.root / "input"
        src.mkdir()
        (src / "one.csv").write_text("account_id,units,observed_on,note\n01,bad,,secret\n02,4,,ok\n")
        self.out = self.root / "delivery"
        self.receipt = deliver(src, self.out, SPEC)
        self.record = self.out / "receipt.json"

    def assert_safe_failure(self, code):
        with self.assertRaises(DeliveryError) as ctx:
            verify(self.out)
        self.assertEqual(ctx.exception.code, code)
        self.assertNotIn("PRIVATE", str(ctx.exception))
        self.assertNotIn(str(self.root), str(ctx.exception))

    def restamp(self, filename, after):
        path = self.out / filename
        path.write_bytes(after)
        self.receipt["artifacts"][filename] = hashlib.sha256(after).hexdigest()
        self.record.write_text(json.dumps(self.receipt))

    def test_malformed_objects_and_noninteger_totals_are_not_valid(self):
        backup = json.dumps(self.receipt)
        for raw in ("PRIVATE-BROKEN", "null", "[]", "{}", '{"protocol": "x", "protocol": "y"}'):
            self.record.write_text(raw)
            self.assert_safe_failure("invalid_receipt")
        for bad in (-1, True, 0.5, "0", 2**80):
            for make in (lambda r: r["totals"], lambda r: r["by_source"]["one.csv"]):
                r = json.loads(backup)
                make(r)["rejected"] = bad
                self.record.write_text(json.dumps(r))
                self.assert_safe_failure("invalid_receipt")

    def test_rejects_must_have_known_field_reason_and_logical_record(self):
        row = {"source": "one.csv", "record": 1, "issues": [{"field": "units", "reason":"invalid_integer"}]}
        for invalid in (None, {}, {**row, "record": 0}, {**row, "record": 3}, {**row, "record": True},
                        {**row, "source": "PRIVATE.csv"}, {**row, "issues":[]},
                        {**row, "issues":[{"field":"units","reason":"unknown"}]},
                        {**row, "issues":[{"field":"PRIVATE","reason":"required"}]},
                        {**row, "issues":[{"field":"note","reason":"invalid_integer"}]},
                        {**row, "raw":"PRIVATE"}):
            self.restamp("rejects.jsonl", json.dumps(invalid).encode() + b"\n")
            self.assert_safe_failure("invalid_reject")
        repeated = (json.dumps(row) + "\n") * 2
        self.restamp("rejects.jsonl", repeated.encode())
        self.assert_safe_failure("invalid_reject")

    def test_corrupt_restamped_parquet_fails_without_a_duckdb_trace(self):
        self.restamp("data.parquet", b"PRIVATE non-parquet files are not readable")
        self.assert_safe_failure("invalid_parquet")

    def test_parquet_schema_must_match_the_contract_and_provenance(self):
        # Artifact digests and row counts alone do not validate the handoff's
        # schema. Every case below is readable Parquet with one accepted row.
        columns = [
            "'one.csv'::VARCHAR AS __batch_source",
            "2::BIGINT AS __batch_row",
            "'02'::VARCHAR AS account_id",
            "4::BIGINT AS units",
            "NULL::DATE AS observed_on",
            "'ok'::VARCHAR AS note",
        ]
        cases = {
            "missing contract field": columns[:-1],
            "missing record locator": columns[:1] + columns[2:],
            "wrong field type": columns[:3] + ["'4'::VARCHAR AS units"] + columns[4:],
            "wrong record type": columns[:1] + ["'2'::VARCHAR AS __batch_row"] + columns[2:],
            "unexpected field": columns + ["'PRIVATE'::VARCHAR AS extra"],
            "reordered fields": columns[:2] + list(reversed(columns[2:])),
        }
        for label, selection in cases.items():
            with self.subTest(case=label):
                replacement = self.root / "replacement.parquet"
                with duckdb.connect() as db:
                    db.execute("COPY (SELECT " + ", ".join(selection) + ") TO ? (FORMAT PARQUET)",
                               [str(replacement)])
                self.restamp("data.parquet", replacement.read_bytes())
                replacement.unlink()
                self.assert_safe_failure("invalid_parquet")

    def test_missing_artifacts_and_damaged_json_are_safe(self):
        (self.out / "data.parquet").unlink()
        self.assert_safe_failure("missing_artifact")
        self.restamp("data.parquet", b"invalid")
        (self.out / "contract.json").write_text("PRIVATE_BAD")
        self.assert_safe_failure("artifact_changed")


if __name__=="__main__":unittest.main()

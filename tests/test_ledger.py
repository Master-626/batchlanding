"""Integration tests over real CSV files, SQLite history and DuckDB Parquet."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import duckdb

from batchlanding import delivery
from batchlanding.ledger import Ledger, LedgerError, _exclusive


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.l = Ledger(self.base / "local")
        self.src = self.l.inbox / "april"
        self.src.mkdir()
        (self.src / "orders.csv").write_text(
            "store_id,units,note\n00031,12,bay east\n00032,16,bay west\n", encoding="utf-8")

    def approve(self, drop="april", *, dialect="comma"):
        r = self.l.inspect(drop, dialect)
        return self.l.approve(drop, r["suggestion"], r["fingerprint"], dialect)

    def assert_code(self, code, fn, *args):
        with self.assertRaises(LedgerError) as ctx:
            fn(*args)
        self.assertEqual(ctx.exception.code, code, ctx.exception.to_dict())
        return ctx.exception

    def child(self, body, *args):
        return subprocess.run([sys.executable, "-c", body, str(self.l.root), *args],
                              capture_output=True, text=True, timeout=40)

    def test_import_copy_only_flat_regular_csv_and_no_overwrite(self):
        (self.src / "not-csv.txt").write_text("do not ship")
        (self.src / "nested").mkdir()
        (self.src / "nested" / "rows.csv").write_text("unrelated")
        self.assertEqual(self.l.import_drop("copy", self.src), "copy")
        self.assertEqual([f.name for f in (self.l.inbox / "copy").iterdir()], ["orders.csv"])
        self.assertEqual(self.l.inspect("april")["fingerprint"], self.l.inspect("copy")["fingerprint"])
        self.assert_code("drop_exists", self.l.import_drop, "COPY", self.src)
        for invalid in ("../unsafe", "folder/name", "CON", "test.", "", "bad name"):
            self.assert_code("invalid_drop", self.l.demo, invalid)
        self.assert_code("drop_not_found", self.l.inspect, "APRIL")
        self.assertEqual(self.l.drops(), ["april", "copy"])
        self.assertFalse(list(self.l.work.iterdir()))

    def test_contract_is_immutable_and_rechecked_before_approval_and_own_drop_replay(self):
        before = self.l.inspect("april")
        v = self.approve()
        self.assertEqual(v["id"], "v0001")
        (self.src / "orders.csv").write_text("note,store_id,units\nprivate,00031,14\n")
        self.assert_code("stale_review", self.l.approve, "april", before["suggestion"], before["fingerprint"])
        stale = self.l.run("april", v["id"])
        self.assertEqual(stale["error"]["code"], "stale_review")
        self.assertFalse((self.l.deliveries / stale["id"]).exists())
        w = self.approve()
        self.assertEqual(w["id"], "v0002")
        self.assertTrue(self.l.diff(v["id"], w["id"])["reordered"])
        self.assertNotEqual(v["sha256"], w["sha256"])
        self.assertEqual(self.l.contract(v["id"]), v)
        self.assertEqual(self.l.run("april", w["id"])["totals"]["accepted"], 1)

    def test_approval_binds_every_header_and_enforces_storage_constraints(self):
        (self.src / "extra.csv").write_text("store_id,extra\nprivate,secret\n")
        review = self.l.inspect("april")
        self.assert_code("header_mismatch", self.l.approve, "april", review["suggestion"], review["fingerprint"])
        self.assertEqual(self.l.contracts(), [])
        (self.src / "extra.csv").unlink()
        (self.src / "orders.csv").write_text("id,__batch_row\n01,x\n")
        review = self.l.inspect("april")
        self.assert_code("reserved_column", self.l.approve, "april", review["suggestion"], review["fingerprint"])

    def test_user_chooses_text_and_nullability_then_compares_versions_and_batches(self):
        (self.src / "orders.csv").write_text("id,qty\n01,2\n02,NOT_A_NUMBER\n")
        review = self.l.inspect("april")
        spec = review["suggestion"]
        spec["columns"][1]["type"] = "integer"
        v = self.l.approve("april", spec, review["fingerprint"])
        b = self.l.run("april", v["id"])
        spec["columns"][1]["type"] = "text"
        w = self.l.approve("april", spec, review["fingerprint"])
        c = self.l.run("april", w["id"])
        d = self.l.diff(v["id"], w["id"])
        self.assertEqual([(x["name"], x["before"]["type"], x["after"]["type"]) for x in d["changed"]],
                         [("qty","integer","text")])
        diff = self.l.compare(b["id"], c["id"])
        self.assertEqual(diff["delta"], {"input": 0, "rejected": -1, "accepted": 1})
        self.assertEqual(diff["by_source"]["orders.csv"]["change"], "unchanged")
        self.assertTrue(diff["by_source"]["orders.csv"]["counts_changed"])
        self.assertTrue(diff["contract_changed"])
        self.assertEqual(self.l.batches(contract_id=v["id"]), [b])
        self.assertEqual(self.l.batches(status="failed"), [])
        self.assertEqual([r["id"] for r in Ledger(self.l.root).batches()], [c["id"], b["id"]])
        self.assertEqual(self.l.rejects(b["id"], limit=1), [{"record":2,"source":"orders.csv",
                                        "issues":[{"field":"qty","reason":"invalid_integer"}]}])
        self.assertEqual(self.l.rejects(b["id"], offset=1), [])
        self.assert_code("invalid_page", self.l.rejects, b["id"], -1)

    def test_explicit_semicolon_and_replay_comparison_for_source_moves(self):
        (self.src / "orders.csv").write_text('id;qty\n01;5\n02;8\n')
        v = self.approve(dialect="semicolon")
        original = self.l.run("april", v["id"])
        self.l.import_drop("may", self.src)
        may = self.l.inbox / "may"
        (may / "orders.csv").rename(may / "new.csv")
        with (may / "new.csv").open("a") as f:
            f.write("03;9\n")
        after = self.l.run("may", v["id"])
        cmp = self.l.compare(original["id"], after["id"])
        self.assertEqual(cmp["by_source"]["new.csv"]["change"], "added")
        self.assertEqual(cmp["by_source"]["orders.csv"]["change"], "removed")
        self.assertEqual(cmp["delta"]["input"], 1)

    def test_reject_source_filter_is_exact_and_precedes_pagination(self):
        (self.src / "orders.csv").write_text("id,qty\n01,PRIVATE_FIRST\n", encoding="utf-8")
        source = "supplier [east].csv"
        (self.src / source).write_text(
            "id,qty\n02,PRIVATE_SECOND\n03,4\n04,PRIVATE_THIRD\n", encoding="utf-8")
        (self.src / "z-last.csv").write_text("id,qty\n05,PRIVATE_LAST\n", encoding="utf-8")
        review = self.l.inspect("april")
        spec = review["suggestion"]
        spec["columns"][1]["type"] = "integer"
        contract = self.l.approve("april", spec, review["fingerprint"])
        batch = self.l.run("april", contract["id"])
        self.assertEqual(batch["status"], "delivered")
        key = batch["id"]
        tickets = self.l.rejects(key)
        self.assertEqual([(r["source"], r["record"]) for r in tickets],
                         [("orders.csv", 1), (source, 1), (source, 3), ("z-last.csv", 1)])
        self.assertEqual(self.l.rejects(key, source=source), tickets[1:3])
        self.assertEqual(self.l.rejects(key, 1, 1, source=source), tickets[2:3])
        self.assertEqual(self.l.rejects(key, 1, 1), tickets[1:2])
        self.assertEqual(self.l.rejects(key, limit=0, source=source), [])
        self.assertEqual(self.l.rejects(key, offset=2, source=source), [])
        for unmatched in ("missing.csv", source.upper(), "supplier *.csv", ""):
            with self.subTest(source=unmatched):
                self.assertEqual(self.l.rejects(key, source=unmatched), [])
        self.assertNotIn("PRIVATE_", json.dumps(self.l.rejects(key, source=source)))

    def test_reject_source_filter_rejects_nontext_api_arguments(self):
        for source in (True, 1, [], {}):
            with self.subTest(source=source), self.assertRaises(LedgerError) as ctx:
                self.l.rejects("b000001", source=source)
            self.assertEqual(ctx.exception.code, "invalid_source")

    def test_standard_demo_parquet_matches_independent_normalized_digest(self):
        drop = self.l.demo("warehouse")
        v = self.approve(drop)
        b = self.l.run(drop, v["id"])
        self.assertEqual(b["status"], "delivered")
        self.assertEqual(self.l.verify(b["id"])["totals"], {"input":1200,"accepted":1198,"rejected":2})
        dbpath = self.l.root / b["delivery"] / "data.parquet"
        with duckdb.connect() as db:
            rows = db.execute("SELECT account_id, units, CAST(observed_on AS VARCHAR), note "
                              "FROM read_parquet(?) ORDER BY account_id", [str(dbpath)]).fetchall()
        from batchlanding.fixtures import make_fixture
        truth = make_fixture(self.base / "independent-truth")
        actual = b"".join((json.dumps(r, ensure_ascii=False, separators=(",",":")) + "\n").encode() for r in rows)
        self.assertEqual(hashlib.sha256(actual).hexdigest(), truth["ground_truth"]["accepted_rows_sha256"])
        for c in b["by_source"].values():
            self.assertEqual(c["input"], c["accepted"] + c["rejected"])
            self.assertRegex(c["input_sha256"], "^[a-f0-9]{64}$")

    def test_three_structural_failures_persist_without_partial_artifacts_and_replay_after_fix(self):
        drop = self.l.demo()
        v = self.approve(drop)
        for variant, code in (("malformed_csv","csv_syntax"), ("mismatched_header","header_mismatch"),
                              ("duplicate_header","header_mismatch")):
            self.l.demo(variant, variant=variant)
            failed = self.l.run(variant, v["id"])
            self.assertEqual(failed["error"]["code"], code)
            self.assertEqual(failed["error"]["source"], "batch-07.csv")
            self.assertEqual(failed["status"], "failed")
            self.assertIsNone(failed["totals"])
            self.assertIsNone(failed["delivery"])
            self.assertFalse((self.l.deliveries / failed["id"]).exists())
            self.assert_code("not_delivered", self.l.verify, failed["id"])
        repaired = self.l.inbox / variant / "batch-07.csv"
        shutil.copyfile(self.l.inbox / drop / repaired.name, repaired)
        retry = self.l.run(variant, v["id"])
        self.assertEqual(retry["totals"]["accepted"], 1198)
        self.assertNotEqual(retry["id"], failed["id"])
        self.assertIsNone(self.l.compare(failed["id"], retry["id"])["delta"])
        self.assertFalse(list(self.l.work.iterdir()))

    def test_delivered_receipt_and_bytes_are_pinned_independently(self):
        v = self.approve()
        b = self.l.run("april", v["id"])
        out = self.l.root / b["delivery"]
        receipt = (out / "receipt.json").read_bytes()
        (out / "receipt.json").write_bytes(receipt + b" ")
        self.assert_code("receipt_changed", self.l.verify, b["id"])
        (out / "receipt.json").write_bytes(receipt)
        (out / "data.parquet").write_bytes(b"corrupt")
        self.assert_code("artifact_changed", self.l.verify, b["id"])
        self.assert_code("artifact_changed", self.l.rejects, b["id"])
        for source in ("orders.csv", "missing.csv"):
            with self.subTest(source=source), self.assertRaises(LedgerError) as ctx:
                self.l.rejects(b["id"], limit=0, source=source)
            self.assertEqual(ctx.exception.code, "artifact_changed")

    def test_no_raw_values_in_failure_or_history_and_rejects(self):
        v = self.approve()
        self.l.import_drop("error", self.src)
        q = self.l.inbox / "error" / "orders.csv"
        q.write_text("store_id,units,note\n00002,PRIVATE_BAD_TYPE,PRIVATE_NOTE\n")
        r = self.l.run("error", v["id"])
        redacted = json.dumps([self.l.rejects(r["id"]), self.l.batches(), self.l.inspect("error"),
                               self.l.contracts(), self.l.verify(r["id"])])
        self.assertNotIn("PRIVATE_", redacted)
        q.write_bytes(b"store_id,units,note\n00002,123,PRIVATE_SECRET\xff\n")
        bad = self.l.run("error", v["id"])
        self.assertEqual(bad["error"]["code"], "invalid_utf8")
        self.assertNotIn("PRIVATE", json.dumps(bad))
        self.assertNotIn(str(self.base), json.dumps(bad))
        self.assertNotIn(b"PRIVATE", self.l.database.read_bytes())

    def test_changed_during_delivery_never_publishes(self):
        v = self.approve()
        original_hashes = delivery.source_hashes
        def change_after_snapshot(source):
            (source / "orders.csv").write_text("store_id,units,note\nnew,1,x\n")
            return original_hashes(source)
        with mock.patch.object(delivery, "source_hashes", change_after_snapshot):
            b = self.l.run("april", v["id"])
        self.assertEqual(b["error"]["code"], "input_changed")
        self.assertEqual(list(self.l.deliveries.iterdir()), [])

    def test_workspaces_with_literal_glob_characters(self):
        # Both directories exist. An unescaped DuckDB path would read the
        # sibling's file instead of the approved delivery.
        for name, n in (("deskA", 2), ("desk[AB]", 3)):
            ledger = Ledger(self.base / name)
            drop = ledger.inbox / "ship"
            drop.mkdir()
            (drop / "x.csv").write_text("id\n" + "0001\n" * n)
            r = ledger.inspect("ship")
            v = ledger.approve("ship", r["suggestion"], r["fingerprint"])
            b = ledger.run("ship", v["id"])
            self.assertEqual(ledger.verify(b["id"])["totals"]["accepted"], n)

    def test_recovery_guards_against_live_writer(self):
        with _exclusive(self.l._lock):
            result = self.child(
                "import sys; from batchlanding.ledger import Ledger, LedgerError; "
                "l=Ledger(sys.argv[1]);\ntry: l.recover()\nexcept LedgerError as e: print(e.code)")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "workspace_busy")
        self.assertEqual(self.l.recover(), [])

    def test_process_death_before_publication_is_recoverable_and_removes_partial_data(self):
        v = self.approve()
        result = self.child("""
import sys, os
from batchlanding.ledger import Ledger
from batchlanding import delivery
def stop(src, stage, *args, **kwargs):
    (stage.parent / 'capturing.csv').write_text('private staging bytes')
    os._exit(73)
delivery.deliver = stop
Ledger(sys.argv[1]).run('april', sys.argv[2])
""", v["id"])
        self.assertEqual(result.returncode, 73, result.stderr)
        old = self.l.batches()[0]
        self.assertEqual(old["status"], "running")
        self.assertEqual(self.l.recover()[0]["error"]["code"], "interrupted")
        self.assertFalse(list(self.l.work.iterdir()))
        self.assertFalse(list(self.l.deliveries.iterdir()))
        self.assertEqual(self.l.run("april", v["id"])["status"], "delivered")

    def test_process_death_after_atomic_rename_adopts_exact_journaled_delivery(self):
        v = self.approve()
        result = self.child("""
import sys, os
from batchlanding.ledger import Ledger
l = Ledger(sys.argv[1])
l._delivered = lambda *args: os._exit(74)
l.run('april', sys.argv[2])
""", v["id"])
        self.assertEqual(result.returncode, 74, result.stderr)
        r = self.l.batches()[0]
        self.assertEqual(r["status"], "running")
        self.assertTrue((self.l.deliveries / r["id"] / "data.parquet").is_file())
        recovered = self.l.recover()[0]
        self.assertEqual(recovered["id"], r["id"])
        self.assertEqual(recovered["status"], "delivered")
        self.assertEqual(self.l.verify(r["id"])["totals"]["input"], 2)
        self.assertEqual(self.l.recover(), [])

    def test_existing_destination_never_adopted_or_overwritten(self):
        v = self.approve()
        unused = self.l.deliveries / "b000001"
        unused.mkdir()
        (unused / "sentinel").write_text("retain")
        r = self.l.run("april", v["id"])
        self.assertEqual(r["error"]["code"], "destination_exists")
        self.assertEqual((unused / "sentinel").read_text(), "retain")
        self.assertIsNone(self.l.batch(r["id"])["delivery"])

    def test_process_death_during_import_does_not_publish_partial_drop(self):
        r = self.child("""
import sys, os
from batchlanding.ledger import Ledger
l = Ledger(sys.argv[1])
def stop(stage):
    stage.mkdir()
    (stage/'partial.csv').write_text('unfinished')
    os._exit(75)
l._new_drop('june', stop)
""")
        self.assertEqual(r.returncode, 75, r.stderr)
        self.assertEqual(self.l.drops(), ["april"])
        self.assertTrue(list(self.l.work.iterdir()))
        self.l.recover()
        self.assertFalse(list(self.l.work.iterdir()))

    def test_recovery_does_not_adopt_valid_but_unjournaled_receipt(self):
        v = self.approve()
        result = self.child("""
import sys, os
from batchlanding.ledger import Ledger
l = Ledger(sys.argv[1])
l._delivered = lambda *args: os._exit(74)
l.run('april', sys.argv[2])
""", v["id"])
        self.assertEqual(result.returncode, 74, result.stderr)
        r = self.l.batches()[0]
        receipt = self.l.deliveries / r["id"] / "receipt.json"
        receipt.write_bytes(receipt.read_bytes() + b" ")
        # Same valid contents; evidence bytes still differ from this attempt.
        self.assertEqual(delivery.verify(receipt.parent)["totals"]["input"], 2)
        failed = self.l.recover()[0]
        self.assertEqual(failed["error"]["code"], "receipt_changed")
        self.assertIsNone(failed["delivery"])
        self.assertTrue(receipt.exists(), "do not destroy unrecognized evidence")

    def test_diff_handles_new_schema_key_and_dialect(self):
        v = self.approve()
        other = self.l.inbox / "may"
        other.mkdir()
        (other / "source.csv").write_text("units;partner_id;note\n2;00031;ok\n")
        w = self.approve("may", dialect="semicolon")
        d = self.l.diff(v["id"], w["id"])
        self.assertEqual(d["added"], ["partner_id"])
        self.assertEqual(d["removed"], ["store_id"])
        self.assertTrue(d["id_changed"])
        self.assertTrue(d["dialect_changed"])
        self.assertFalse(d["reordered"])  # Among shared fields only.

    def test_input_with_no_accepted_rows_and_header_only_file_reconciles(self):
        v = self.approve()
        self.l.import_drop("may", self.src)
        may = self.l.inbox / "may"
        (may / "orders.csv").write_text("store_id,units,note\n01,not-int,x\n02,also-bad,y\n")
        (may / "empty.csv").write_text("units,note,store_id\n")
        b = self.l.run("may", v["id"])
        self.assertEqual(b["status"], "delivered")
        self.assertEqual(self.l.verify(b["id"])["totals"], {"input": 2, "accepted": 0, "rejected": 2})
        self.assertEqual(b["by_source"]["empty.csv"]["input"], 0)
        self.assertEqual(len(self.l.rejects(b["id"])), 2)

    def test_linked_inputs_and_work_dir_are_not_followed(self):
        def directory_link(link, target):
            if os.name == "nt":
                # NTFS directory junctions do not require symlink privileges.
                import _winapi
                _winapi.CreateJunction(str(target), str(link))
            else:
                link.symlink_to(target, target_is_directory=True)
        other = self.base / "external-folder"
        other.mkdir()
        directory_link(self.src / "linked.csv", other)
        self.assert_code("invalid_source", self.l.inspect, "april")
        self.l.work.rmdir()
        directory_link(self.l.work, other)
        self.assert_code("unsafe_path", self.l.demo, "may")
        self.assertFalse(list(other.iterdir()))

if __name__ == "__main__":
    unittest.main()

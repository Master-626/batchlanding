"""Independent round-trip and fail-closed-fixture tests (standard library)."""

import csv
from datetime import date
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from batchlanding.fixtures import make_fixture


class FixturesTest(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def test_round_trip_ground_truth_and_value_types(self):
        dest = self.root / "normal"
        truth = make_fixture(dest)
        accepted, rejects, ids, all_notes = [], [], [], []
        all_empty = []
        orders = set()
        for file in sorted(dest.iterdir()):
            with file.open(encoding="utf-8", newline="") as source:
                reader = csv.DictReader(source, strict=True)
                rows = list(reader)
                self.assertGreater(reader.line_num, 101, "quoted line breaks are real")
            self.assertEqual(len(rows), 100)
            self.assertEqual(set(reader.fieldnames), {"account_id","units","observed_on","note"})
            orders.add(tuple(reader.fieldnames))
            self.assertEqual(reader.fieldnames, truth["per_source"][file.name]["header"])
            if all(not row["observed_on"] for row in rows):
                all_empty.append(file.name)
            good = bad = 0
            for r, row in enumerate(rows,1):
                id_ = row["account_id"]
                self.assertRegex(id_, r"^0[0-9]{7}$")
                ids.append(id_)
                all_notes.append(row["note"])
                for field, convert in (("units", int),("observed_on", date.fromisoformat)):
                    if field=="observed_on" and not row[field]:
                        continue
                    try:
                        convert(row[field])
                    except ValueError:
                        rejects.append(dict(source=file.name,record=r,account_id=id_,field=field,value=row[field]))
                        bad+=1
                        break
                else:
                    good+=1
                    accepted.append([id_,int(row["units"]),row["observed_on"] or None,row["note"]])
            self.assertEqual((good,bad),(truth["per_source"][file.name]["accepted"],
                                         truth["per_source"][file.name]["rejected"]))
        self.assertEqual(sorted(p.name for p in dest.iterdir()), [f"batch-{i:02}.csv" for i in range(1,13)])
        self.assertEqual(ids,[f"{i:08}" for i in range(1,1201)])
        self.assertEqual(all_empty,["batch-01.csv"])
        self.assertGreater(len(orders),1)
        for ch in (",", '"', "\n", "入"):
            self.assertTrue(any(ch in note for note in all_notes))
        self.assertEqual(len(accepted),1198)
        self.assertEqual([(r["source"],r["record"],r["field"]) for r in rejects],
                         [("batch-04.csv",37,"units"),("batch-09.csv",14,"observed_on")])
        self.assertEqual(truth["rejects"],rejects)
        self.assertEqual(truth["totals"],dict(files=12,rows=1200,accepted=1198,rejected=2))
        ground=truth["ground_truth"]
        self.assertEqual(ground["accepted_units_sum"],sum(r[1] for r in accepted))
        self.assertEqual(ground["accepted_null_dates"],sum(r[2] is None for r in accepted))
        normalized=b"".join((json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n").encode()
                            for r in sorted(accepted))
        self.assertEqual(ground["accepted_rows_sha256"],hashlib.sha256(normalized).hexdigest())

    def test_reproducible_bytes(self):
        a,b=self.root/"a",self.root/"b"
        self.assertEqual(make_fixture(a),make_fixture(b))
        self.assertEqual([p.read_bytes() for p in sorted(a.iterdir())],
                         [p.read_bytes() for p in sorted(b.iterdir())])

    def test_structural_variants_change_only_one_source(self):
        clean=self.root/"clean"
        standard=make_fixture(clean)
        for variant in ("malformed_csv","mismatched_header","duplicate_header"):
            with self.subTest(variant=variant):
                dest=self.root/variant
                truth=make_fixture(dest,variant=variant)
                self.assertEqual(truth["fault"],{"source":"batch-07.csv","kind":variant})
                self.assertIsNone(truth["totals"]["accepted"])
                self.assertIsNone(truth["totals"]["rejected"])
                self.assertIsNone(truth["ground_truth"])
                self.assertEqual(standard["files"],truth["files"])
                differences=[f for f in truth["files"] if (dest/f).read_bytes()!=(clean/f).read_bytes()]
                self.assertEqual(differences,["batch-07.csv"])
                with (dest/differences[0]).open(encoding="utf-8",newline="") as source:
                    reader=csv.reader(source,strict=True)
                    hdr=next(reader)
                    if variant=="malformed_csv":
                        for _ in range(99):
                            next(reader)
                        with self.assertRaises(csv.Error):
                            next(reader)
                    else:
                        self.assertEqual(len(list(reader)),100)
                        if variant=="duplicate_header":
                            self.assertLess(len(set(hdr)),len(hdr))
                        else:
                            self.assertEqual(len(set(hdr)),len(hdr))
                            self.assertNotEqual(set(hdr),set(standard["headers"]))

    def test_no_overwrites_and_parent_must_exist(self):
        dest=self.root/"existing"
        dest.mkdir()
        with self.assertRaises(FileExistsError):
            make_fixture(dest)
        (dest/"sentinel").write_bytes(b"unchanged")
        for variant in ("standard","malformed_csv","duplicate_header","mismatched_header"):
            with self.subTest(variant=variant), self.assertRaises(FileExistsError):
                make_fixture(dest,variant=variant)
        self.assertEqual(list(dest.iterdir()),[dest/"sentinel"])
        self.assertEqual((dest/"sentinel").read_bytes(),b"unchanged")
        with self.assertRaises(FileNotFoundError):
            make_fixture(self.root/"missing"/"child")
        with self.assertRaises(ValueError):
            make_fixture(self.root/"unused",variant="bad option")
        self.assertFalse((self.root/"unused").exists())


if __name__=="__main__":
    unittest.main()

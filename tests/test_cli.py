"""CLI tests through the installed module entry point, using isolated desks."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class CLITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.desk = self.base / "desk"

    def call(self, *args, code=0):
        r = subprocess.run([sys.executable, "-m", "batchlanding", "-w", str(self.desk), *map(str,args)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, code, (r.stdout, r.stderr))
        return json.loads(r.stdout) if r.stdout.strip() else r.stderr

    def test_review_refuses_stale_file_and_implicit_confirmation(self):
        self.call("demo", "receiving")
        path = self.base / "review.json"
        self.call("inspect", "receiving", "--save", path)
        self.call("inspect", "receiving", "--save", path, code=2)
        self.call("approve", path, code=2)
        f = self.desk / "inbox" / "receiving" / "batch-01.csv"
        f.write_bytes(f.read_bytes().replace(b"counted", b"updated"))
        self.call("approve", path, "--confirm", code=2)
        self.assertEqual(self.call("contracts"), [])

    def test_json_pipeline_quarantine_and_replay(self):
        self.call("demo","monday")
        review = self.base / "review.json"
        self.call("inspect","monday","--save",review)
        contract = self.call("approve",review,"--confirm")["id"]
        delivered = self.call("run","monday","--contract",contract,"--fail-on-rejects",code=4)
        bid = delivered["id"]
        self.assertEqual(self.call("verify",bid)["totals"], {"input":1200,"accepted":1198,"rejected":2})
        self.assertEqual(self.call("rejects",bid,"--offset",1,"--limit",1)[0]["record"],14)
        self.call("demo","tuesday","--variant","malformed_csv")
        failed = self.call("run","tuesday","--contract",contract,code=3)
        self.assertIsNone(failed["totals"])
        self.assertEqual([r["id"] for r in self.call("batches","--status","failed")],[failed["id"]])
        self.assertEqual(self.call("verify-dir",self.desk/delivered["delivery"])["totals"],delivered["totals"])
        self.assertIsNone(self.call("compare",bid,failed["id"])["delta"])
        self.assertEqual(self.call("recover"),[])

    def test_import_semicolon_and_json_override(self):
        folder = self.base / "supplier"
        folder.mkdir()
        (folder/"east.csv").write_text("id;cnt\n0009;NO_PRIVATE_VALUE\n",encoding="utf8")
        self.call("import","east",folder)
        self.call("import","east",folder,code=2)
        review = self.base/"r.json"
        self.call("inspect","east","--dialect","semicolon","--save",review)
        spec = json.loads(review.read_text(encoding="utf8"))["suggestion"]
        spec["columns"][1]["type"] = "integer"
        path = self.base/"fields.json"
        path.write_text(json.dumps(spec),encoding="utf8")
        v = self.call("approve",review,"--spec",path,"--confirm")
        r = self.call("run","east","--contract",v["id"])
        self.assertEqual(r["totals"],{"input":1,"accepted":0,"rejected":1})
        self.assertNotIn("NO_PRIVATE_VALUE",json.dumps(self.call("rejects",r["id"])))


if __name__ == "__main__":
    unittest.main()

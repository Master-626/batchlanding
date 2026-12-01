"""HTTP integration: actual TCP loopback, exact browser origin, and a real delivery."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from batchlanding.ledger import Ledger
from batchlanding.web import make_server


class TestWeb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "desk"
        self.start_server(self.root)

    def start_server(self, workspace):
        self.srv = make_server(workspace, port=0)
        self.addr = f"127.0.0.1:{self.srv.server_port}"
        self.origin = "http://" + self.addr
        t = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.token = json.loads(self.req("GET", "/api/state")[2])["token"]

    def req(self, method, path, data=None, headers=None):
        client = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=15)
        try:
            client.request(method, path, body=data, headers=headers or {})
            r = client.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            client.close()

    def post(self, op, data):
        return self.req("POST", "/api/"+op, json.dumps(data), {
            "Origin": self.origin, "X-Desk-Token": self.token, "Content-Type": "application/json"})

    def ok(self, op, data):
        status, _, body = self.post(op, data)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def test_only_loopback_bound(self):
        with self.assertRaises(ValueError):
            make_server(self.root / "not-created", "0.0.0.0", 0)
        self.assertFalse((self.root / "not-created").exists())

    def test_packaged_assets_and_privacy_headers(self):
        for name, ctype in (("/", "text/html"), ("/desk.js", "text/javascript"),
                             ("/desk.css", "text/css"), ("/mark.svg", "image/svg+xml")):
            code, h, body = self.req("GET", name)
            self.assertEqual(code, 200)
            self.assertTrue(h["Content-Type"].startswith(ctype))
            self.assertGreater(len(body), 50)
            self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])
            self.assertEqual(h.get("Cache-Control"), "no-store")
            self.assertNotIn("Access-Control-Allow-Origin", h)
        for path in ("/api/ledger.sqlite3", "/inbox/", "/private.csv"):
            self.assertEqual(self.req("GET", path)[0], 404)

    def test_trusted_host_origin_and_token(self):
        self.assertEqual(self.req("GET", "/api/state", headers={"Host":"unrelated.invalid"})[0], 403)
        self.assertEqual(self.req("GET", "/api/state", headers={"Origin":"https://unrelated.invalid"})[0], 403)
        base = {"Origin": self.origin, "X-Desk-Token": self.token, "Content-Type": "application/json"}
        for variation in ({"Origin": "null"}, {"Origin":"https://unrelated.invalid"},
                          {"X-Desk-Token": "not-current"}, {"Sec-Fetch-Site":"cross-site"}):
            self.assertEqual(self.req("POST", "/api/recover", "{}", {**base, **variation})[0],403)
        for key in ("Origin", "X-Desk-Token"):
            self.assertEqual(self.req("POST", "/api/recover", "{}", {k:v for k,v in base.items() if k!=key})[0],403)
        self.assertEqual(self.req("POST", "/api/recover", "{}", {**base, "Content-Type":"text/plain"})[0],415)
        self.assertEqual(self.req("POST", "/api/recover", "?", base)[0],400)
        self.assertEqual(self.ok("recover", {}), [])

    def test_json_limit_early_response_and_full_upload(self):
        h = {"Origin": self.origin, "X-Desk-Token": self.token, "Content-Type": "application/json"}
        limit = 256 * 1024
        # At the boundary the server parses valid JSON; one byte over it must
        # reject even valid JSON without dispatching the action.
        valid = b"{}" + b" " * (limit - 2)
        self.assertEqual(self.req("POST", "/api/recover", valid, h)[0], 200)
        for payload in [valid + b" ", b"x" * 270000, b"x" * 270000]:
            status, _, data = self.req("POST", "/api/recover", payload, h)
            self.assertEqual(status, 413)
            self.assertEqual(json.loads(data)["error"]["code"], "payload_too_large")
        # A client can examine the rejection without sending the body at all:
        # a declared multi-gigabyte upload must not be read or allocated first.
        client = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=3)
        try:
            client.putrequest("POST", "/api/recover")
            for k, v in h.items():
                client.putheader(k, v)
            client.putheader("Content-Length", "9000000000")
            client.endheaders()
            res = client.getresponse()
            self.assertEqual(res.status, 413)
            self.assertEqual(json.loads(res.read())["error"]["code"], "payload_too_large")
        finally:
            client.close()

    def test_ledger_flow_and_verified_artifacts(self):
        p = self.root / "inbox" / "first"
        p.mkdir()
        (p/"supplier.csv").write_text("order_id,units,note\n00017,9,private-cell\n00018,broken,bad-cell\n", encoding="utf-8")
        ins = self.ok("inspect", {"drop":"first","dialect":"comma"})
        self.assertNotIn("private-cell", json.dumps(ins))
        spec = ins["suggestion"]
        spec["columns"][1]["type"] = "integer"
        args = {"drop":"first", "dialect":"comma", "spec":spec, "fingerprint":ins["fingerprint"]}
        self.assertEqual(self.post("approve", {**args,"fingerprint":"old"})[0], 422)
        version = self.ok("approve", args)["id"]
        sent = self.ok("run", {"drop":"first","contract":version})
        self.assertEqual(sent["totals"], {"input":2,"accepted":1,"rejected":1})
        self.assertEqual(sent["status"], "delivered")
        bid = sent["id"]
        self.assertEqual(self.ok("batch", {"id":bid}), sent)
        self.assertEqual(self.ok("contract", {"id":version})["spec"], spec)
        rej = self.ok("rejects", {"id":bid,"offset":0,"limit":25})
        self.assertEqual(rej[0]["record"], 2)
        self.assertNotIn("bad-cell", json.dumps(rej))
        self.assertNotIn("broken", json.dumps(rej))
        r = self.ok("verify", {"id":bid})
        self.assertEqual(r["totals"], sent["totals"])
        status, hdr, buf = self.post("download", {"id":bid,"artifact":"data.parquet"})
        self.assertEqual(status, 200)
        self.assertTrue(buf.startswith(b"PAR1"))
        self.assertEqual(hdr["Content-Disposition"], 'attachment; filename="data.parquet"')
        self.assertEqual(self.post("download", {"id":bid,"artifact":"ledger.sqlite3"})[0],400)
        self.assertEqual(self.ok("compare", {"left":bid,"right":bid})["delta"]["accepted"],0)
        self.assertEqual(self.ok("diff", {"left":version,"right":version})["changed"],[])
        state = json.loads(self.req("GET", "/api/state")[2])
        self.assertNotIn("by_source",state["batches"][0])
        self.assertEqual(state["batches"][0]["id"],bid)
        (self.root/sent["delivery"]/"data.parquet").write_bytes(b"bad")
        self.assertEqual(self.post("download", {"id":bid,"artifact":"data.parquet"})[0],422)

    def test_download_through_aliased_workspace_uses_verified_batch_location(self):
        # Exercised on every OS, including volumes without 8.3 short names:
        # two spellings of an existing parent denote the same directory.
        parent = Path(self.tmp.name) / "Receiving desk with spaces"
        marker = parent / "existing"
        marker.mkdir(parents=True)
        alias = marker / ".." / "new-desk"
        self.start_server(alias)
        real = parent / "new-desk"
        self.assertTrue(alias.samefile(real))
        src = real / "inbox" / "sample"
        src.mkdir()
        (src / "items.csv").write_text("item_id,count\n001,5\n", encoding="utf-8")
        inspect = self.ok("inspect", {"drop":"sample","dialect":"comma"})
        ct = self.ok("approve", {"drop":"sample", "spec":inspect["suggestion"],
                     "dialect":"comma", "fingerprint":inspect["fingerprint"]})
        run = self.ok("run", {"drop":"sample", "contract":ct["id"]})
        expected = (real / "deliveries" / run["id"] / "data.parquet").read_bytes()
        args = {"id":run["id"], "artifact":"data.parquet"}
        code, _, buf = self.post("download", args)
        self.assertEqual((code, buf), (200, expected))
        # The display path in a history record is not an authority to locate files.
        original = Ledger.batch
        def with_stale_display(desk, key):
            return {**original(desk, key), "delivery":"old-display-label"}
        with patch.object(Ledger, "batch", with_stale_display):
            code, _, buf = self.post("download", args)
        self.assertEqual((code, buf), (200, expected))

    def test_demo_and_scope(self):
        self.assertEqual(self.ok("demo", {"drop":"demo","variant":"standard"})["drop"],"demo")
        self.assertEqual(self.post("demo", {"drop":"demo","variant":"standard"})[0],422)
        self.assertEqual(self.post("inspect", {"drop":"nested/input","dialect":"comma"})[0],400)
        self.assertEqual(self.post("inspect", {"drop":"demo","dialect":"comma","path":"elsewhere"})[0],400)
        self.assertEqual(self.post("rejects", {"id":"b000001","offset":-1,"limit":5})[0],400)
        self.assertEqual(self.post("unknown", {})[0],404)


if __name__ == "__main__":
    unittest.main()

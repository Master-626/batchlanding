"""Verify the documented synthetic handoff on an installed release (no network)."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile

import duckdb

from batchlanding.ledger import Ledger

EXPECTED = "c2377548b231dcd4956e1581193d91e0bb20900efee19d3bce22e85163d13ede"


def must(condition, message):
    if not condition:
        raise RuntimeError(message)


def check(root):
    desk = Ledger(root)
    desk.demo("monday")
    review = desk.inspect("monday")
    spec = json.loads(Path(__file__).with_name("warehouse.contract.json").read_text(encoding="utf-8"))
    version = desk.approve("monday", spec, review["fingerprint"])
    landed = desk.run("monday", version["id"])
    must(landed["status"] == "delivered", "Monday did not land")
    receipt = desk.verify(landed["id"])
    must(receipt["totals"] == {"input":1200, "accepted":1198, "rejected":2}, "Unexpected row counts")
    must(all(c["input"] == c["accepted"] + c["rejected"] for c in receipt["by_source"].values()), "Per-source mismatch")
    parquet = Path(root) / landed["delivery"] / "data.parquet"
    with duckdb.connect() as db:
        rows = db.execute(
            "SELECT account_id, units, CAST(observed_on AS VARCHAR), note "
            "FROM read_parquet(?) ORDER BY account_id", [str(parquet)]
        ).fetchall()
    must(rows[0][0] == "00000001" and rows[-1][0] == "00001200", "Identifier changed")
    digest = hashlib.sha256()
    for row in rows:
        digest.update((json.dumps(row, ensure_ascii=False, separators=(",",":")) + "\n").encode())
    must(digest.hexdigest() == EXPECTED, "Accepted values disagree with the warehouse oracle")
    must(sum(row[1] for row in rows) == 68162, "Units changed")
    must(sum(row[2] is None for row in rows) == 158, "Nullable dates changed")
    must(len(desk.rejects(landed["id"])) == 2, "Missing reject tickets")
    desk.demo("tuesday-fault", variant="mismatched_header")
    failed = desk.run("tuesday-fault", version["id"])
    must(failed["status"] == "failed" and failed["delivery"] is None, "Structural fault incorrectly published")
    desk.demo("tuesday-corrected")
    replay = desk.run("tuesday-corrected", version["id"])
    must(desk.verify(replay["id"])["totals"] == receipt["totals"], "Replay differs")
    must(all(v == 0 for v in desk.compare(landed["id"], replay["id"])["delta"].values()), "Batch delta differs")
    return {"contract":version["id"], "delivered":landed["id"], "failed_attempt":failed["id"], "corrected":replay["id"],
            "sources":len(receipt["by_source"]), "counts":receipt["totals"], "accepted_logical_sha256":digest.hexdigest()}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--keep", type=Path, help="create a NEW directory instead of a temporary desk")
    a = p.parse_args()
    if a.keep:
        a.keep.mkdir()
        print(json.dumps(check(a.keep), indent=2))
    else:
        with tempfile.TemporaryDirectory(prefix="bl-example-") as tmp:
            print(json.dumps(check(Path(tmp)), indent=2))

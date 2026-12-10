"""Batchlanding command-line interface. JSON stdout; diagnostics on stderr."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import __version__


def emit(value, stream=None):
    print(json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False), file=stream or sys.stdout)


def parser():
    p = argparse.ArgumentParser(prog="batchlanding", description="Review supplier CSV contracts and land reconciled Parquet batches.")
    p.add_argument("--workspace", "-w", type=Path, default=Path("landing-desk"), help="private desk directory (default: ./landing-desk)")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    sub = p.add_subparsers(dest="command", required=True)
    def cmd(name, text):
        return sub.add_parser(name, help=text, description=text)
    cmd("init", "Create or open a local desk.")
    s = cmd("demo", "Generate a new deterministic sample drop; never overwrite an existing one.")
    s.add_argument("drop", nargs="?", default="warehouse")
    s.add_argument("--variant", choices=["standard","malformed_csv","mismatched_header","duplicate_header"], default="standard")
    s = cmd("import", "Copy a flat CSV directory into a new drop.")
    s.add_argument("drop"); s.add_argument("directory", type=Path)
    cmd("drops", "List local inbox drops.")
    s = cmd("inspect", "Profile the whole drop, propose a contract and optionally save a review.")
    s.add_argument("drop"); s.add_argument("--dialect", choices=["comma","semicolon"], default="comma")
    s.add_argument("--save", metavar="NEW_FILE", type=Path, help="write a review JSON (exclusive create)")
    s = cmd("approve", "Commit the reviewed suggestion or an edited spec against the inspected fingerprint.")
    s.add_argument("review", type=Path, help="file produced by inspect --save")
    s.add_argument("--spec", type=Path, help="replacement spec JSON with id_column and columns")
    s.add_argument("--confirm", required=True, action="store_true", help="confirm you reviewed field types, ID, nullability and delimiter")
    cmd("contracts", "List contract versions.")
    s = cmd("contract", "Show one approved contract."); s.add_argument("id")
    s = cmd("diff", "Compare two contract versions."); s.add_argument("left"); s.add_argument("right")
    s = cmd("run", "Land a drop under an existing approved contract (also replays the next drop).")
    s.add_argument("drop"); s.add_argument("--contract", required=True)
    s.add_argument("--fail-on-rejects", action="store_true", help="exit 4 if delivery succeeded but rejected any rows")
    s = cmd("batches", "Query batch history, newest first.")
    s.add_argument("--drop"); s.add_argument("--contract")
    s.add_argument("--status", choices=["delivered","failed","running"])
    s = cmd("batch", "Show one batch and its per-source accounting."); s.add_argument("id")
    s = cmd("rejects", "Page through redacted row-level issues."); s.add_argument("id")
    s.add_argument("--offset", type=int, default=0); s.add_argument("--limit", type=int, default=100)
    s.add_argument("--source", help="exact source filename; filter before applying offset and limit")
    s = cmd("compare", "Compare two batch outcomes and per-source changes."); s.add_argument("left"); s.add_argument("right")
    s = cmd("verify", "Reopen and reconcile a batch delivery."); s.add_argument("id")
    s = cmd("verify-dir", "Verify a standalone delivery directory against its local, trusted receipt."); s.add_argument("directory", type=Path)
    cmd("recover", "Reconcile interrupted attempts without retrying an input batch.")
    s = cmd("serve", "Open the local HTTP workbench; stop with Ctrl+C.")
    s.add_argument("--port", type=int, default=8765)
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    c = a.command
    from .ledger import Ledger, LedgerError
    from .delivery import verify, DeliveryError
    try:
        if c == "serve":
            from .web import serve
            if not 1 <= a.port <= 65535: raise ValueError("Port must be between 1 and 65535.")
            serve(a.workspace, host="127.0.0.1", port=a.port)
            return 0
        if c == "verify-dir":
            emit(verify(a.directory))
            return 0
        desk = Ledger(a.workspace)
        if c == "init": out = {"workspace": str(a.workspace), "ready": True}
        elif c == "demo": out = {"drop": desk.demo(a.drop, variant=a.variant)}
        elif c == "import": out = {"drop": desk.import_drop(a.drop, a.directory)}
        elif c == "drops": out = desk.drops()
        elif c == "inspect":
            out = desk.inspect(a.drop, dialect=a.dialect)
            if a.save:
                with a.save.open("x", encoding="utf-8", newline="\n") as f:
                    json.dump(out, f, ensure_ascii=False, indent=2)
                    f.write("\n")
                out = {"drop": a.drop, "review": str(a.save), "fingerprint": out["fingerprint"]}
        elif c == "approve":
            review = json.loads(a.review.read_text(encoding="utf-8-sig"))
            spec = json.loads(a.spec.read_text(encoding="utf-8-sig")) if a.spec else review["suggestion"]
            out = desk.approve(review["drop"], spec, review["fingerprint"], dialect=review["dialect"])
        elif c == "contracts": out = desk.contracts()
        elif c == "contract": out = desk.contract(a.id)
        elif c == "diff": out = desk.diff(a.left, a.right)
        elif c == "run":
            out = desk.run(a.drop, a.contract)
            emit(out)
            if out["status"] != "delivered": return 3
            return 4 if a.fail_on_rejects and out["totals"]["rejected"] else 0
        elif c == "batches":
            out = [r for r in desk.batches() if
                   (not a.drop or r["drop"] == a.drop) and
                   (not a.contract or r["contract_id"] == a.contract) and
                   (not a.status or r["status"] == a.status)]
        elif c == "batch": out = desk.batch(a.id)
        elif c == "rejects": out = desk.rejects(a.id, limit=a.limit, offset=a.offset, source=a.source)
        elif c == "compare": out = desk.compare(a.left, a.right)
        elif c == "verify": out = desk.verify(a.id)
        elif c == "recover": out = desk.recover()
        emit(out)
        return 0
    except KeyboardInterrupt:
        print("Stopped. Use recover to inspect interrupted attempts.", file=sys.stderr)
        return 130
    except LedgerError as exc:
        emit({"error": exc.to_dict()}, sys.stderr)
        return 2
    except DeliveryError as exc:
        emit({"error": {"code": exc.code, "message": str(exc), **exc.details}}, sys.stderr)
        return 2
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        # Do not echo bad input, a private absolute path or an arbitrary DuckDB diagnostic.
        emit({"error": type(exc).__name__, "hint": "Check file accessibility, review JSON and arguments; save requires a new filename."}, sys.stderr)
        return 2

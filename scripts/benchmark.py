"""Reproduce bounded local timings; writes only synthetic data in a temporary desk."""
import argparse
import csv
import json
from pathlib import Path
import platform
import statistics
import tempfile
import time

import duckdb

from batchlanding import __version__
from batchlanding.ledger import Ledger


def trial(root, n):
    root.mkdir()
    desk = Ledger(root / "desk")
    source = root / "supplier"
    source.mkdir()
    for i in range(12):
        with (source / f"delivery-{i:02}.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ref", "qty", "arrival", "note"])
            for j in range(n):
                w.writerow([f"{i*n+j:010}", "late" if j == n-1 else str(1 + j%11),
                            "2025-08-15", 'bin A, "checked"' if j%3 else "line one\nline two"])
    source_bytes = sum(p.stat().st_size for p in source.iterdir())
    t0 = time.perf_counter()
    desk.import_drop("shipment", source)
    t1 = time.perf_counter()
    report = desk.inspect("shipment")
    t2 = time.perf_counter()
    spec = {"id_column":"ref", "columns":[{"name":name, "type":kind, "nullable":False}
             for name,kind in [("ref","text"),("qty","integer"),("arrival","date_iso"),("note","text")]]}
    version = desk.approve("shipment", spec, report["fingerprint"])
    t3 = time.perf_counter()
    run = desk.run("shipment", version["id"])
    t4 = time.perf_counter()
    if run["status"] != "delivered":
        raise RuntimeError(run["error"])
    proof = desk.verify(run["id"])
    t5 = time.perf_counter()
    expected = {"input":12*n, "accepted":12*n-12, "rejected":12}
    if proof["totals"] != expected:
        raise RuntimeError("benchmark counts differ")
    return {"csv_bytes":source_bytes, "totals":expected, "seconds":dict(import_copy=t1-t0, inspect=t2-t1, approve=t3-t2,
                run=t4-t3, verify=t5-t4, end_to_end=t5-t0)}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rows-per-file", type=int, default=10000)
    p.add_argument("--repeats", type=int, default=3)
    a = p.parse_args()
    if min(a.rows_per_file, a.repeats) < 1:
        p.error("positive counts required")
    with tempfile.TemporaryDirectory(prefix="bl-bench-") as td:
        samples = [trial(Path(td)/str(i), a.rows_per_file) for i in range(a.repeats)]
    med = {k:round(statistics.median(s["seconds"][k] for s in samples), 4) for k in samples[0]["seconds"]}
    print(json.dumps({"batchlanding":__version__,"python":platform.python_version(),"duckdb":duckdb.__version__,
                      "system":platform.system(),"arch":platform.machine(),"files":12,"rows_per_file":a.rows_per_file,
                      "samples":samples, "median_seconds":med}, indent=2))

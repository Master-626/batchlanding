"""Generate a small original, deterministic set of synthetic warehouse CSV drops.

No third-party dependencies, network, clock, global RNG, or existing-file
updates. The function returns its ground truth instead of placing a manifest
alongside the CSVs. For a CLI manifest, redirect stdout *outside* the drop.
"""

from __future__ import annotations

import argparse
import csv
from datetime import date, timedelta
import hashlib
from io import StringIO
import json
from pathlib import Path


HEADERS = ("account_id", "units", "observed_on", "note")
ORDERS = (
    HEADERS,
    ("note", "observed_on", "units", "account_id"),
    ("units", "account_id", "note", "observed_on"),
)
VARIANTS = ("standard", "malformed_csv", "mismatched_header", "duplicate_header")
_EPOCH = date(2024, 1, 1)
_FAULT_FILE = 7


def _name(batch: int) -> str:
    return f"batch-{batch:02}.csv"


def _row(batch: int, record: int) -> dict[str, str]:
    n = (batch - 1) * 100 + record
    observed = (_EPOCH + timedelta(days=(n * 7 + batch) % 366)).isoformat()
    notes = (
        "carton counted",
        'aisle B, shelf 4',
        'label reads "ready"',
        "received at dock\nverified inside",
        "café — inspected",
        "入库复核",
        "rack C, bay 2\noperator marked \"clear\"",
    )
    return {
        "account_id": f"{n:08}",
        "units": "pending" if (batch, record) == (4, 37) else str(1 + ((n * 17 + batch) % 113)),
        "observed_on": (
            "2025-02-30" if (batch, record) == (9, 14) else
            "" if batch == 1 or n % 19 == 0 else observed
        ),
        "note": notes[(n + batch) % len(notes)],
    }


def make_fixture(destination: Path, *, variant: str = "standard") -> dict:
    """Create a NEW directory in an EXISTING parent and return JSON-safe truth.

    Each standard file holds 100 logical data records (headers do not count).
    Reject locations use one-based *logical* record numbers, not physical
    lines. Structural variants alter one file in place in their own freshly
    generated batch; call this function with a distinct destination for each.
    For those variants, accepted/rejected counts are unknown (None): the whole
    operation must abort without committing any rows.
    """
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {', '.join(VARIANTS)}")
    destination = Path(destination)
    canonical: list[str] = []
    accepted_ids: list[str] = []
    unit_sum = null_dates = 0
    files: dict[str, bytes] = {}
    per_source = {}
    rejects = []
    for batch in range(1, 13):
        source = _name(batch)
        order = ORDERS[(batch - 1) % len(ORDERS)]
        header = list(order)
        faulty = variant != "standard" and batch == _FAULT_FILE
        if faulty and variant == "mismatched_header":
            header[header.index("observed_on")] = "observation_date"
        elif faulty and variant == "duplicate_header":
            header[header.index("observed_on")] = "account_id"
        text = StringIO(newline="")
        writer = csv.writer(text, lineterminator="\r\n")
        writer.writerow(header)
        accepted = rejected = 0
        for record in range(1, 101):
            row = _row(batch, record)
            if faulty and variant == "malformed_csv" and record == 100:
                # Only malformed lexical record; EOF arrives inside a quoted field.
                text.write('"unterminated field\r\n')
            else:
                writer.writerow(row[key] for key in order)
            if (batch, record) in {(4, 37), (9, 14)}:
                field = "units" if batch == 4 else "observed_on"
                rejected += 1
                rejects.append(dict(source=source, record=record, account_id=row["account_id"],
                                    field=field, value=row[field]))
            else:
                accepted += 1
                unit_sum += int(row["units"])
                null_dates += row["observed_on"] == ""
                accepted_ids.append(row["account_id"])
                # Canonical order = ascending zero-padded account_id; UTF-8
                # compact JSON lists followed by LF. Embedded newlines escape.
                canonical.append(json.dumps(
                    [row["account_id"], int(row["units"]), row["observed_on"] or None, row["note"]],
                    ensure_ascii=False, separators=(",", ":"),
                ) + "\n")
        files[source] = text.getvalue().encode("utf-8")
        per_source[source] = dict(
            rows=None if faulty and variant == "malformed_csv" else 100,
            accepted=accepted if variant == "standard" else None,
            rejected=rejected if variant == "standard" else None,
            header=header, all_dates_empty=(batch == 1),
        )

    # Do not use exist_ok or recursive parent creation: an existing output,
    # including an empty directory/symlink, must never be repurposed.
    destination.mkdir()
    for filename, data in files.items():
        with (destination / filename).open("xb") as out:
            out.write(data)
    normal = variant == "standard"
    return {
        "variant": variant, "headers": list(HEADERS), "files": list(files),
        "per_source": per_source,
        "totals": {"files": len(files), "rows": None if variant == "malformed_csv" else 1200,
                   "accepted": len(accepted_ids) if normal else None,
                   "rejected": len(rejects) if normal else None},
        "rejects": rejects if normal else [],
        "first_account_id": "00000001", "last_account_id": "00001200",
        "ground_truth": ({
            "accepted_units_sum": unit_sum, "accepted_null_dates": null_dates,
            "accepted_rows_sha256": hashlib.sha256("".join(canonical).encode("utf-8")).hexdigest(),
            "digest_format": "sort by account_id; each row UTF-8 compact JSON [id, integer units, ISO date or null, note] plus LF; ensure_ascii=false",
        } if normal else None),
        "fault": None if normal else {"source": _name(_FAULT_FILE), "kind": variant},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory under an existing parent")
    parser.add_argument("--variant", choices=VARIANTS, default="standard")
    args = parser.parse_args()
    try:
        truth = make_fixture(args.destination, variant=args.variant)
    except OSError as exc:
        parser.exit(2, f"Fixture not created completely: {exc}\n")
    print(json.dumps(truth, ensure_ascii=True, indent=2))

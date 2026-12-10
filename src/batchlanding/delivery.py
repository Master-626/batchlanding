"""Convert a quiescent, flat CSV drop into a reconciled local Parquet delivery."""

import csv
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import tempfile

import duckdb

from .contracts import HeaderError, bind_header, compile_contract, convert_row


class DeliveryError(ValueError):
    """Safe diagnostic; carries context but never rejected values or absolute paths."""

    def __init__(self, message, code="delivery_error", **details):
        self.code = code
        self.details = details
        super().__init__(message)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def canonical(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("utf-8")


def fingerprint(hashes):
    """One stable fingerprint for exactly these case-sensitive source names and bytes."""
    return hashlib.sha256(canonical(hashes)).hexdigest()


def _q(name):
    return '"' + name.replace('"', '""') + '"'


def linked(path):
    # Path.is_junction() was added in 3.12. Inspect reparse points on 3.11 too.
    import stat
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) &
                                     getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def csv_files(source):
    if linked(source) or not source.is_dir():
        raise DeliveryError("Choose an ordinary source directory.", "invalid_source")
    paths = sorted((p for p in source.iterdir() if p.suffix.lower() == ".csv"),
                   key=lambda p: p.name)
    if not paths:
        raise DeliveryError("The source directory has no CSV inputs.", "no_sources")
    for p in paths:
        if not _source_name(p.name):
            raise DeliveryError("Use printable CSV basenames without path separators.", "invalid_source")
        if linked(p) or not p.is_file():
            raise DeliveryError("Each CSV must be an ordinary file.", "invalid_source")
    return paths


def source_hashes(source):
    return {p.name: digest(p) for p in csv_files(source)}


def validate_storage_columns(contract):
    names = [c.name.casefold() for c in contract.columns]
    if len(set(names)) != len(names) or {"__batch_source", "__batch_row"} & set(names):
        raise DeliveryError("Use distinct field names that do not collide with provenance columns.",
                            "reserved_column")


def _parquet_literal(path):
    # read_parquet interprets its path as a glob even when passed as a SQL
    # parameter. Escape glob atoms one character at a time, not with quotes.
    return "".join({"[": "[[]", "?": "[?]", "*": "[*]"}.get(c, c)
                   for c in str(path))


def _connect(database=":memory:"):
    return duckdb.connect(database, config={"autoinstall_known_extensions": "false",
                                            "autoload_known_extensions": "false"})


def _process_file(db, snapshot, name, delimiter, contract, insert_sql, reject):
    counts = dict(input=0, accepted=0, rejected=0)
    pending = []

    def flush():
        if pending:
            # Bound, typed vectors. Never splice cell values into SQL text.
            db.execute(insert_sql, [list(col) for col in zip(*pending)])
            pending.clear()

    try:
        with snapshot.open(encoding="utf-8-sig", newline="") as fp:
            rows = csv.reader(fp, delimiter=delimiter, strict=True)
            header = next(rows, None)
            if header is None:
                raise DeliveryError("The CSV has no header.", "empty_file", source=name)
            try:
                binding = bind_header(contract, header)
            except HeaderError as exc:
                raise DeliveryError(
                    "The CSV header does not match the approved contract.", "header_mismatch",
                    source=name, record=0, missing=list(exc.missing), unexpected=exc.unexpected,
                    duplicates=exc.duplicates,
                ) from None
            for index, row in enumerate(rows, 1):
                if len(row) != len(header):
                    raise DeliveryError("The logical record width differs from its header.", "row_width",
                                        source=name, record=index, line=rows.line_num)
                counts["input"] += 1
                data, errors = convert_row(binding, row)
                if errors:
                    counts["rejected"] += 1
                    reject.write(canonical(dict(source=name, record=index, issues=errors)))
                else:
                    counts["accepted"] += 1
                    pending.append((name, index, *(data[c.name] for c in contract.columns)))
                    if len(pending) == 2048:
                        flush()
            flush()
    except csv.Error as exc:
        code = "field_size" if "field larger than field limit" in str(exc) else "csv_syntax"
        raise DeliveryError("CSV parsing failed; check quoting and field lengths.", code,
                            source=name, record=counts["input"] + 1, line=rows.line_num) from None
    except UnicodeDecodeError:
        raise DeliveryError("The CSV is not valid UTF-8.", "invalid_utf8", source=name) from None
    return counts


def deliver(source, destination, spec, *, delimiter=",", expected_fingerprint=None):
    """Write a NEW delivery. The success receipt is published last.

    Low-level callers must verify before consuming. Ledger callers additionally
    verify privately, then publish the entire directory under one rename.
    """
    contract = compile_contract(spec)
    validate_storage_columns(contract)
    if delimiter not in {",", ";"}:
        raise DeliveryError("Specify comma or semicolon explicitly.", "unsupported_dialect")
    src, dest = Path(source).absolute(), Path(destination).absolute()
    if not dest.parent.is_dir() or dest.resolve().is_relative_to(src.resolve()):
        raise DeliveryError("Choose a new destination outside the source.", "invalid_destination")
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Destination must be new.")
    files = csv_files(src)
    kinds = {"integer": "BIGINT", "text": "VARCHAR", "date_iso": "DATE"}
    coltypes = [kinds[c.kind] for c in contract.columns]
    receipt = dict(protocol="batchlanding/1", contract_sha256=hashlib.sha256(canonical(spec)).hexdigest(),
                   dialect="comma" if delimiter == "," else "semicolon", by_source={},
                   totals={"input": 0, "accepted": 0, "rejected": 0})
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".batchlanding-") as tmp:
        tmp = Path(tmp)
        with _connect(str(tmp / "staging.db")) as db:
            db.execute("CREATE TABLE landing (__batch_source VARCHAR, __batch_row BIGINT," +
                       ",".join(_q(c.name) + " " + t for c, t in zip(contract.columns, coltypes)) + ")")
            insert = "INSERT INTO landing SELECT " + ",".join(
                "unnest(?::" + t + "[])" for t in ["VARCHAR", "BIGINT", *coltypes])
            with (tmp / "rejects.jsonl").open("wb") as reject:
                for p in files:
                    snap = tmp / "input.csv"
                    before = digest(p)
                    shutil.copyfile(p, snap)
                    if digest(snap) != before:
                        raise DeliveryError("The source changed during capture.", "input_changed")
                    counts = _process_file(db, snap, p.name, delimiter, contract, insert, reject)
                    receipt["by_source"][p.name] = {**counts, "input_sha256": before}
                    for k, v in counts.items():
                        receipt["totals"][k] += v
            db.execute("COPY (SELECT * FROM landing ORDER BY __batch_source, __batch_row) "
                       "TO ? (FORMAT PARQUET)", [str(tmp / "data.parquet")])
        captured = {name: c["input_sha256"] for name, c in receipt["by_source"].items()}
        if captured != source_hashes(src):
            raise DeliveryError("The drop changed during delivery.", "input_changed")
        receipt["input_fingerprint"] = fingerprint(captured)
        if expected_fingerprint is not None and receipt["input_fingerprint"] != expected_fingerprint:
            raise DeliveryError("The reviewed drop changed. Inspect and approve it again.", "stale_review")
        (tmp / "contract.json").write_bytes(canonical(spec))
        receipt["artifacts"] = {n: digest(tmp / n) for n in ("contract.json", "data.parquet", "rejects.jsonl")}
        (tmp / "receipt.json").write_bytes(canonical(receipt))
        verify(tmp)
        dest.mkdir(exist_ok=False)
        for n in (*receipt["artifacts"], "receipt.json"):
            os.replace(tmp / n, dest / n)
    return receipt


def _json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise DeliveryError("JSON metadata contains a duplicate key.", "invalid_receipt")
    return result


def _source_name(value):
    return (isinstance(value, str) and value.isprintable() and value.lower().endswith(".csv")
            and "/" not in value and chr(92) not in value)


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _counts(obj, *, source=False):
    keys = {"input", "accepted", "rejected"}
    fields = keys | ({"input_sha256"} if source else set())
    return (isinstance(obj, dict) and set(obj) == fields and
            all(type(obj[k]) is int and 0 <= obj[k] <= 2**63 - 1 for k in keys) and
            obj["input"] == obj["accepted"] + obj["rejected"] and
            (not source or _hash(obj["input_sha256"])))


def _metadata(receipt):
    fields = {"protocol", "contract_sha256", "dialect", "by_source", "totals",
              "input_fingerprint", "artifacts"}
    if (not isinstance(receipt, dict) or set(receipt) != fields or
            receipt["protocol"] != "batchlanding/1" or receipt["dialect"] not in ("comma", "semicolon") or
            not _hash(receipt["contract_sha256"]) or not _hash(receipt["input_fingerprint"]) or
            not _counts(receipt["totals"]) or not isinstance(receipt["by_source"], dict)
            or not receipt["by_source"] or not all(_source_name(s) and _counts(v, source=True)
                for s, v in receipt["by_source"].items()) or not isinstance(receipt["artifacts"], dict)
            or set(receipt["artifacts"]) != {"contract.json", "data.parquet", "rejects.jsonl"}
            or not all(_hash(h) for h in receipt["artifacts"].values())):
        raise DeliveryError("Unknown or invalid delivery receipt.", "invalid_receipt")


def _valid_reject(row, sources, kinds, last):
    if not isinstance(row, dict) or set(row) != {"source", "record", "issues"}:
        return False
    name, record, issues = row["source"], row["record"], row["issues"]
    if (not _source_name(name) or name not in sources or type(record) is not int or
            not last.get(name, 0) < record <= sources[name]["input"] or
            not isinstance(issues, list) or not 0 < len(issues) <= len(kinds)):
        return False
    seen = set()
    for issue in issues:
        if not isinstance(issue, dict) or set(issue) != {"field", "reason"}:
            return False
        field, reason = issue["field"], issue["reason"]
        if not isinstance(field, str) or field not in kinds or field in seen or not isinstance(reason, str):
            return False
        kind, nullable = kinds[field]
        if not ((reason == "required" and not nullable) or
                (reason in ("invalid_integer", "integer_out_of_range") and kind == "integer") or
                (reason == "invalid_date_iso" and kind == "date_iso")):
            return False
        seen.add(field)
    last[name] = record
    return True


def _verify(dest):
    if linked(dest) or not dest.is_dir() or linked(dest / "receipt.json") or not (dest / "receipt.json").is_file():
        raise DeliveryError("Expected a directory with an ordinary receipt.", "invalid_receipt")
    receipt = json.loads((dest / "receipt.json").read_bytes(), object_pairs_hook=_json_object)
    _metadata(receipt)
    for n in sorted(receipt["artifacts"]):
        p = dest / n
        if linked(p) or not p.is_file() or digest(p) != receipt["artifacts"][n]:
            raise DeliveryError("Delivered artifact has changed: " + n, "artifact_changed")
    if receipt["contract_sha256"] != receipt["artifacts"]["contract.json"]:
        raise DeliveryError("Contract mismatch.", "contract_mismatch")
    contract = compile_contract(json.loads((dest / "contract.json").read_bytes(), object_pairs_hook=_json_object))
    validate_storage_columns(contract)
    kinds = {c.name: (c.kind, c.nullable) for c in contract.columns}
    with _connect() as db:
        parquet = _parquet_literal(dest / "data.parquet")
        types = {"text": "VARCHAR", "integer": "BIGINT", "date_iso": "DATE"}
        expected = [("__batch_source", "VARCHAR"), ("__batch_row", "BIGINT")]
        expected.extend((c.name, types[c.kind]) for c in contract.columns)
        actual = db.execute("SELECT * FROM read_parquet(?) LIMIT 0", [parquet]).description
        if [(column[0], str(column[1])) for column in actual] != expected:
            raise DeliveryError("Parquet columns do not match the approved contract.", "invalid_parquet")
        accepted = dict(db.execute("SELECT __batch_source, count(*) FROM read_parquet(?) GROUP BY 1",
                                   [parquet]).fetchall())
    rejected, last = {}, {}
    with (dest / "rejects.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line, object_pairs_hook=_json_object)
            if not _valid_reject(row, receipt["by_source"], kinds, last):
                raise DeliveryError("Invalid rejection metadata or logical record locator.", "invalid_reject")
            name = row["source"]
            rejected[name] = rejected.get(name, 0) + 1
    if (set(accepted) | set(rejected)) - set(receipt["by_source"]):
        raise DeliveryError("Unknown output source.", "reconciliation_failed")
    sums = {"input": 0, "accepted": 0, "rejected": 0}
    for name, r in receipt["by_source"].items():
        if accepted.get(name, 0) != r["accepted"] or rejected.get(name, 0) != r["rejected"]:
            raise DeliveryError("Source counts are not reconciled.", "reconciliation_failed")
        for k in sums:
            sums[k] += r[k]
    hashes = {name: c["input_sha256"] for name, c in receipt["by_source"].items()}
    if receipt["input_fingerprint"] != fingerprint(hashes) or receipt["totals"] != sums:
        raise DeliveryError("Batch fingerprint or totals are inconsistent.", "invalid_receipt")
    return receipt


def verify(destination):
    """Check local unsigned evidence; all expected failures have redacted errors."""
    try:
        return _verify(Path(destination))
    except DeliveryError:
        raise
    except duckdb.Error:
        raise DeliveryError("Cannot read the expected Parquet schema and local file.", "invalid_parquet") from None
    except OSError:
        raise DeliveryError("Missing or unreadable delivery files.", "missing_artifact") from None
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise DeliveryError("Invalid JSON, contract or artifact metadata.", "invalid_receipt") from None

"""Private workspace ledger for inspected, explicitly approved supplier drops.

SQLite stores metadata, not source cells. Each delivery is prepared in a
private work directory, checked, and made visible with a same-volume rename.
One process-wide OS file lock serializes imports, publication and recovery;
readers of SQLite history need not wait for the Parquet build.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import uuid

import duckdb

from . import delivery
from .contracts import ContractError, HeaderError, bind_header, compile_contract
from .fixtures import make_fixture
from .profiles import ProfileError, profile_files


class LedgerError(ValueError):
    def __init__(self, code, message, **details):
        self.code, self.details = code, details
        super().__init__(message)

    def to_dict(self):
        return {"code": self.code, "message": str(self), **self.details}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _drop_name(name):
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name)
            or name.endswith(".") or name.partition(".")[0].upper() in {
                "CON", "PRN", "AUX", "NUL", *(f"{p}{n}" for p in ("LPT", "COM") for n in range(1, 10))}):
        raise LedgerError("invalid_drop", "Use a short drop name: letters, digits, hyphens, underscores or dots.")
    return name


def _plain(path, *, directory=False):
    if not path.exists() or delivery.linked(path) or (not path.is_dir() if directory else not path.is_file()):
        raise LedgerError("unsafe_path", "An expected workspace path is missing, linked, or not ordinary.")
    return path


def _problem(exc):
    if isinstance(exc, LedgerError):
        return exc
    if isinstance(exc, delivery.DeliveryError):
        return LedgerError(exc.code, str(exc), **exc.details)
    if isinstance(exc, ProfileError):
        details = exc.to_dict()
        code = details.pop("code")
        message = {
            "csv_syntax": "Malformed quoting in a CSV record.",
            "row_width": "A CSV record has a different width from its header.",
            "duplicate_header": "A CSV header includes a duplicate field.",
            "invalid_utf8": "The CSV is not valid UTF-8.",
            "empty_file": "A CSV is missing its header.",
            "blank_header": "The CSV contains a blank header.",
            "field_size": "A field exceeds Python's CSV field-size limit.",
            "unsupported_dialect": "Select comma or semicolon.",
        }.get(code, "The drop cannot be profiled. Check its CSV files and encoding.")
        return LedgerError(code, message, **details)
    if isinstance(exc, ContractError):
        return LedgerError("invalid_contract", str(exc))
    if isinstance(exc, duckdb.Error):
        return LedgerError("engine_error", "DuckDB could not process this delivery; check storage and file access.")
    if isinstance(exc, OSError):
        return LedgerError("io_error", "Local file access failed. Check disk space, paths and permissions.")
    return LedgerError("invalid_receipt", "The delivered receipt or artifact metadata is invalid.")


def _suggest(profile):
    first = profile["sources"][0]["header"]
    identifier = next((n for n in first if n.casefold() == "id" or n.casefold().endswith("_id")), first[0])
    columns = []
    for name in first:
        counts = [s["columns"][name] for s in profile["sources"] if name in s["columns"]]
        nn = sum(c["nonempty"] for c in counts)
        # A 95% majority is a review hint only; the reviewer may choose text.
        kind = "text"
        if name != identifier and nn and not any(c["leading_zero"] for c in counts):
            if 100 * sum(c["integer"] for c in counts) >= 95 * nn:
                kind = "integer"
            elif 100 * sum(c["iso_date"] for c in counts) >= 95 * nn:
                kind = "date_iso"
        columns.append({"name": name, "type": kind,
                        "nullable": name != identifier and any(c["empty"] for c in counts)})
    return {"id_column": identifier, "columns": columns}


def _canonical_spec(spec):
    contract = compile_contract(spec)
    delivery.validate_storage_columns(contract)
    return {"id_column": contract.id_column, "columns": [
        {"name": c.name, "type": c.kind, "nullable": c.nullable} for c in contract.columns]}


@contextmanager
def _exclusive(path):
    """OS-owned, nonblocking lock: process death releases it on Windows/POSIX."""
    if path.exists() or path.is_symlink():
        _plain(path)
    with path.open("a+b") as lock:
        if lock.seek(0, os.SEEK_END) == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise LedgerError("workspace_busy", "Another local operation is writing. Retry when it finishes.") from None
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)


class Ledger:
    def __init__(self, root):
        self.root = Path(root).absolute()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        _plain(self.root, directory=True)
        self.inbox = self.root / "inbox"
        self.deliveries = self.root / "deliveries"
        self.work = self.root / ".staging"
        for p in (self.inbox, self.deliveries, self.work):
            p.mkdir(mode=0o700, exist_ok=True)
            _plain(p, directory=True)
        self.database = self.root / "ledger.sqlite3"
        self._lock = self.root / ".writer.lock"
        with self._db() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise LedgerError("unknown_workspace_version", "This workspace needs a compatible Batchlanding version.")
            db.execute("CREATE TABLE IF NOT EXISTS contracts (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS batches (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS staging_imports (job TEXT PRIMARY KEY)")
            db.execute("PRAGMA user_version=1")

    @contextmanager
    def _db(self):
        if self.database.exists() or self.database.is_symlink():
            _plain(self.database)
        db = sqlite3.connect(self.database, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def _directory(self, drop):
        _plain(self.inbox, directory=True)
        path = self.inbox / _drop_name(drop)
        if not path.exists() or not any(p.name == drop for p in self.inbox.iterdir()):
            raise LedgerError("drop_not_found", "Drop not found. Add a folder of CSV files under inbox.")
        return _plain(path, directory=True)

    def drops(self):
        out = []
        for p in _plain(self.inbox, directory=True).iterdir():
            try:
                _drop_name(p.name)
            except LedgerError:
                continue
            if not delivery.linked(p) and p.is_dir():
                out.append(p.name)
        return sorted(out)

    def _new_drop(self, drop, writer):
        name = _drop_name(drop)
        with _exclusive(self._lock):
            # Treat case-only names as identical on all systems for portability.
            if any(p.name.casefold() == name.casefold() for p in _plain(self.inbox, directory=True).iterdir()):
                raise LedgerError("drop_exists", "A drop with this name already exists. Choose a new name.")
            token = "import-" + uuid.uuid4().hex
            job = _plain(self.work, directory=True) / token
            with self._db() as db:
                db.execute("INSERT INTO staging_imports VALUES (?)", (token,))
            try:
                job.mkdir()
                stage = job / "drop"
                writer(stage)
                stage.rename(self.inbox / name)
            except (ValueError, OSError) as exc:
                raise _problem(exc) from None
            finally:
                self._clear_import(token)
        return name

    def _clear_import(self, token):
        if not re.fullmatch(r"import-[0-9a-f]{32}", token):
            raise LedgerError("invalid_job", "Invalid staging entry in the workspace ledger.")
        job = _plain(self.work, directory=True) / token
        if job.exists() or job.is_symlink():
            _plain(job, directory=True)
            shutil.rmtree(job)
        with self._db() as db:
            db.execute("DELETE FROM staging_imports WHERE job=?", (token,))

    def demo(self, drop="warehouse", variant="standard"):
        from .fixtures import VARIANTS
        if variant not in VARIANTS:
            raise LedgerError("invalid_variant", "Unknown fixture. Choose one of the four supported variants.")
        return self._new_drop(drop, lambda stage: make_fixture(stage, variant=variant))

    def import_drop(self, drop, source_directory):
        """Explicit CLI/local API copy, never a move; Web callers use inbox names only."""
        path = Path(source_directory).absolute()
        def copy(stage):
            files = delivery.csv_files(path)
            stage.mkdir()
            for file in files:
                shutil.copyfile(file, stage / file.name)
            if delivery.source_hashes(path) != delivery.source_hashes(stage):
                raise LedgerError("input_changed", "The source changed while it was copied. Import a quiescent export.")
        return self._new_drop(drop, copy)

    def inspect(self, drop, dialect="comma"):
        try:
            path = self._directory(drop)
            before = delivery.source_hashes(path)
            profile = profile_files(before.keys(), root=path, dialect=dialect)
            if before != delivery.source_hashes(path):
                raise LedgerError("input_changed", "The drop changed during inspection. Inspect a quiescent export.")
            return {"drop": drop, "dialect": dialect, "fingerprint": delivery.fingerprint(before),
                    "profile": profile, "suggestion": _suggest(profile)}
        except (ValueError, OSError) as exc:
            raise _problem(exc) from None

    def approve(self, drop, spec, fingerprint, dialect="comma"):
        with _exclusive(self._lock):
            inspected = self.inspect(drop, dialect)
            if fingerprint != inspected["fingerprint"]:
                raise LedgerError("stale_review", "The drop no longer matches the reviewed fingerprint. Inspect again.")
            try:
                spec = _canonical_spec(spec)
                contract = compile_contract(spec)
                for s in inspected["profile"]["sources"]:
                    try:
                        bind_header(contract, s["header"])
                    except HeaderError as exc:
                        raise LedgerError("header_mismatch", "Not every source can bind to this contract.",
                                          source=s["source"], missing=list(exc.missing), unexpected=exc.unexpected,
                                          duplicates=exc.duplicates) from None
            except (ValueError, TypeError) as exc:
                raise _problem(exc) from None
            return self._create("contracts", {
                "drop": drop, "spec": spec, "fingerprint": fingerprint, "dialect": dialect,
                "created_at": _now(), "sha256": hashlib.sha256(delivery.canonical(spec)).hexdigest()})

    @staticmethod
    def _key(table, seq):
        return f"v{seq:04d}" if table == "contracts" else f"b{seq:06d}"

    def _create(self, table, payload):
        # table is internal, an exact source-level constant; always bind user content.
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            seq = db.execute(f"SELECT coalesce(max(seq),0)+1 FROM {table}").fetchone()[0]
            record = {"id": self._key(table, seq), **payload}
            db.execute(f"INSERT INTO {table} VALUES (?, ?)", (seq, json.dumps(record, ensure_ascii=False)))
        return record

    def _seq(self, table, key):
        prefix = "v" if table == "contracts" else "b"
        if not isinstance(key, str) or not re.fullmatch(prefix + r"[0-9]{4,16}", key):
            raise LedgerError("invalid_id", "Invalid contract or batch ID.")
        seq = int(key[1:])
        if key != self._key(table, seq):
            raise LedgerError("invalid_id", "Use the ID shown in the workspace ledger.")
        return seq

    def _update_batch(self, record):
        with self._db() as db:
            db.execute("UPDATE batches SET payload=? WHERE seq=?",
                       (json.dumps(record, ensure_ascii=False), self._seq("batches", record["id"])))
        return record

    def _get(self, table, key):
        seq = self._seq(table, key)
        with self._db() as db:
            row = db.execute(f"SELECT payload FROM {table} WHERE seq=?", (seq,)).fetchone()
        if row is None:
            raise LedgerError("not_found", "No entry with this ID in this workspace.")
        return json.loads(row[0])

    def _list(self, table):
        with self._db() as db:
            return [json.loads(row[0]) for row in db.execute(f"SELECT payload FROM {table} ORDER BY seq DESC")]

    def contracts(self):
        return self._list("contracts")

    def contract(self, key):
        return self._get("contracts", key)

    def batches(self, status=None, drop=None, contract_id=None):
        return [r for r in self._list("batches") if (status is None or r["status"] == status)
                and (drop is None or r["drop"] == drop) and (contract_id is None or r["contract_id"] == contract_id)]

    def batch(self, key):
        return self._get("batches", key)

    def diff(self, left, right):
        a, b = self.contract(left), self.contract(right)
        ax = {c["name"]: c for c in a["spec"]["columns"]}
        bx = {c["name"]: c for c in b["spec"]["columns"]}
        return {"left": left, "right": right, "added": [n for n in bx if n not in ax],
                "removed": [n for n in ax if n not in bx],
                "changed": [{"name": n, "before": ax[n], "after": bx[n]} for n in bx if n in ax and ax[n] != bx[n]],
                "reordered": [n for n in ax if n in bx] != [n for n in bx if n in ax],
                "id_changed": a["spec"]["id_column"] != b["spec"]["id_column"],
                "dialect_changed": a["dialect"] != b["dialect"]}

    def _delivered(self, batch, receipt):
        return self._update_batch({**batch, "status": "delivered", "finished_at": _now(),
                                   "delivery": "deliveries/" + batch["id"], "totals": receipt["totals"],
                                   "by_source": receipt["by_source"], "fingerprint": receipt["input_fingerprint"],
                                   "receipt_sha256": delivery.digest(self.deliveries / batch["id"] / "receipt.json")})

    def run(self, drop, contract_id):
        _drop_name(drop)
        contract = self.contract(contract_id)
        with _exclusive(self._lock):
            _plain(self.deliveries, directory=True)
            _plain(self.work, directory=True)
            rec = self._create("batches", {
                "drop": drop, "contract_id": contract_id, "status": "running", "created_at": _now(),
                "finished_at": None, "totals": None, "by_source": {}, "error": None,
                "delivery": None, "fingerprint": None, "receipt_sha256": None,
            })
            # Use one reserved unique path; never reuse a previous partial delivery.
            job = self.work / rec["id"]
            dest = self.deliveries / rec["id"]
            created = False
            try:
                job.mkdir()
                created = True
                if dest.exists() or dest.is_symlink():
                    raise LedgerError("destination_exists", "An unexpected directory already uses this batch ID.")
                receipt = delivery.deliver(
                    self._directory(drop), job / "ready", contract["spec"],
                    delimiter={"comma": ",", "semicolon": ";"}[contract["dialect"]],
                    expected_fingerprint=contract["fingerprint"] if drop == contract["drop"] else None,
                )
                # Journal the exact receipt before publishing. Recovery must
                # distinguish this attempt from any unrelated directory.
                rec["prepared_sha256"] = delivery.digest(job / "ready" / "receipt.json")
                self._update_batch(rec)
                (job / "ready").rename(dest)
            except (OSError, ValueError, duckdb.Error) as exc:
                return self._update_batch({**rec, "status": "failed", "finished_at": _now(),
                                           "error": _problem(exc).to_dict()})
            finally:
                if created:
                    shutil.rmtree(job, ignore_errors=True)
            # A crash in this gap is recoverable: the full, verified directory is
            # visible, but its SQL row still says 'running'.
            return self._delivered(rec, receipt)

    def _verification(self, rec, contract, *, recorded):
        dest = _plain(_plain(self.deliveries, directory=True) / rec["id"], directory=True)
        try:
            expected = rec["receipt_sha256"] if recorded else rec.get("prepared_sha256")
            if expected is None or delivery.digest(_plain(dest / "receipt.json")) != expected:
                raise LedgerError("receipt_changed", "The receipt differs from its hash recorded in the ledger.")
            receipt = delivery.verify(dest)
            if (receipt["contract_sha256"] != contract["sha256"] or receipt["dialect"] != contract["dialect"] or
                    (rec["drop"] == contract["drop"] and receipt["input_fingerprint"] != contract["fingerprint"])):
                raise LedgerError("contract_mismatch", "The delivery does not match its approved contract or review.")
            return receipt
        except (ValueError, OSError, KeyError, TypeError, duckdb.Error) as exc:
            raise _problem(exc) from None

    def verify(self, key):
        r = self.batch(key)
        if r["status"] != "delivered":
            raise LedgerError("not_delivered", "Only completed deliveries can be verified.")
        return self._verification(r, self.contract(r["contract_id"]), recorded=True)

    def rejects(self, key, limit=100, offset=0, *, source=None):
        """Page verified reject tickets, optionally matching one exact source name."""
        if (type(limit) is not int or type(offset) is not int or not 0 <= limit <= 1000
                or not 0 <= offset <= 2**62):
            raise LedgerError("invalid_page", "Use a nonnegative offset and a limit of at most 1000.")
        if source is not None and not isinstance(source, str):
            raise LedgerError("invalid_source", "Use a source filename from the batch receipt.")
        self.verify(key)
        with (self.deliveries / key / "rejects.jsonl").open(encoding="utf-8") as stream:
            rows = (json.loads(line) for line in stream)
            if source is not None:
                rows = (row for row in rows if row["source"] == source)
            return list(itertools.islice(rows, offset, offset + limit))

    def recover(self):
        """Resolve abandoned attempts after acquiring the same writer lock as run()."""
        resolved = []
        with _exclusive(self._lock):
            with self._db() as db:
                imports = db.execute("SELECT job FROM staging_imports").fetchall()
            for (token,) in imports:
                self._clear_import(token)
            for r in self.batches(status="running"):
                dest = _plain(self.deliveries, directory=True) / r["id"]
                job = _plain(self.work, directory=True) / r["id"]
                try:
                    if not dest.exists():
                        raise LedgerError("interrupted", "Interrupted before publication. The approved contract can be replayed.")
                    receipt = self._verification(r, self.contract(r["contract_id"]), recorded=False)
                    resolved.append(self._delivered(r, receipt))
                except LedgerError as exc:
                    # Keep a suspect published directory for the operator; never
                    # advertise it as a delivery or silently replace it.
                    resolved.append(self._update_batch({**r, "finished_at": _now(), "status": "failed",
                                                        "error": exc.to_dict()}))
                if job.exists():
                    _plain(job, directory=True)
                    shutil.rmtree(job)
            # Also retry leftover staging cleanup after permission errors. Only
            # recorded, exactly named batch work directories are managed here.
            for job in _plain(self.work, directory=True).iterdir():
                if re.fullmatch(r"b[0-9]{6,16}", job.name):
                    try:
                        self.batch(job.name)
                    except LedgerError:
                        continue
                    _plain(job, directory=True)
                    shutil.rmtree(job)
        return resolved

    def compare(self, left, right):
        a, b = self.batch(left), self.batch(right)
        keys = ("input", "accepted", "rejected")
        def delta(x, y):
            return {k: y.get(k, 0) - x.get(k, 0) for k in keys}
        both = a["status"] == "delivered" == b["status"]
        sources = {}
        if both:
            for name in sorted(set(a["by_source"]) | set(b["by_source"])):
                x, y = a["by_source"].get(name, {}), b["by_source"].get(name, {})
                change = ("added" if not x else "removed" if not y else
                          "changed" if x["input_sha256"] != y["input_sha256"] else "unchanged")
                sources[name] = {"change": change, "delta": delta(x, y), "counts_changed": any(delta(x, y).values())}
        return {"left": left, "right": right, "delta": delta(a["totals"], b["totals"]) if both else None,
                "by_source": sources, "contract_changed": a["contract_id"] != b["contract_id"],
                "status_changed": a["status"] != b["status"]}

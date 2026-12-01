"""Replayable CSV field contracts; standard library only (Python 3.10+).

Compile a JSON object with columns [{name, type, nullable?}, ...] and an
id_column. Bind each file's csv.reader header once. Convert rows in original
logical-record order; text values are never stripped, guessed or normalized.
Names match exactly and are case-sensitive. Only the empty string is null.
No row is partially admitted. This module does not check key uniqueness.

For on-disk CSV use open(..., newline="", encoding="utf-8-sig") and supply
your chosen dialect to csv.reader. Encoding, record framing and CSV dialect
errors are file-level responsibilities, not field-level rejection reasons.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
import re


class ContractError(ValueError):
    """Unsupported or internally inconsistent trusted configuration."""


class HeaderError(ValueError):
    """Do not process any records from a file whose header cannot bind."""

    def __init__(self, *, duplicates=0, missing=(), unexpected=0, invalid=0):
        # Only missing names are trusted contract metadata. Never retain unknown
        # header values: a headerless file could put real customer data here.
        self.duplicates = duplicates
        self.missing = tuple(missing)
        self.unexpected = unexpected
        self.invalid = invalid
        super().__init__(
            f"header_mismatch: duplicate_occurrences={duplicates}, "
            f"missing={len(self.missing)}, unexpected={unexpected}, invalid={invalid}"
        )


@dataclass(frozen=True)
class Column:
    name: str
    kind: str
    nullable: bool


@dataclass(frozen=True)
class Contract:
    columns: tuple[Column, ...]
    id_column: str


@dataclass(frozen=True)
class BoundHeader:
    contract: Contract
    positions: tuple[int, ...]  # in contract column order, not input order


_TYPES = ("text", "integer", "date_iso")
_INT = re.compile(r"[+-]?[0-9]+")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_MIN, _MAX = -(2 ** 63), 2 ** 63 - 1


def compile_contract(spec: Mapping) -> Contract:
    """Compile a plain JSON-shaped mapping; reject typo/unknown options."""
    if not isinstance(spec, Mapping) or set(spec) != {"id_column", "columns"}:
        raise ContractError("expected id_column and columns only")
    id_column, raw = spec["id_column"], spec["columns"]
    if not isinstance(id_column, str) or not isinstance(raw, list) or not raw:
        raise ContractError("expected an ID name and a nonempty column list")
    names, columns = set(), []
    for item in raw:
        if not isinstance(item, Mapping) or set(item) not in (
            {"name", "type"}, {"name", "type", "nullable"}
        ):
            raise ContractError("expected column name, type and optional nullable")
        name, kind = item["name"], item["type"]
        if not isinstance(name, str) or not name or not name.isprintable() or name in names:
            raise ContractError("expected unique nonempty printable column names")
        if kind not in _TYPES:
            raise ContractError("unsupported column type")
        nullable = item.get("nullable", name != id_column)
        if type(nullable) is not bool:
            raise ContractError("nullable must be a boolean")
        if name == id_column and (kind != "text" or nullable):
            raise ContractError("ID must be non-nullable text")
        names.add(name)
        columns.append(Column(name, kind, nullable))
    if id_column not in names:
        raise ContractError("ID must name one of the declared columns")
    return Contract(tuple(columns), id_column)


def _record(value):
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def bind_header(contract: Contract, actual: Sequence[str]) -> BoundHeader:
    """Bind one complete header; fail closed on repeats, omissions and additions."""
    if not _record(actual):
        raise HeaderError(invalid=1)
    if any(not isinstance(s, str) for s in actual):
        raise HeaderError(invalid=1)
    counts = Counter(actual)
    duplicates = sum(n - 1 for n in counts.values())
    names = {column.name for column in contract.columns}
    missing = tuple(column.name for column in contract.columns if column.name not in counts)
    unexpected = len(counts.keys() - names)
    if duplicates or missing or unexpected:
        raise HeaderError(duplicates=duplicates, missing=missing, unexpected=unexpected)
    lookup = {name: idx for idx, name in enumerate(actual)}
    return BoundHeader(contract, tuple(lookup[column.name] for column in contract.columns))


def _value(column, raw):
    if not isinstance(raw, str):
        return None, "not_text_input"
    if raw == "":
        return (None, None) if column.nullable else (None, "required")
    if column.kind == "text":
        return raw, None
    if column.kind == "integer":
        if not _INT.fullmatch(raw):
            return None, "invalid_integer"
        # Avoid converting unbounded decimal strings or relying on Python's
        # configurable integer-string length limit. Accept long leading zeros.
        digits = raw.lstrip("+-").lstrip("0")
        if len(digits) > 19:
            return None, "integer_out_of_range"
        n = int(digits or "0")
        if raw[0] == "-":
            n = -n
        return (n, None) if _MIN <= n <= _MAX else (None, "integer_out_of_range")
    if not _DATE.fullmatch(raw):
        return None, "invalid_date_iso"
    try:
        return date.fromisoformat(raw), None
    except ValueError:
        return None, "invalid_date_iso"


def convert_row(bound: BoundHeader, fields: Sequence[str]) -> tuple[dict | None, list[dict]]:
    """Return (typed row, []) or (None, errors), never raw rejected values.

    Errors use contract field names and stable reason codes. A malformed width
    cannot be reliably attributed to a single field; its field is None.
    Callers add source-file and logical-record IDs themselves, not row contents.
    """
    if not _record(fields) or len(fields) != len(bound.positions):
        return None, [{"field": None, "reason": "row_width"}]
    row, errors = {}, []
    for column, idx in zip(bound.contract.columns, bound.positions):
        value, reason = _value(column, fields[idx])
        if reason:
            errors.append({"field": column.name, "reason": reason})
        else:
            row[column.name] = value
    return (None, errors) if errors else (row, [])

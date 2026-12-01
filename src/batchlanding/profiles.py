"""Offline, review-first CSV profiles. Input paths may be a one-shot iterable.

Call profile_files(paths, root=..., dialect="comma" or "semicolon"). When root is
given, relative paths are interpreted under it and symlinks must stay inside it.
Without root, relative-only inputs use cwd; otherwise their common parent is
the root. Source IDs are slash-separated relative paths; order and baseline are
lexicographic by ID. Empty means exactly ""; spaces are text, not null.

Processing is record-streamed. Headers and source IDs are deliberately included
as schema/provenance, not anonymized. Data values, invalid examples and samples
are never returned. A bad source fails the batch rather than producing a
misleading partial profile. This is inspection, not contract enforcement.
"""

import csv
from datetime import date
import json
import os
from pathlib import Path
import re


_DELIMITERS = {"comma": ",", "semicolon": ";"}
_INTEGER = re.compile(r"[+-]?[0-9]+")
_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_KINDS = ("integer", "iso_date", "other")


class ProfileError(ValueError):
    """Safe structured failure. record=0 is header; positive records are data.

    line is a 1-based physical end line when available. An incremental decoder
    may read ahead, so an encoding error deliberately has no guessed position.
    """

    def __init__(self, code, source=None, *, record=None, line=None, expected=None, actual=None):
        self.code, self.source = code, source
        self.record, self.line, self.expected, self.actual = record, line, expected, actual
        super().__init__(json.dumps(self.to_dict(), ensure_ascii=True, sort_keys=True))

    def to_dict(self):
        return {k: v for k, v in {
            "code": self.code, "source": self.source, "record": self.record, "line": self.line,
            "expected": self.expected, "actual": self.actual,
        }.items() if v is not None}


def _sources(paths, root):
    if isinstance(paths, (str, bytes, os.PathLike)):
        raise ProfileError("invalid_paths")
    try:
        paths = [Path(p) for p in paths]
        if not paths:
            raise ProfileError("no_sources")
        if root is None:
            anchor = Path.cwd() if all(not p.is_absolute() for p in paths) else Path(
                os.path.commonpath([os.path.abspath(p.parent) for p in paths]))
        else:
            anchor = Path(root)
        anchor = Path(os.path.abspath(anchor))
        resolved_root = anchor.resolve()
        ids, real_paths, sources = set(), set(), []
        for p in paths:
            path = Path(os.path.abspath(anchor / p)) if root is not None else Path(os.path.abspath(p))
            if not path.is_relative_to(anchor) or path == anchor:
                raise ProfileError("outside_root")
            source = path.relative_to(anchor).as_posix()
            actual = path.resolve()
            if not actual.is_relative_to(resolved_root):
                raise ProfileError("outside_root")
            if source in ids or actual in real_paths:
                raise ProfileError("duplicate_source", source)
            ids.add(source)
            real_paths.add(actual)
            sources.append((source, actual))
    except ProfileError:
        raise
    except (TypeError, OSError, ValueError, RuntimeError):
        raise ProfileError("invalid_paths") from None
    return sorted(sources, key=lambda item: item[0])


def _count():
    return dict(nonempty=0, empty=0, integer=0, iso_date=0, leading_zero=0, whitespace_only=0, other=0)


def _classify(stats, value):
    if value == "":
        stats["empty"] += 1
        return
    stats["nonempty"] += 1
    if _INTEGER.fullmatch(value):
        stats["integer"] += 1
        start = int(value[0] in "+-")
        if len(value) - start > 1 and value[start] == "0":
            stats["leading_zero"] += 1
        return
    if _ISO.fullmatch(value):
        try:
            date.fromisoformat(value)
        except ValueError:
            pass
        else:
            stats["iso_date"] += 1
            return
    stats["other"] += 1
    if value.isspace():
        stats["whitespace_only"] += 1


def _read(source, path, delimiter):
    record = 0
    reader = None
    try:
        with path.open("r", encoding="utf-8-sig", errors="strict", newline="") as stream:
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            header = next(reader, None)
            if header is None:
                raise ProfileError("empty_file", source)
            if not header or any(not name.strip() for name in header):
                raise ProfileError("blank_header", source, record=0, line=reader.line_num)
            if len(set(header)) != len(header):
                raise ProfileError("duplicate_header", source, record=0, line=reader.line_num)
            if any(not name.isprintable() for name in header):
                raise ProfileError("nonprintable_header", source, record=0, line=reader.line_num)
            columns = {name: _count() for name in header}
            stats = list(columns.values())
            rows = 0
            while True:
                record = rows + 1
                row = next(reader, None)
                if row is None:
                    break
                if len(row) != len(header):
                    raise ProfileError("row_width", source, record=record, line=reader.line_num,
                                       expected=len(header), actual=len(row))
                for counts, value in zip(stats, row):
                    _classify(counts, value)
                rows = record
            return {"source": source, "rows": rows, "header": header, "columns": columns}
    except UnicodeDecodeError:
        issue = ProfileError("invalid_utf8", source)
    except csv.Error as exc:
        code = "field_size" if "field larger than field limit" in str(exc) else "csv_syntax"
        issue = ProfileError(code, source, record=record, line=reader.line_num or None)
    except OSError:
        issue = ProfileError("read_error", source)
    # Avoid retaining a parser/OS exception containing bytes, cell data or an
    # absolute filename on the new ProfileError's __context__.
    raise issue


def _kinds(stats):
    return [name for name in _KINDS if stats[name]]


def _drift(profile, baseline):
    header, base_header = profile["header"], baseline["header"]
    cols, base = profile["columns"], baseline["columns"]
    overlap = [name for name in header if name in base]
    kinds = {name: _kinds(cols[name]) for name in header}
    changes = []
    for name in overlap:
        old, new = _kinds(base[name]), kinds[name]
        if old != new:
            changes.append({"column": name, "baseline": old, "current": new})
    return {
        "added": [name for name in header if name not in base],
        "missing": [name for name in base_header if name not in cols],
        "reordered": overlap != [name for name in base_header if name in cols],
        "mixed_kinds": [name for name in header if len(kinds[name]) > 1],
        "kind_changes": changes,
        "new_leading_zero_risk": [name for name in overlap if cols[name]["leading_zero"] and not base[name]["leading_zero"]],
    }


def profile_files(paths, *, root=None, dialect="comma"):
    """Return a JSON-safe batch report; fail on the first invalid source in ID order.

    Data rows are logical CSV records, not physical text lines. Integer means
    unpadded-in-whitespace ASCII signed/unsigned digit syntax, not an int64 cast.
    Leading zero counts integers whose digit part starts with 0 and is longer
    than one. ISO dates require an exact calendar-valid YYYY-MM-DD. Nonmatching
    nonempty values are 'other'. The csv module's field_size_limit applies.
    Reordering compares common columns only; type evidence is descriptive, not
    an inferred schema. A header-only CSV is valid and contributes zero rows.
    """
    if not isinstance(dialect, str) or dialect not in _DELIMITERS:
        raise ProfileError("unsupported_dialect")
    sources = [_read(name, path, _DELIMITERS[dialect]) for name, path in _sources(paths, root)]
    for source in sources:
        source["drift"] = _drift(source, sources[0])
    return {"schema_version": 1, "dialect": dialect, "baseline": sources[0]["source"], "sources": sources}

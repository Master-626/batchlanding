# Changelog

## Unreleased

- Fix standalone verification accepting count-matched Parquet with missing, extra, reordered or incorrectly typed contract/provenance columns; check the approved schema and return the existing redacted `invalid_parquet` error on mismatch.
- Add optional exact-source rejection filtering through `rejects --source` and `Ledger.rejects(..., source=...)`, applied before pagination while preserving the default output and delivery verification.
- Add real-Parquet schema regressions and CLI/API tests for literal source names, filtered pagination, empty results, argument validation, redaction and verification of empty pages.
- Run Ruff and pytest alongside all existing installed-wheel, unittest, handoff-oracle and Chromium CI checks; retain the pinned actions, Python matrix and runtime/build hash locks.
- Expand the English and Chinese READMEs with input rules, source-filter examples and offline developer setup.

## 0.1.0 — 2026-12-02

First public release: named-drop inspection, explicit field approval, immutable contract versions, strict conversion and source-by-source Parquet verification. Includes the loopback workbench, JSON CLI, persistent batch history, reject tickets, replays, comparisons, interrupted-write recovery and an executable synthetic warehouse handoff.

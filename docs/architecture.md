# Anatomy of a handoff

Batchlanding answers a practical question: **which records from this drop reached the handoff, under which rules?** It does not treat a sampled CSV type guess as approval. The Web desk and CLI use the same [ledger](../src/batchlanding/ledger.py); neither has a separate database or conversion path.

## From inbox to delivery

| Stage | What happens | What stays true |
|---|---|---|
| Stage | The CLI copies a flat set of ordinary CSV files into a new named drop; the UI can generate a synthetic drop or select a staged one. | The originals are not moved. A new import never overwrites an existing drop. Only direct CSV children are inputs. |
| Inspect | Read every logical record with a strict UTF-8 CSV parser. Aggregate empty, integer-like, date-like, other and leading-zero counts for each field. Compare sources against the lexicographically first source. | Profiles contain field names, source names and counts, not sample cells. A structural read failure stops the profile. |
| Approve | A reviewer sets the text ID, field types, nullability and delimiter. The ledger profiles the drop again, compares its fingerprint and checks the header binding for every source. | Approval records a new immutable version; it does not publish a batch. A change since inspection needs a fresh review. |
| Run | Reserve a batch ID, snapshot each source, validate its bytes and bind field positions by header name. Convert rows, insert accepted records into a local DuckDB staging table, and write redacted rejection tickets. | Each logical record is admitted entirely or rejected entirely. Field reordering is safe; a missing, extra or duplicate field stops publication. |
| Publish | Export Parquet in source/record order. Rehash the input set, write a receipt and independently reopen the outputs. Journal the prepared receipt hash; rename the fully prepared directory into deliveries on the same filesystem. | No successful batch is advertised until the per-source counts and artifacts verify. |
| Replay | Apply a saved contract to a newly named drop. Compare runs by relative filename, input digest and row-count deltas. | A replay is a new batch ID. Running against the original approved drop requires its original fingerprint; a newly named drop may have different bytes. |

A **source fingerprint** is SHA-256 of the canonical JSON object mapping case-sensitive CSV basenames to their byte-level SHA-256 hashes. It changes on a rename or byte change, including newline changes. The **contract hash** is SHA-256 of the canonical field specification; delimiter is recorded and checked separately. Field names, their order, types, nullability, ID and delimiter can be compared with `diff`. Two different approval IDs can contain identical rules.

### Rules that affect results

* One explicit comma or semicolon delimiter per drop. UTF-8 with an optional BOM is accepted. Blank is exactly the empty string, not whitespace. Quoted newlines count as part of one logical record.
* The suggestion is based on counts across files. For a non-ID field, at least 95% integer-like or ISO-date-like nonempty values may suggest a typed rule. Observed leading zeros keep the suggestion as text. The first header determines the proposed field list, not a union silently assembled from incompatible sources.
* Approved rules support text, signed 64-bit integers and exact calendar-valid ISO dates. The identifier is required text and preserves leading zeros; it is **not** a uniqueness check. A required empty field, out-of-range integer or invalid date rejects that row. Malformed quoting, invalid UTF-8 or wrong row width stops the batch.
* Each accepted record carries `__batch_source` and `__batch_row`. The latter is one-based within its source and excludes the header. The same locator is used on rejection tickets. A physical line number is not interchangeable with it.

## What's on disk

~~~text
workspace/
  inbox/<drop>/                 # unchanged source bytes; sensitive
  ledger.sqlite3                # approval versions, attempts and expected hashes
  .writer.lock                  # OS-owned writer lock; do not delete to "unlock"
  .staging/                     # temporary, potentially sensitive data
  deliveries/<batch-id>/
    data.parquet                # typed accepted rows with provenance
    rejects.jsonl               # source + logical record + field/reason
    contract.json               # the approved field specification
    receipt.json                # source hashes, counts, fingerprints, artifact hashes
~~~

`verify BATCH_ID` checks the receipt against the ledger and approved contract, validates artifact digests, reopens Parquet, checks reject-ticket structure and recomputes accepted/rejected counts for each source. For every source, **input = accepted + rejected**. `verify-dir DIRECTORY` checks a detached delivery against its own receipt, not the original ledger. Neither command authenticates an untrusted publisher. Neither requires the original CSVs, nor does it re-run field conversion against the original cell values.

## If a process stops

| Observation | Operator action | Expected outcome |
|---|---|---|
| A run finished with row rejects | Inspect the tickets, then decide whether to accept the delivery. Use `run --fail-on-rejects` for a nonzero pipeline signal. | The verified delivery exists. Exit 4 deliberately does not roll it back. |
| A structural fault stopped the run | Consult the failure record, stage corrected exports in a **new drop**, and replay the approved version. | No partial delivery is advertised. The failed attempt remains queryable. |
| A run remains `running` after the writer died | Stop other writers, then run `batchlanding -w desk recover` or choose **Batch ledger → Interrupted runs & recovery**. | No published directory: mark interrupted. A published directory matching the journaled receipt and approved contract: adopt it. A suspect directory: record failure and preserve it for inspection. |
| A second writer is active | Let it finish. Do not delete lock or SQLite files. | Mutating operations serialize through an OS lock; ordinary history reads can continue. |
| A previously delivered artifact fails verification | Do not hand it downstream. Compare with a trusted backup or replay from known-good input. | Verification reports failure; it does not repair or rewrite the files. |

Recovery cleans journaled staging work; it never automatically retries a supplier drop. Keep the desk on a local disk with space for CSV capture, DuckDB staging and Parquet output. The same-volume rename protects visibility; it is not an off-machine backup, signature, or promise of durability on every filesystem. See [trust and privacy](../SECURITY.md) and [measured performance](performance.md).

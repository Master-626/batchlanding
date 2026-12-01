# Batchlanding

[简体中文](README.zh-CN.md) · [Watch the workbench](https://master-626.github.io/batchlanding/watch.html) · [Download v0.1.0](https://github.com/Master-626/batchlanding/releases/tag/v0.1.0) · [CI](https://github.com/Master-626/batchlanding/actions/workflows/ci.yml)

![Batchlanding receiving desk, showing an actual reconciled batch](docs/media/cover.png)

**Know exactly which supplier rows made it into Parquet.** Batchlanding is a local receiving desk for recurring CSV deliveries. A person reviews the field rules once; later drops can replay those rules. Each run leaves a searchable record. Each successful handoff accounts for accepted and rejected logical records **for every file**, not just the grand total.

It is designed for an analyst or data engineer who owns a recurring file handoff, not for running a public upload service or replacing a warehouse orchestrator. After installation the workbench, including its fonts and scripts, needs no internet connection.

## Start with the receiving desk

Use Python 3.11 or newer with a DuckDB 2.0.1 binary wheel for your platform. In a fresh virtual environment, download the application wheel and runtime lock from the [release](https://github.com/Master-626/batchlanding/releases/tag/v0.1.0), then:

~~~sh
python -m pip install --require-hashes -r requirements.lock
python -m pip install --no-deps ./batchlanding-0.1.0-py3-none-any.whl
batchlanding -w landing-desk serve
~~~

Open **http://127.0.0.1:8765/**. Choose **Create demo drop**, then **Inspect sources**. Look at the counts and cross-file drift. Keep the ID as nonempty text, units as an integer, and the date nullable. **Approve contract** saves a version but does not deliver data; **Run batch** is the separate publication step.

For your own files, use `batchlanding -w landing-desk import monday /path/to/export`, or copy a named folder into the workspace's inbox and refresh the desk. Import only copies local CSVs; the originals stay untouched. Use a fresh folder name for the next batch.

| What you will see in the sample | Why it matters |
|---|---|
| 12 files, including shuffled headers and one all-empty date column | Contract binding is by name. Reordered fields do not transpose values. |
| 1,200 input = 1,198 accepted + 2 rejected | Each source reconciles separately. Successful delivery can contain rejects. |
| Rejects at `batch-04.csv` record 37 and `batch-09.csv` record 14 | Tickets point to the original logical CSV record, even with quoted newlines. They do not store the bad cell value. |
| Identifier `00000001` survives | The ID is required text, not a number or a uniqueness constraint. |

[![Contract review with per-field evidence](docs/media/review.png)](docs/media/review.png)

## Replay a delivery from the CLI

From the unpacked source bundle or cloned repository, use a **new** workspace. CLI commands return JSON; command-line diagnostics go to stderr. Review the generated report before confirming. You can edit the separate spec without changing the reviewed fingerprint.

~~~sh
batchlanding -w desk-cli demo monday
batchlanding -w desk-cli inspect monday --save monday-review.json
batchlanding -w desk-cli approve monday-review.json --spec examples/warehouse.contract.json --confirm
batchlanding -w desk-cli run monday --contract v0001
batchlanding -w desk-cli verify b000001
batchlanding -w desk-cli rejects b000001
batchlanding -w desk-cli demo tuesday --variant mismatched_header
batchlanding -w desk-cli run tuesday --contract v0001
# The preceding command should exit 3. No delivery was published.
batchlanding -w desk-cli batches --status failed
batchlanding -w desk-cli demo tuesday-fixed
batchlanding -w desk-cli run tuesday-fixed --contract v0001
batchlanding -w desk-cli compare b000001 b000003
~~~

Without `--spec`, approval uses the reviewed suggestion. `diff v0001 v0002` compares two existing contract versions. A batch comparison reports right minus left; if either side failed, row deltas are unknown, not zero. Exit codes: **0** success (including ordinary row rejections), **2** invalid request/verification error, **3** recorded failed run, **4** delivered with rejects when `--fail-on-rejects` was requested.

## Inside a handoff

Each delivered batch directory contains **data.parquet**, **rejects.jsonl**, **contract.json** and **receipt.json**. The Parquet file adds `__batch_source` and `__batch_row`. The receipt includes the source names and SHA-256 hashes, per-source counts, input and contract fingerprints, and artifact hashes. To verify a copy outside the desk:

~~~sh
batchlanding verify-dir desk-cli/deliveries/b000001
~~~

This reopens Parquet and counts the reject tickets rather than trusting a green badge. Verification by batch ID also checks the receipt against the ledger. A detached receipt is *not* a signature. See [storage, recovery and trust boundaries](docs/architecture.md).

[![Local ledger with a reconciled delivery](docs/media/ledger.png)](docs/media/ledger.png)

## Install offline, integrate or reproduce

* [Install online/offline and reproduce the release](docs/installation.md) — hashed runtime wheels; the QA environment is not distributed.
* [Worked Python integration and independent fixture oracle](examples/verify_handoff.py) — run `python examples/verify_handoff.py` after installation. Use `--keep NEW_DIRECTORY` to examine the real files.
* [Ready-made synthetic Parquet handoff](https://github.com/Master-626/batchlanding/releases/download/v0.1.0/warehouse-handoff.zip) — unpack and run `batchlanding verify-dir warehouse-handoff`. [Nine annotated workbench screenshots](docs/media/README.md) show the same first-batch outcome and a corrected replay.
* [Performance measurements](docs/performance.md) — includes input shape, timing boundaries and raw trials, not a throughput guarantee.
* [Browser test and recording recipe](scripts/browser-check.md) · [Architecture and failure matrix](docs/architecture.md) · [Privacy](SECURITY.md).
* [Product boundaries and upstream context](docs/context.md). This is a review and handoff tool, not a new CSV sniffer.

MIT. The project was developed with AI assistance. All published example data is deterministic and synthetic. Screenshots and walkthrough footage were captured from the running workbench, not generated mockups.

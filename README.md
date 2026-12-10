# Batchlanding

[简体中文](README.zh-CN.md) · [Watch the workbench](https://master-626.github.io/batchlanding/watch.html) · [Download v0.1.0](https://github.com/Master-626/batchlanding/releases/tag/v0.1.0) · [CI](https://github.com/Master-626/batchlanding/actions/workflows/ci.yml)

![Batchlanding receiving desk, showing an actual reconciled batch](docs/media/cover.png)

**Know exactly which supplier rows made it into Parquet.** Batchlanding is a local receiving desk for recurring CSV deliveries. A person reviews the field rules once; later drops can replay those rules. Each run leaves a searchable record. Each successful handoff accounts for accepted and rejected logical records **for every file**, not just the grand total.

It is designed for an analyst or data engineer who owns a recurring file handoff, not for running a public upload service or replacing a warehouse orchestrator. After installation the workbench, including its fonts and scripts, needs no internet connection.

## What Batchlanding checks

| Input or rule | Behavior |
|---|---|
| Local, flat directory of UTF-8 CSVs (BOM allowed) | Inspect every source; choose comma or semicolon explicitly. Import copies the files and leaves the originals in place. |
| Approved field contract | Bind headers by exact name, preserve text and leading zeros, and validate signed 64-bit integers and calendar-valid `YYYY-MM-DD` dates. Only an empty string is null. |
| Invalid field value | Reject the whole logical record and retain a redacted ticket with its source, record number, field and reason. |
| Invalid CSV structure | Block the whole delivery on malformed quoting, duplicate/missing/unexpected headers or inconsistent row widths. |
| Completed handoff | Verify artifact hashes, the approved Parquet column names and types, and accepted/rejected counts for every source. |

The ID is required text; it does not enforce uniqueness. Decimal inference, deduplication and automatic repairs are outside the contract. Header-only files are valid and contribute zero input records.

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

### Review rejects from one supplier file

Use the exact source filename shown in the receipt or rejection tickets:

~~~sh
batchlanding -w desk-cli rejects b000001 --source batch-09.csv --offset 0 --limit 25
~~~

`--source` is an optional, case-sensitive literal match, including any spaces or brackets in the filename. The filter runs **before** `--offset` and `--limit`, so pagination counts only that file's tickets. A source with no matching tickets returns `[]`. Omitting the flag keeps the existing batch-wide JSON output. The batch is verified before tickets are returned, including empty pages.

The Python API supports the same filter without changing existing positional arguments:

~~~python
from batchlanding.ledger import Ledger

tickets = Ledger("desk-cli").rejects(
    "b000001", limit=25, offset=0, source="batch-09.csv"
)
~~~

The CLI and Python API accept limits from 0 through 1000, with a default of 100.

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

## Development checks

Use Python 3.11 or newer and install the package into the same virtual environment as the development tools. This matters because the integration tests start fresh Python processes. For an offline setup, prepare a compatible local `wheelhouse/` containing the runtime/build lockfile wheels, the tools in `requirements-dev.txt`, and their dependencies; see the [installation guide](docs/installation.md).

~~~sh
python -m venv .venv
# POSIX: . .venv/bin/activate
# PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install --no-index --find-links wheelhouse --require-hashes -r requirements.lock -r requirements-build.lock
python -m pip install --no-index --find-links wheelhouse -r requirements-dev.txt
python -m pip install --no-index --no-deps --no-build-isolation -e .
python -m ruff check .
python -m pytest
python -m unittest discover -s tests -v
python examples/verify_handoff.py
~~~

The Python checks use local synthetic files and loopback HTTP only. They require the real pinned DuckDB dependency; no external service or browser is needed. CI builds and installs the wheel, then runs Ruff, pytest, the existing unittest suite and the independent handoff oracle on Ubuntu (Python 3.11/3.14) and Windows (Python 3.12). The existing Chromium workbench check remains on Ubuntu/Python 3.11.

## 中文摘要

Batchlanding 是本地供应商 CSV 审核与 Parquet 交付工具：先检查全部文件并人工批准字段契约，再重放后续批次；坏值生成脱敏拒收票据，结构错误阻止整批交付。复验同时核对文件摘要、Parquet 字段及类型和逐文件行数。新增 `rejects --source 文件名` 可按精确、区分大小写的文件名筛选拒收，再进行分页；不传参数时保持原有输出。安装完成后运行与 Python 测试均不需要外部服务。完整中文说明见 [README.zh-CN.md](README.zh-CN.md)。

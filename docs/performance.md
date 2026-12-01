# How long did one batch take?

Three trials per size, on a Windows AMD64 workstation with a Core i7-13700H, CPython 3.12.10 and the public DuckDB 2.0.1 wheel. Each trial created a new workspace and 12 synthetic CSVs on local storage. Each record has a fixed-width text identifier, integer quantity, ISO date and quoted note; every file has one deliberately invalid quantity. These are **wall-clock medians in seconds**, not DuckDB-only timings.

| Input records | CSV bytes | Accepted / rejected | Copy into desk | Inspect | Approve | Deliver | Reverify | End to end |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,200 | 55,308 | 1,188 / 12 | 0.059 | 0.027 | 0.043 | 0.246 | 0.036 | 0.410 |
| 120,000 | 5,502,108 | 119,988 / 12 | 0.066 | 0.378 | 0.386 | 1.674 | 0.032 | 2.527 |

Approval includes rescanning the original drop and binding each header. Delivery includes hashing, conversion, staging, sorting, Parquet writing, accounting, verification and publication. Reverify is a separate read of the published handoff. End-to-end is timed directly, not the sum of separately rounded medians. Synthetic data generation, interpreter startup, human review, browser rendering, downloads and network storage are excluded; the OS file cache was not cleared. The benchmark fixture is not the two-reject warehouse tutorial.

Run on your intended hardware with the package installed:

~~~sh
python scripts/benchmark.py --rows-per-file 100 --repeats 3
python scripts/benchmark.py --rows-per-file 10000 --repeats 3
~~~

Raw trials: [small](measurements/benchmark-small.json), [large](measurements/benchmark-large.json). No peak-memory measurement or maximum supported size is asserted. Wide fields, many files, low disk space, slower media and a high reject rate can materially change the result. The desk has one writer at a time; do not derive a parallel service SLA from these measurements.

# What Batchlanding adds (and does not)

A receiving team often has to make two decisions that a successful CSV read cannot make for them: which fields are contractual, and whether this handoff accounts for every source record. The synthetic warehouse export illustrates that workflow. It is not customer evidence or a competitive benchmark.

* **DuckDB already detects CSV dialects, types and headers.** Its [CSV auto-detection guide](https://duckdb.org/docs/current/data/csv/auto_detection) describes the choices and overrides. For ad hoc exploration or a single well-understood file, DuckDB alone is usually the shorter path.
* [DuckDB issue #17452](https://github.com/duckdb/duckdb/issues/17452) reported a DATE/VARCHAR mismatch in version 1.2.2 when more files entered a multi-file read. It was reproduced and closed as completed on May 19, 2025. It motivates testing multiple source shapes, **not** a claim that today's DuckDB has the bug. Batchlanding does not patch DuckDB.
* [Frictionless Framework](https://github.com/frictionlessdata/frictionless-py) already describes, validates and transforms tabular data. Batchlanding does not compete on the breadth of constraints or on interoperability standards. Its unit of work is the supplier drop, versioned human approval, reconcilable Parquet handoff and persistent local run history.

The desk scans all selected files and presents counts rather than sample values. It does not infer a join key, de-duplicate IDs, write to object storage or schedule jobs. Keep existing orchestration and catalog systems; integrate through the CLI, Python API or verified directory.

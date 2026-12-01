# Install and verify Batchlanding

Use Python **3.11 or newer** on a machine for which the pinned DuckDB **2.0.1** has a compatible binary wheel. The Batchlanding wheel itself is pure Python. If pip cannot find a compatible DuckDB wheel, choose a supported interpreter/platform rather than ignoring the lock. No Node.js, browser driver or DuckDB CLI is required to run the app.

## Install the release

1. Download `batchlanding-0.1.0-py3-none-any.whl`, `requirements.lock` and `SHA256SUMS` from the [v0.1.0 release](https://github.com/Master-626/batchlanding/releases/tag/v0.1.0). Keep them in one directory. Check both files before installing. This single command works in PowerShell and POSIX shells; a nonzero exit means stop.

   ~~~sh
   python -c "import pathlib as p, hashlib as h, sys; sums={name:d for d,name in (s.split('  ',1) for s in p.Path('SHA256SUMS').read_text('ascii').splitlines())}; names=['requirements.lock','batchlanding-0.1.0-py3-none-any.whl']; ok=all(h.sha256(p.Path(f).read_bytes()).hexdigest()==sums[f] for f in names); print('Hash match:',ok); sys.exit(0 if ok else 1)"
   ~~~

2. Create a fresh virtual environment with `python -m venv .venv`, then activate it: POSIX shell `. .venv/bin/activate`; PowerShell `.\.venv\Scripts\Activate.ps1`. If shell activation is restricted, use the environment’s Python executable instead of `python` in each command (for example, `.\.venv\Scripts\python.exe`). The commands below assume the downloaded files are in the current directory.

   ~~~sh
   python -m pip install --require-hashes -r requirements.lock
   python -m pip install --no-index --no-deps ./batchlanding-0.1.0-py3-none-any.whl
   python -m pip check
   python -m batchlanding --version
   ~~~

3. Start the desk with `python -m batchlanding -w local-desk serve`. Open the local URL printed in the terminal. Stop with Ctrl+C. The CLI entry point `batchlanding` is equivalent to `python -m batchlanding` in this environment.

**Try it:** select **Create demo drop → Create drop → Inspect sources**. Review the ID, field rules and cross-file drift. **Approve contract** saves a version; **Run batch** creates the delivery. Open **Rejections** for the logical-record tickets, then **Verify delivery** for the receipt and file hashes. To use real inputs, run `batchlanding -w local-desk import monday /path/to/supplier-export`, then refresh the desk. Substitute an actual local directory for the example path. The browser does not accept arbitrary server paths or upload files to a cloud service.

## Air-gapped operation

On a connected machine with the **same OS, CPU architecture, Python implementation and version** as the offline target:

~~~sh
python -m pip download --require-hashes -r requirements.lock --dest wheelhouse
~~~

Transfer the downloaded `wheelhouse/` together with the release wheel, runtime lock and `SHA256SUMS`. Do not copy a virtual environment between machines. On the target, create the virtual environment, verify both release files as above, then install **without an index**:

~~~sh
python -m pip --disable-pip-version-check install --no-index --find-links wheelhouse --require-hashes -r requirements.lock
python -m pip --disable-pip-version-check install --no-index --no-deps ./batchlanding-0.1.0-py3-none-any.whl
python -m pip check
python -m batchlanding --version
~~~

The runtime does not fetch scripts, fonts or DuckDB extensions. The published walkthrough and source repository are optional online resources, not prerequisites. For a quick offline data check, unpack the optional source ZIP for this release and run `python examples/verify_handoff.py` from its root in the installed environment. It uses a private temporary desk and verifies deterministic accepted values, leading zeros, rejection counts, a blocked delivery and a replay. [Browser checks](../scripts/browser-check.md) use additional maintainer tooling.

## Rebuild from source

The published source ZIP is enough to inspect, run the tests and build a wheel. In its extracted root, install the pinned runtime/build tools and run:

~~~sh
python -m pip install --require-hashes -r requirements.lock -r requirements-build.lock
python -m build --wheel --no-isolation
python -m pip install --no-index --no-deps --find-links dist batchlanding==0.1.0
python -m unittest discover -s tests -v
python examples/verify_handoff.py
~~~

For an **offline build**, collect the build tools as well on the matching connected machine: `python -m pip download --require-hashes -r requirements.lock -r requirements-build.lock --dest wheelhouse`. On the target, add `--no-index --find-links wheelhouse` to the tool-install command. The build uses the installed backend; it does not need a fresh isolated backend download.

For the **canonical release artifacts**, use a Git checkout at tag `v0.1.0`, not an extracted ZIP. With the pinned build tools installed, run this from the repository root:

~~~sh
python scripts/build_release.py --out ../release-a
python scripts/build_release.py --out ../release-b
python -c "from pathlib import Path; import sys; ok=Path('../release-a/SHA256SUMS').read_bytes()==Path('../release-b/SHA256SUMS').read_bytes(); print('Identical manifests:',ok); sys.exit(0 if ok else 1)"
~~~

Both output directories must be new or empty. The builder reads allowed **committed blobs** from Git HEAD; uncommitted edits are intentionally not packaged. It fixes archive member order, permissions and timestamps, sets `SOURCE_DATE_EPOCH` and builds with pinned tooling. `SHA256SUMS` covers the release wheel, source ZIP, synthetic handoff ZIP and runtime lock. Compare the resulting digest of each artifact with the published manifest. Use the same Python/build/compression environment for a byte-level comparison: identical application data is a different claim from identical ZIP bytes across all toolchains.

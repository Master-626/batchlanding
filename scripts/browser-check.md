# Browser verification (maintainers)

This optional visual integration check uses an isolated synthetic workspace. Do not run it against your own inbox. Recording tools are **not** Batchlanding runtime dependencies.

1. Install Batchlanding as documented in the README. From the repository root, run `python scripts/browser-fixtures.py ./film-workspace`. The destination must not exist.
2. Serve that workspace locally as described in the README. Leave the browser server running.
3. Install Node.js, Playwright Core and Chromium for this check: `npm install --no-save --package-lock=false playwright-core@1.63.0` and `npx playwright-core install chromium`.
4. Run `node scripts/browser-check.cjs http://127.0.0.1:8765 ./film-evidence`. Output includes UI screenshots and a JSON summary; no private input files are required. Optional: set `CHROME_PATH` to a local Chrome executable. Set `RECORD_VIDEO=1` to additionally record a WebM with Playwright's FFmpeg (`npx playwright-core install ffmpeg`).

The first delivery contains two row-level rejections. A second drop fails because one source renames a field. The corrected drop restores the header and fixes the invalid integer and date, for two additional accepted records. This is a real UI test, not a simulation of HTTP responses.


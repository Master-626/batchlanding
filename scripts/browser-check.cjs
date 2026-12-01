/* Real browser-only regression tour. See browser-check.md. No API mocking or server access. */
const { chromium } = require("playwright-core");
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const base = process.argv[2],
  output = process.argv[3],
  record = process.env.RECORD_VIDEO === "1";
if (!base || !output)
  throw Error(
    "Usage: node scripts/browser-check.cjs http://127.0.0.1:8765 FRESH_OUTPUT_DIR",
  );
const origin = new URL(base).origin;
if (!["127.0.0.1", "localhost", "[::1]"].includes(new URL(base).hostname))
  throw Error("Use a loopback workspace created by browser-fixtures.py");
fs.mkdirSync(output, { recursive: true });
if (fs.existsSync(path.join(output, "steps.json")))
  throw Error("Choose a fresh evidence folder");
const vp = { width: 1440, height: 900 };
(async () => {
  const browser = await chromium.launch(
    process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {},
  );
  const context = await browser.newContext({
    viewport: vp,
    deviceScaleFactor: 1,
    reducedMotion: "reduce",
    ...(record ? { recordVideo: { dir: output, size: vp } } : {}),
  });
  const scenes = [],
    checkpoints = [],
    exceptions = [],
    external = [];
  let page;
  let t0 = 0;
  const time = () => +(performance.now() / 1000 - t0).toFixed(3);
  try {
    page = await context.newPage();
    t0 = performance.now() / 1000;
    page.setDefaultTimeout(7000);
    page.on("pageerror", (e) => exceptions.push(e.message));
    page.on("request", (r) => {
      if (new URL(r.url()).origin !== origin) external.push(r.url());
    });
    const q = (s) => page.locator(s);
    const hold = (ms) => page.waitForTimeout(record ? ms : 100);
    const scene = async (title, caption) => {
      scenes.push({ start: scenes.length ? time() : 0, title, caption });
      console.log("Scene:", title);
    };
    const shot = async (name, after = 0) => {
      await hold(after || 800);
      await page.screenshot({ path: path.join(output, name + ".png") });
      checkpoints.push({ name, at: time(), text: await q("body").innerText() });
    };
    const click = async (s) => {
      await q(s).click();
      await hold(600);
    };
    const see = async (text) => {
      await page.getByText(text, { exact: false }).first().waitFor();
    };
    const row = (name) => page.getByRole("row").filter({ hasText: name });
    const selectRow = async (name, kind) => {
      const loc = row(name).locator("select");
      await loc.selectOption(kind);
    };
    await scene(
      "Receive a supplier drop",
      "Inspect the twelve CSV files in the local inbox. Only synthetic data is shown.",
    );
    await page.goto(base, { waitUntil: "networkidle" });
    await q("#drop").selectOption("dock-a");
    await shot("receiving", 1200);
    await click("#inspect");
    await q("#approve").waitFor();
    await hold(1900);
    await scene(
      "Review the field contract",
      "Keep the zero-padded identifier as text. Require a whole number for units and an ISO date for observations.",
    );
    await selectRow("units", "integer");
    await hold(800);
    await selectRow("observed_on", "date_iso");
    await row("observed_on").locator(".field-nullable").check();
    await q("#approve").scrollIntoViewIfNeeded();
    await hold(1200);
    await shot("review", 1300);
    await scene(
      "Inspect drift across files",
      "Compare each source with the baseline. Reordered columns can bind by name; structural mismatches stop the batch.",
    );
    const drift = page
      .locator("summary")
      .filter({ hasText: "Cross-file drift" });
    await drift.click();
    await drift.evaluate((n) => n.scrollIntoView({ block: "start" }));
    await hold(1500);
    await shot("drift", 1300);
    await drift.click();
    await click("#approve");
    await q("#run").waitFor();
    await hold(1200);
    await scene(
      "Land the batch",
      "Run the approved contract. Each source accounts for its input, accepted and rejected records.",
    );
    await q("#run-drop").selectOption("dock-a");
    await click("#run");
    await q("#verify").waitFor();
    await see(/1,?198/);
    await hold(1300);
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot("ledger", 1400);
    await scene(
      "Verify and inspect rejections",
      "Recheck delivery integrity, then inspect row locations and reason codes without exposing rejected field values.",
    );
    await click("#verify");
    await hold(1350);
    await click("#reject-view");
    await see("batch-04.csv");
    await see("batch-09.csv");
    await see("invalid_integer");
    await see("invalid_date_iso");
    await shot("rejections", 1800);
    assert(
      !/pending|2025-02-30/.test(checkpoints.at(-1).text),
      "Reject pane exposed synthetic raw values",
    );
    await scene(
      "Catch a structural fault",
      "Replay the same contract on a drop with a renamed header. No partial delivery is published.",
    );
    await click("#replay");
    await q("#run-drop").selectOption("dock-b-fault");
    await hold(1000);
    await click("#run");
    await see("header_mismatch");
    await q("#replay").waitFor();
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot("fault", 2100);
    await scene(
      "Replay the corrected drop",
      "Restore the required header and correct the two invalid values. The same contract now accepts all 1,200 rows.",
    );
    await click("#replay");
    await q("#run-drop").selectOption("dock-b-corrected");
    await hold(1200);
    await click("#run");
    await q("#verify").waitFor();
    await see(/1,?200/);
    await click("#verify");
    await see("Delivery verified. Artifact digests matched");
    await hold(1300);
    await shot("corrected", 1700);
    const expectHash = checkpoints
      .at(-1)
      .text.match(/data\.parquet\s+([a-f0-9]{64})/)[1];
    const [dl] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "data.parquet", exact: true }).click(),
    ]);
    const gotHash = require("node:crypto")
      .createHash("sha256")
      .update(fs.readFileSync(await dl.path()))
      .digest("hex");
    assert.equal(gotHash, expectHash, "Browser download integrity");
    await scene(
      "Compare two deliveries",
      "Compare the first delivery with its corrected replay: two additional rows are accepted and two fewer are rejected.",
    );
    await click("#nav-history");
    const ids = await q("#batch-left option").evaluateAll((nodes) =>
      nodes.map((n) => n.value).filter(Boolean),
    );
    assert.equal(ids.length, 3);
    await q("#batch-left").selectOption(ids.at(-1));
    await q("#batch-right").selectOption(ids[0]);
    await click("#compare");
    await see("accepted +2");
    await see("rejected -2");
    await hold(1400);
    await shot("compare", 1800);
    await scene(
      "Review a contract revision",
      "Approve a second version with units stored as text. The saved diff makes that type change visible before the next replay.",
    );
    await click("#nav-review");
    await q("#drop").selectOption("dock-a");
    await click("#inspect");
    await q("#approve").waitFor();
    await selectRow("units", "text");
    await selectRow("observed_on", "date_iso");
    await row("observed_on").locator(".field-nullable").check();
    await click("#approve");
    await q("#run").waitFor();
    await click("#nav-contracts");
    await q("#contract-left").selectOption("v0001");
    await q("#contract-right").selectOption("v0002");
    await click("#diff");
    await see("1 field changes");
    await hold(1600);
    await shot("contract-diff", 1800);
    assert.equal(exceptions.length, 0, "Unhandled browser exceptions");
    assert.equal(external.length, 0, "Unexpected off-origin request");
    const report = {
      browser: browser.version(),
      viewport: vp,
      result: "passed",
      checkpoints,
      exceptions,
      external,
    };
    fs.writeFileSync(
      path.join(output, "steps.json"),
      JSON.stringify(report, null, 2),
    );
    fs.writeFileSync(
      path.join(output, "chapters.json"),
      JSON.stringify({ scenes, end: time() }, null, 2),
    );
    console.log(
      "Browser walkthrough passed (" + checkpoints.length + " checkpoints).",
    );
  } catch (e) {
    if (page) {
      await page
        .screenshot({ path: path.join(output, "failure.png") })
        .catch(() => {});
      fs.writeFileSync(
        path.join(output, "failure.txt"),
        await page
          .locator("body")
          .innerText()
          .catch(() => ""),
      );
    }
    throw e;
  } finally {
    await context.close();
    if (record && page) console.log("Video:", await page.video().path());
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});

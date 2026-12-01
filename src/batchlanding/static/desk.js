"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => Array.from(document.querySelectorAll(s));
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const opt = (v, label, selected) =>
  `<option value="${esc(v)}"${v === selected ? " selected" : ""}>${esc(label)}</option>`;
const n = (v) =>
  v === null || v === undefined ? "—" : Number(v).toLocaleString("en-US");
const fmtDate = (d) => {
  let t = new Date(d);
  return Number.isNaN(+t)
    ? "—"
    : t.toISOString().slice(0, 19).replace("T", " ") + " UTC";
};
const pill = (v, cls = "") => `<span class="pill ${cls}">${esc(v)}</span>`;
const row = (cells) => `<tr>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`;
const table = (headers, rows) =>
  `<div class="scroller"><table class="tbl"><thead><tr>${headers.map((h) => `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
const mkBtn = (id, label, cls = "") =>
  `<button type="button" id="${id}" class="${cls}">${label}</button>`;
const hook = (id, action) => {
  let el = document.getElementById(id);
  if (el)
    el.addEventListener("click", (ev) => attempt(action, ev.currentTarget));
};
const cp = (s) => JSON.parse(JSON.stringify(s));
const sx = {
  state: null,
  tab: "review",
  drop: "",
  dialect: "comma",
  inspection: null,
  spec: null,
  approved: null,
  runDrop: "",
  runContract: "",
  batch: null,
  ct: null,
  view: "sources",
  offset: 0,
  rejects: [],
  receipt: null,
  comparison: null,
  diff: null,
  filter: "",
  status: "",
  notice: null,
  busy: false,
};
let timer;
function notice(message, problem = false) {
  const box = $("#notice");
  clearTimeout(timer);
  box.textContent = message;
  box.classList.toggle("problem", problem);
  box.hidden = false;
  timer = setTimeout(() => (box.hidden = true), problem ? 10000 : 4200);
}
async function attempt(fn, btn) {
  if (sx.busy) return;
  sx.busy = true;
  let old;
  if (btn && btn.tagName === "BUTTON") {
    btn.disabled = true;
    old = btn.textContent;
    btn.textContent = "Working…";
  }
  try {
    await fn();
  } catch (e) {
    notice(e.message || "Could not complete this action.", true);
  } finally {
    sx.busy = false;
    if (old) {
      btn.textContent = old;
      btn.disabled = false;
    }
  }
}
async function request(action, body = {}, blob = false) {
  const res = await fetch("/api/" + action, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Desk-Token": sx.state.token,
    },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json();
    const er = data.error || {};
    throw Error(
      (er.message || "Request failed.") +
        (er.source ? " Source: " + er.source + "." : "") +
        (er.record !== undefined ? " Record " + er.record + "." : ""),
    );
  }
  return blob ? res.blob() : res.json();
}
async function reload() {
  let res = await fetch("/api/state", { cache: "no-store" });
  if (!res.ok)
    throw Error(
      "Could not read the workspace. Reopen the local URL printed in your terminal.",
    );
  sx.state = await res.json();
}
const rail = `<svg class="plan" viewBox="0 0 285 155" aria-hidden="true" focusable="false" xmlns="http://www.w3.org/2000/svg"><g fill="none" stroke="#7196aa" stroke-width="1.2"><path d="M5 142h270M12 148h255M30 124l28-83h120l32 83m-169 0 25-73h105l25 73M63 41l22-17h113l-23 17M70 51l20-17h91m-23 0 14-10m-60 10 13-10m-36 17 23-17m30 17 23-17M83 51v26m45-26v26"/><path d="M1 116h49l8 12h198l-21 14H48l-12-11H6M165 110h35v18m-23-18v18m-11-9h34m4-15h18v24m-4-24V95h-6v9"/></g><g fill="#ffd058"><path d="M70 78h74v22H70z"/></g><path d="M77 80v18m9-18v18m9-18v18m9-18v18m9-18v18m9-18v18m9-18v18" stroke="#9e7a2b"/><g fill="#577f94" stroke="#93b3c1"><path d="M61 106h46v19H61zm51 0h46v19h-46z"/></g><path d="M66 108v15m7-15v15m7-15v15m7-15v15m7-15v15m7-15v15m17-15v15m7-15v15m7-15v15m7-15v15m7-15v15m7-15v15" stroke="#a0b8c5"/><path d="M245 38h22m-11-11v22" stroke="#9bbccc"/><circle cx="256" cy="38" r="7" fill="none" stroke="#9bbccc"/></svg>`;
function hero(kicker, title, desc, side) {
  return `<section class="lead"><div class="text"><div class="way">${esc(kicker)}</div><h1>${esc(title)}</h1><p>${esc(desc)}</p></div>${side || rail}</section>`;
}
function metrics(items) {
  return `<div class="numstrip">${items.map(([value, title, cl]) => `<div class="metric ${cl || ""}"><strong>${n(value)}</strong><small>${esc(title)}</small></div>`).join("")}</div>`;
}
function go(tab) {
  if (location.hash !== `#${tab}`) history.replaceState(null, "", `#${tab}`);
  sx.tab = tab;
  draw();
}
function jump(id) {
  requestAnimationFrame(() => {
    let e = document.getElementById(id);
    if (e) e.scrollIntoView({ block: "start", behavior: "instant" });
  });
}
function draw() {
  for (let a of $$(".nav a")) a.removeAttribute("aria-current");
  $(`#nav-${sx.tab}`).setAttribute("aria-current", "page");
  const main = $("#main");
  if (sx.tab === "review") {
    main.innerHTML = reviewPage();
    wireReview();
  } else if (sx.tab === "history") {
    main.innerHTML = historyPage();
    wireHistory();
  } else {
    main.innerHTML = contractsPage();
    wireContracts();
  }
}
function dropOptions(selected) {
  return sx.state.drops.map((v) => opt(v, v, selected)).join("");
}
function ctOptions(selected) {
  return sx.state.contracts
    .map((v) => opt(v.id, `${v.id} / ${v.drop}`, selected))
    .join("");
}
function batchOptions(selected) {
  return sx.state.batches
    .map((v) => opt(v.id, `${v.drop} / ${v.id} / ${v.status}`, selected))
    .join("");
}
function has(key, coll) {
  return coll.includes(key);
}
function reviewPage() {
  const state = sx.state;
  const hasDrops = state.drops.length > 0;
  const ins = sx.inspection;
  const side = ins
    ? `<div class="stamp"><small>Inspection / ${esc(ins.dialect)}</small><b>${n(ins.profile.sources.length)} sources</b><small>${n(ins.profile.sources.reduce((s, i) => s + i.rows, 0))} logical records</small></div>`
    : null;
  return (
    hero(
      "Inbound operations",
      "Receiving desk",
      "Inspect a supplier drop, review its field contract and land a reconciled delivery.",
      side,
    ) +
    `<section class="section"><div class="pad"><div class="head"><div><h2>Inbound drop</h2><p>One folder, one supplier batch. Choose the delimiter used by every source.</p></div>${mkBtn("new-demo", hasDrops ? "Add demo drop" : "Create demo drop", hasDrops ? "" : "primary")}</div>${hasDrops ? `<div class="formline"><label class="grow">Drop<select id="drop">${dropOptions(sx.drop)}</select></label><label>CSV delimiter<select id="dialect">${opt("comma", "Comma (,)", sx.dialect)}${opt("semicolon", "Semicolon (;)", sx.dialect)}</select></label>${mkBtn("inspect", "Inspect sources", "dark")}</div>` : `<div class="info spacer">To start with your files, place a new folder of UTF-8 CSVs in <code>inbox/</code> inside your workspace. Then refresh this desk. Or create a synthetic warehouse drop.</div>`}</div><details class="fold"><summary>How to stage a real drop</summary><p>Copy ordinary CSV files into <code>inbox/&lt;drop-name&gt;/</code> inside the workspace used to start this server. No nested folders or links. Keep inputs unchanged during inspection and delivery. Header names and relative filenames are visible; cell values are not sampled here.</p>${mkBtn("refresh-drops", "Refresh drops", "ghost")}</details></section>` +
    (ins ? inspectionPane() : "") +
    (state.contracts.length ? runPane() : "")
  );
}
function fieldEvidence(name, ins) {
  const total = {
    integer: 0,
    iso_date: 0,
    other: 0,
    leading_zero: 0,
    empty: 0,
  };
  for (const s of ins.profile.sources) {
    const col = s.columns[name];
    if (col) for (const k of Object.keys(total)) total[k] += col[k] || 0;
  }
  return (
    [
      ["leading_zero", "padded"],
      ["integer", "integer"],
      ["iso_date", "ISO date"],
      ["other", "other"],
      ["empty", "empty"],
    ]
      .filter(([k]) => total[k])
      .map(([k, t]) => `${n(total[k])} ${t}`)
      .join(" / ") || "No observations"
  );
}
function driftSummary(d) {
  const notes = [];
  if (d.reordered) notes.push("Column order");
  if (d.added?.length) notes.push("Added: " + d.added.join(", "));
  if (d.missing?.length) notes.push("Missing: " + d.missing.join(", "));
  if (d.mixed_kinds?.length) notes.push("Mixed: " + d.mixed_kinds.join(", "));
  if (d.kind_changes?.length)
    notes.push("Kind shift: " + d.kind_changes.map((v) => v.column).join(", "));
  if (d.new_leading_zero_risk?.length)
    notes.push("Padding: " + d.new_leading_zero_risk.join(", "));
  return notes;
}
function inspectionPane() {
  const { profile, fingerprint } = sx.inspection;
  const spec = sx.spec;
  const changed = profile.sources.filter((s) => driftSummary(s.drift).length);
  const rows = spec.columns.map(
    (c, i) =>
      `<tr><td><input type="radio" name="id-field" aria-label="Use ${esc(c.name)} as ID" value="${i}" ${c.name === spec.id_column ? "checked" : ""}></td><td class="field-name">${esc(c.name)}</td><td><select class="field-type" aria-label="Type for ${esc(c.name)}" data-i="${i}" ${c.name === spec.id_column ? "disabled" : ""}>${[
        ["text", "Text"],
        ["integer", "Integer"],
        ["date_iso", "ISO date"],
      ]
        .map(([k, v]) => opt(k, v, c.type))
        .join(
          "",
        )}</select></td><td><input class="field-nullable" aria-label="Allow empty ${esc(c.name)}" data-i="${i}" type="checkbox"${c.nullable ? " checked" : ""}${c.name === spec.id_column ? " disabled" : ""}></td><td class="evidence">${esc(fieldEvidence(c.name, sx.inspection))}</td></tr>`,
  );
  return `<section class="section" id="contract-review"><div class="pad head"><div><h2>Field contract</h2><p>Review the suggestion for <b>${esc(sx.inspection.drop)}</b>. The identifier stays nonempty text, including leading zeros.</p></div>${pill("Review required", "warn")}</div>${table(["ID", "Field", "Contract type", "Allow empty", "Evidence across files"], rows)}<div class="footline"><p>Approval saves an immutable version. It does not run the batch.</p>${mkBtn("approve", "Approve contract", "primary")}</div><details id="drift" class="fold"><summary>Cross-file drift · ${n(changed.length)} of ${n(profile.sources.length)} sources flagged</summary><p>Compared with <code>${esc(profile.baseline)}</code>. Observed kinds are evidence, not a contract.</p><div class="driftlist">${profile.sources.map((s) => `<div><b>${esc(s.source)}</b> <span class="subtle">(${n(s.rows)} records)</span><br>${esc(driftSummary(s.drift).join(" · ") || "No differences flagged")}</div>`).join("")}</div></details><details class="fold"><summary>Reviewed source fingerprint</summary><p class="hash">${esc(fingerprint)}</p></details></section>`;
}
function runPane() {
  return `<section id="run-pane" class="section"><div class="pad"><div class="head"><div><h2>Dispatch a batch</h2><p>Apply a saved contract to the reviewed drop or replay it against the next delivery.</p></div>${sx.approved ? pill(sx.approved + " approved", "ok") : ""}</div><div class="formline"><label class="grow">Source drop<select id="run-drop">${dropOptions(sx.runDrop)}</select></label><label class="grow">Approved contract<select id="run-contract">${ctOptions(sx.runContract)}</select></label>${mkBtn("run", "Run batch", "dark")}</div><p class="hint">Each run creates a separate ledger entry. Structural faults stop the whole batch.</p></div></section>`;
}
function wireReview() {
  hook("new-demo", () => openDemo());
  hook("refresh-drops", async () => {
    await reload();
    draw();
    notice("Drop list refreshed.");
  });
  if ($("#drop"))
    $("#drop").onchange = (e) => {
      sx.drop = e.target.value;
      sx.inspection = null;
      sx.spec = null;
      sx.approved = null;
      draw();
    };
  if ($("#dialect"))
    $("#dialect").onchange = (e) => {
      sx.dialect = e.target.value;
      sx.inspection = null;
      sx.spec = null;
      draw();
    };
  hook("inspect", async () => {
    const drop = $("#drop").value,
      dialect = $("#dialect").value;
    sx.inspection = null;
    sx.spec = null;
    sx.approved = null;
    draw();
    const result = await request("inspect", { drop, dialect });
    sx.drop = drop;
    sx.inspection = result;
    sx.spec = cp(result.suggestion);
    draw();
    jump("contract-review");
    notice("Inspection ready. Review the proposed field types.");
  });
  for (const el of $$(".field-type"))
    el.onchange = () => (sx.spec.columns[+el.dataset.i].type = el.value);
  for (const el of $$(".field-nullable"))
    el.onchange = () => (sx.spec.columns[+el.dataset.i].nullable = el.checked);
  for (const el of $$("[name=id-field]"))
    el.onchange = () => {
      let c = sx.spec.columns[+el.value];
      sx.spec.id_column = c.name;
      c.type = "text";
      c.nullable = false;
      draw();
    };
  hook("approve", async () => {
    const ins = sx.inspection;
    const ct = await request("approve", {
      drop: ins.drop,
      dialect: ins.dialect,
      spec: sx.spec,
      fingerprint: ins.fingerprint,
    });
    sx.approved = ct.id;
    sx.runContract = ct.id;
    sx.runDrop = ins.drop;
    await reload();
    draw();
    jump("run-pane");
    notice(`Contract ${ct.id} approved. Ready to run.`);
  });
  if ($("#run-drop"))
    $("#run-drop").onchange = (e) => (sx.runDrop = e.target.value);
  if ($("#run-contract"))
    $("#run-contract").onchange = (e) => (sx.runContract = e.target.value);
  hook("run", async () => {
    const drop = $("#run-drop").value,
      contract = $("#run-contract").value;
    notice("Running batch. Keep this server open.");
    const batch = await request("run", { drop, contract });
    await reload();
    await openBatch(batch.id);
    notice(
      batch.status === "delivered"
        ? "Delivery recorded."
        : "Batch stopped. Review the failure in the ledger.",
      batch.status === "failed",
    );
  });
}
function openDemo() {
  const root = $("#dialog-root");
  let i = 1,
    drop = "warehouse";
  while (sx.state.drops.includes(drop)) drop = "warehouse-" + ++i;
  root.innerHTML = `<dialog id="demo-dialog"><h2>Stage a synthetic drop</h2><p class="hint">Create 12 warehouse CSVs locally. No existing folder is replaced.</p><div class="formline"><label>New drop name<input type="text" id="demo-name" maxlength="80" value="${esc(drop)}"></label><label>Scenario<select id="demo-variant">${[
    ["standard", "Warehouse / two row rejections"],
    ["mismatched_header", "Changed column name"],
    ["duplicate_header", "Duplicate column name"],
    ["malformed_csv", "Malformed CSV quoting"],
  ]
    .map(([k, v]) => opt(k, v, "standard"))
    .join(
      "",
    )}</select></label></div><div class="row-actions">${mkBtn("cancel-demo", "Cancel")}${mkBtn("create-demo", "Create drop", "primary")}</div><p id="demo-error" class="hint" role="status"></p></dialog>`;
  const d = $("#demo-dialog");
  d.showModal();
  $("#cancel-demo").onclick = () => d.close();
  hook("create-demo", async () => {
    const value = $("#demo-name").value;
    try {
      const r = await request("demo", {
        drop: value,
        variant: $("#demo-variant").value,
      });
      await reload();
      sx.drop = r.drop;
      sx.runDrop = r.drop;
      sx.inspection = null;
      sx.approved = null;
      d.close();
      draw();
      notice("Synthetic drop staged: " + r.drop);
    } catch (e) {
      $("#demo-error").textContent = e.message;
    }
  });
}
function statusBadge(status) {
  return pill(
    status === "delivered"
      ? "Delivered"
      : status === "failed"
        ? "Failed"
        : status === "running"
          ? "Running"
          : status,
    status === "delivered" ? "ok" : status === "failed" ? "bad" : "warn",
  );
}
function listPane() {
  const rows = sx.state.batches;
  return `<section class="section"><div class="pad barline"><h2>Recorded runs</h2><div class="row-actions"><label>Search <input type="search" id="batch-search" placeholder="Drop, batch or contract" value="${esc(sx.filter)}"></label><label>Status <select id="status">${[
    ["", "All statuses"],
    ["delivered", "Delivered"],
    ["failed", "Failed"],
    ["running", "Running"],
  ]
    .map(([k, v]) => opt(k, v, sx.status))
    .join(
      "",
    )}</select></label></div></div><div id="batch-list">${batchList()}</div></section>`;
}
function batchList() {
  let filtered = sx.state.batches.filter(
    (v) =>
      (!sx.status || v.status === sx.status) &&
      [v.drop, v.id, v.contract_id].some((s) =>
        s.toLowerCase().includes(sx.filter.toLowerCase()),
      ),
  );
  if (!filtered.length)
    return `<p class="empty">${sx.state.batches.length ? "No runs match these filters." : "No runs recorded. Inspect a drop on the review desk, approve its contract, then run the batch."}</p>`;
  return table(
    [
      "Run",
      "Drop",
      "Contract",
      "Status",
      "Accepted",
      "Rejected",
      "Started (UTC)",
    ],
    filtered.map((v) =>
      row([
        `<button class="listbutton pick-batch" data-id="${esc(v.id)}">${esc(v.id)}</button>`,
        esc(v.drop),
        `<code>${esc(v.contract_id)}</code>`,
        statusBadge(v.status),
        n(v.totals?.accepted),
        n(v.totals?.rejected),
        esc(fmtDate(v.created_at).replace(" UTC", "")),
      ]),
    ),
  );
}
function historyPage() {
  if (sx.batch) return detailPage();
  const state = sx.state;
  return (
    hero(
      "Workspace records",
      "Batch ledger",
      "Find a run, trace its sources or compare two deliveries without opening their raw records.",
    ) +
    listPane() +
    (state.batches.length >= 2 ? comparePane(false) : "") +
    `<details class="section"><summary class="pad">Interrupted runs &amp; recovery</summary><div class="detailed"><p>If the server stopped during a run, reconcile abandoned entries against the files actually published. Already finished deliveries are not changed.</p><div class="row-actions">${mkBtn("recover", "Recover interrupted runs")}</div></div></details>`
  );
}
function contractCard(c) {
  let spec = c.spec;
  return `<section id="contract-detail" class="section"><div class="pad head"><div><h2>Contract ${esc(c.id)}</h2><p>Approved on ${esc(c.drop)} · ${esc(fmtDate(c.created_at))}</p></div>${mkBtn("use-contract", "Use this version", "dark")}</div>${table(
    ["Field", "Type", "Empty values", "Identifier"],
    spec.columns.map((x) =>
      row([
        `<code>${esc(x.name)}</code>`,
        esc(x.type),
        x.nullable ? "Allowed" : "Not allowed",
        x.name === spec.id_column ? pill("Text ID", "ok") : "—",
      ]),
    ),
  )}<details class="fold"><summary>Fingerprint and delimiter</summary><p>Source set: <code class="hash">${esc(c.fingerprint)}</code><br>Contract: <code class="hash">${esc(c.sha256)}</code><br>Delimiter: ${esc(c.dialect)}</p></details></section>`;
}
function contractsPage() {
  let rows = sx.state.contracts;
  return (
    hero(
      "Version control",
      "Contract shelf",
      "Review approved versions, compare field rules and replay a contract without changing it.",
    ) +
    `<section class="section"><div class="pad head"><div><h2>Approved versions</h2><p>Each version is immutable and tied to the reviewed source fingerprint.</p></div>${pill(n(rows.length) + " versions")}</div>${
      rows.length
        ? table(
            ["Version", "Reviewed drop", "Delimiter", "Approved (UTC)"],
            rows.map((c) =>
              row([
                `<button class="listbutton pick-contract" data-id="${esc(c.id)}">${esc(c.id)}</button>`,
                esc(c.drop),
                esc(c.dialect),
                esc(fmtDate(c.created_at).replace(" UTC", "")),
              ]),
            ),
          )
        : `<p class="empty">No contracts approved. Open the Review desk to inspect your first drop.</p>`
    }</section>${sx.ct ? contractCard(sx.ct) : ""}${rows.length >= 2 ? comparePane(true) : ""}`
  );
}
const delta = (v) => (v > 0 ? "+" + n(v) : n(v));
function comparePane(isContract) {
  const data = isContract ? sx.diff : sx.comparison;
  const label = isContract ? "contract" : "batch";
  const entries = isContract ? sx.state.contracts : sx.state.batches;
  const options = isContract ? ctOptions : batchOptions;
  return `<section class="section" id="${label}-compare-pane"><div class="pad"><h2>${isContract ? "Version differences" : "Compare batches"}</h2><p class="hint">${isContract ? "See exactly which field rules changed between approvals." : "Deltas show the comparison run minus the baseline. A failed run is never treated as zero rows."}</p><div class="formline"><label class="grow">Baseline<select id="${label}-left">${options(data?.left ?? entries[1].id)}</select></label><label class="grow">Comparison<select id="${label}-right">${options(data?.right ?? entries[0].id)}</select></label>${mkBtn(isContract ? "diff" : "compare", isContract ? "Compare versions" : "Compare runs", "dark")}</div></div>${data ? (isContract ? diffResult(data) : comparisonResult(data)) : ""}</section>`;
}
function comparisonResult(d) {
  const rows = Object.entries(d.by_source);
  return `<div id="compare-result"><div class="callout ${d.delta ? "good" : ""}">${esc(d.left)} → ${esc(d.right)}. ${d.contract_changed ? "Different contract versions." : "Same contract version."} ${d.status_changed ? "Run status changed." : "Run status unchanged."} ${d.delta ? "" : "Row deltas need two completed deliveries."}</div>${
    d.delta
      ? `<div class="detailed"><h3>Row differences</h3><div class="meta">${["input", "accepted", "rejected"].map((k) => `<span>${esc(k)} <b>${delta(d.delta[k])}</b></span>`).join("")}</div></div>${table(
          ["Source", "Input bytes", "Δ Input", "Δ Accepted", "Δ Rejected"],
          rows.map(([s, c]) =>
            row([
              esc(s),
              pill(c.change, c.change === "unchanged" ? "" : "warn"),
              delta(c.delta.input),
              delta(c.delta.accepted),
              delta(c.delta.rejected),
            ]),
          ),
        )}`
      : ""
  }</div>`;
}
function rule(c) {
  return c.type + (c.nullable ? " / nullable" : " / required");
}
function diffResult(d) {
  const changes = [
    ...d.added.map((s) => [s, "Added", "—", "New field"]),
    ...d.removed.map((s) => [s, "Removed", "Removed field", "—"]),
    ...d.changed.map((c) => [c.name, "Updated", rule(c.before), rule(c.after)]),
  ];
  return `<div id="diff-result"><div class="callout ${changes.length || d.id_changed || d.dialect_changed || d.reordered ? "" : "good"}">${esc(d.left)} → ${esc(d.right)}: ${n(changes.length)} field changes. Identifier ${d.id_changed ? "changed" : "unchanged"}; delimiter ${d.dialect_changed ? "changed" : "unchanged"}; field order ${d.reordered ? "changed" : "unchanged"}.</div>${
    changes.length
      ? table(
          ["Field", "Change", "Before", "After"],
          changes.map((c) => row(c.map(esc))),
        )
      : ""
  }</div>`;
}
function detailPage() {
  const b = sx.batch,
    t = b.totals;
  let delivered = b.status === "delivered";
  const side = `<div class="stamp"><small>Run / ${esc(b.id)}</small><b>${esc(b.status === "delivered" ? "Delivered" : b.status === "failed" ? "Stopped" : "In progress")}</b><small>Contract ${esc(b.contract_id)}</small></div>`;
  return (
    `<div class="workflow">${mkBtn("back-ledger", "Batch ledger", "ghost")}<span class="sep">/</span><b>${esc(b.id)}</b></div>` +
    hero(
      "Batch waybill",
      b.drop,
      `${fmtDate(b.created_at)} · Source-to-delivery record`,
      side,
    ) +
    `<section class="section" id="batch-detail"><div class="pad head wrap-head"><div><h2>${delivered ? "Delivery reconciliation" : b.status === "failed" ? "Batch stopped" : "Run in progress"}</h2><p>${delivered ? "Every input record is counted once, by source, as accepted or rejected." : b.status === "failed" ? "No verified delivery was committed for this batch." : "Refresh the ledger after the writer finishes. If interrupted, use recovery."}</p></div><div class="row-actions">${delivered ? mkBtn("verify", "Verify delivery", "primary") : ""}${mkBtn("replay", "Replay contract")}</div></div>` +
    (delivered
      ? metrics([
          [t.input, "Input records"],
          [t.accepted, "Accepted", "accept"],
          [t.rejected, "Rejected", "reject"],
          [Object.keys(b.by_source).length, "Source files"],
        ]) +
        `<div class="tabs" aria-label="Batch detail views">${[
          ["sources", "Sources"],
          ["reject", "Rejections"],
          ["receipt", "Receipt & files"],
        ]
          .map(
            ([k, v]) =>
              `<button type="button" id="${k}-view" aria-pressed="${sx.view === k}">${v}</button>`,
          )
          .join("")}</div>${detailTab()}`
      : b.error
        ? `<div class="callout error"><b>${esc(b.error.message)}</b><br><code>${esc(b.error.code)}</code>${b.error.source ? " · " + esc(b.error.source) : ""}${b.error.record !== undefined ? " · record " + esc(b.error.record) : ""}</div><div class="detailed"><h4>Correct and replay</h4><p>Stage corrected CSVs in a new drop folder. Choose Replay contract and select that drop. This failed entry stays in your history.</p></div>`
        : "") +
    `</section>`
  );
}
function detailTab() {
  const b = sx.batch;
  if (sx.view === "sources")
    return table(
      ["Source file", "Input", "Accepted", "Rejected", "Input SHA-256"],
      Object.entries(b.by_source).map(([name, x]) =>
        row([
          `<code>${esc(name)}</code>`,
          n(x.input),
          n(x.accepted),
          x.rejected ? pill(n(x.rejected), "warn") : n(0),
          `<details><summary class="minihash" aria-label="Show complete digest for ${esc(name)}">${esc(x.input_sha256.slice(0, 12))}…</summary><code class="hash">${esc(x.input_sha256)}</code></details>`,
        ]),
      ),
    );
  if (sx.view === "reject") {
    let lim = 25,
      arr = sx.rejects;
    return `<div class="detailed"><h3>Rejected records</h3><p>Logical record numbers are one-based within each CSV, excluding its header. Raw rejected values are never shown.</p></div>${
      arr.length
        ? table(
            ["Source", "Logical record", "Field", "Reason"],
            arr.flatMap((v) =>
              v.issues.map((i) =>
                row([
                  `<code>${esc(v.source)}</code>`,
                  n(v.record),
                  esc(i.field ?? "—"),
                  pill(i.reason, "warn"),
                ]),
              ),
            ),
          )
        : `<p class="empty">No rejected records for this delivery.</p>`
    }${b.totals.rejected > lim ? `<div class="pager">${sx.offset ? mkBtn("prev-page", "Previous") : ""}<span>${n(sx.offset + 1)}–${n(sx.offset + arr.length)} of ${n(b.totals.rejected)}</span>${sx.offset + arr.length < b.totals.rejected ? mkBtn("next-page", "Next") : ""}</div>` : ""}`;
  }
  let receipt = sx.receipt;
  return `<div class="detailed">${receipt ? `<div class="callout good"><b>Delivery verified.</b> Artifact digests matched the local receipt and all per-source row counts reconciled.</div>` : `<div class="info">Verify this delivery to check its artifacts and reconcile the saved row counts again.</div>`}<h4 class="subhead">Delivery folder</h4><code>${esc(b.delivery)}</code><h4>Receipt SHA-256</h4><p class="hash">${esc(b.receipt_sha256)}</p><h4>Source fingerprint</h4><p class="hash">${esc(b.fingerprint)}</p>${
    receipt
      ? `<h4>Artifact checksums</h4>${Object.entries(receipt.artifacts)
          .map(
            ([k, v]) =>
              `<p><code>${esc(k)}</code> <span class="hash">${esc(v)}</span></p>`,
          )
          .join("")}`
      : ""
  }<p class="download-note">Downloads recheck integrity. Parquet includes all accepted source values. For large files, use the delivery folder directly.</p><div class="row-actions">${["receipt.json", "contract.json", "rejects.jsonl", "data.parquet"].map((f) => `<button class="download" data-file="${f}">${f}</button>`).join("")}</div></div>`;
}
async function openBatch(id) {
  sx.batch = await request("batch", { id });
  sx.view = "sources";
  sx.offset = 0;
  sx.receipt = null;
  sx.rejects = [];
  go("history");
  window.scrollTo(0, 0);
}
async function showRejects(offset = 0) {
  sx.rejects = await request("rejects", { id: sx.batch.id, limit: 25, offset });
  sx.offset = offset;
  sx.view = "reject";
  draw();
}
function wirePicks() {
  for (const e of $$(".pick-batch"))
    e.onclick = () => attempt(() => openBatch(e.dataset.id), e);
}
function wireHistory() {
  wirePicks();
  if ($("#batch-search"))
    $("#batch-search").oninput = (e) => {
      sx.filter = e.target.value;
      $("#batch-list").innerHTML = batchList();
      wirePicks();
    };
  if ($("#status"))
    $("#status").onchange = (e) => {
      sx.status = e.target.value;
      draw();
    };
  hook("back-ledger", async () => {
    sx.batch = null;
    await reload();
    draw();
    window.scrollTo(0, 0);
  });
  hook("verify", async () => {
    sx.receipt = null;
    try {
      sx.receipt = await request("verify", { id: sx.batch.id });
      sx.view = "receipt";
      draw();
      notice("Delivery verified.");
    } catch (e) {
      sx.view = "receipt";
      draw();
      throw e;
    }
  });
  hook("reject-view", () => showRejects());
  hook("prev-page", () => showRejects(Math.max(0, sx.offset - 25)));
  hook("next-page", () => showRejects(sx.offset + 25));
  hook("sources-view", () => {
    sx.view = "sources";
    draw();
  });
  hook("receipt-view", () => {
    sx.view = "receipt";
    draw();
  });
  hook("replay", () => {
    sx.runContract = sx.batch.contract_id;
    sx.runDrop = sx.batch.drop;
    go("review");
    jump("run-pane");
  });
  hook("compare", async () => {
    sx.comparison = await request("compare", {
      left: $("#batch-left").value,
      right: $("#batch-right").value,
    });
    draw();
    jump("batch-compare-pane");
  });
  hook("recover", async () => {
    const r = await request("recover");
    await reload();
    draw();
    notice(
      `Recovery checked the ledger: ${r.length} interrupted run(s) resolved.`,
    );
  });
  for (const e of $$(".download"))
    e.onclick = () =>
      attempt(async () => {
        const file = e.dataset.file,
          blob = await request(
            "download",
            { id: sx.batch.id, artifact: file },
            true,
          ),
          url = URL.createObjectURL(blob),
          a = document.createElement("a");
        a.href = url;
        a.download = file;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
      }, e);
}
function wireContracts() {
  for (const e of $$(".pick-contract"))
    e.onclick = () =>
      attempt(async () => {
        sx.ct = await request("contract", { id: e.dataset.id });
        draw();
        jump("contract-detail");
      }, e);
  hook("diff", async () => {
    sx.diff = await request("diff", {
      left: $("#contract-left").value,
      right: $("#contract-right").value,
    });
    draw();
    jump("contract-compare-pane");
  });
  hook("use-contract", () => {
    sx.runContract = sx.ct.id;
    sx.runDrop = sx.ct.drop;
    go("review");
    jump("run-pane");
  });
}
for (const e of $$(".nav a, .brand"))
  e.onclick = (ev) => {
    ev.preventDefault();
    if (sx.busy) return;
    attempt(async () => {
      await reload();
      let tab = e.hash.slice(1);
      if (tab === "history") sx.batch = null;
      go(tab);
      window.scrollTo(0, 0);
    });
  };
window.addEventListener("hashchange", () => {
  const key = location.hash.slice(1);
  if (["review", "history", "contracts"].includes(key) && sx.state) {
    sx.batch = null;
    go(key);
  }
});
(async () => {
  try {
    await reload();
    let initial = location.hash.slice(1);
    go(
      ["review", "history", "contracts"].includes(initial) ? initial : "review",
    );
  } catch (e) {
    $("#main").textContent = e.message;
  }
})();

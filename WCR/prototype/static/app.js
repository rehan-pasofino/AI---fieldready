/* WCR demo — wizard logic. Vanilla JS + fetch against the local FastAPI. */

const S = {
  projects: [], project: null, report: null, gate: null,
  step: 1, unlocked: 1, tasks: [],
};

/* ---------------------------------------------------------------- utils */
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

async function api(path, opts = {}) {
  if (opts.json !== undefined) {
    opts.body = JSON.stringify(opts.json);
    opts.headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
    delete opts.json;
  }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

function toast(msg, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  $("toasts").appendChild(t);
  setTimeout(() => t.remove(), err ? 6000 : 3200);
}

function icons() { if (window.lucide) lucide.createIcons(); }

function fmtISO(iso) {
  if (!iso) return "—";
  const d = new Date(iso + "T00:00:00");
  return `${d.getMonth() + 1}/${d.getDate()}/${d.getFullYear()}`;
}
function fmtShort(iso) {
  if (!iso) return "—";
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString("en-US", { month: "numeric", day: "numeric", year: "2-digit" });
}

/* ---------------------------------------------------------------- boot */
window.addEventListener("DOMContentLoaded", async () => {
  const today = new Date();
  $("topWeek").innerHTML =
    today.toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric", year: "numeric" }) +
    "<br><b>Reports compile Thursday · send Friday</b>";
  const health = await api("/api/health").catch(() => ({ problems: ["Backend unreachable"] }));
  (health.problems || []).forEach((p) => toast(p, true));
  await loadProjects();
  icons();
});

async function loadProjects() {
  S.projects = await api("/api/projects");
  renderRail();
  if (!S.projects.length) { show("empty"); return; }
  if (!S.project) selectProject(S.projects[0].id);
}

function renderRail() {
  $("rail").innerHTML = S.projects.map((p) => `
    <button class="proj ${S.project && S.project.id === p.id ? "active" : ""}" onclick="selectProject(${p.id})">
      <span class="pn">${esc(p.name.replace(/^[A-Z]{2}-\d{2}-\d{3}\s*/, ""))}</span>
      <span class="pm">${esc(p.number)} · ${esc(p.pm)}</span>
      <span class="chip ${p.last_generated ? "sent" : "due"}">${p.last_generated ? "GENERATED " + fmtShort(p.last_generated) : "REPORT DUE"}</span>
    </button>`).join("");
}

function show(section) {
  ["empty", "newProj", "work"].forEach((s) => $(s).classList.toggle("hide", s !== section));
}

/* ---------------------------------------------------------------- project */
async function selectProject(id) {
  S.project = await api(`/api/projects/${id}`);
  S.report = await api(`/api/projects/${id}/report?week_ending=${S.project.week_ending}`);
  S.tasks = S.project.latest_sync ? await api(`/api/projects/${id}/tasks`) : [];
  renderRail();
  show("work");
  $("crumb").textContent = `PROJECTS / ${S.project.number}`;
  $("projTitle").textContent = `${S.project.name} — Weekly Client Report`;
  const ws = new Date(S.project.week_ending + "T00:00:00");
  ws.setDate(ws.getDate() - 6);
  $("weekline").innerHTML =
    `Week of <b>${ws.toLocaleDateString("en-US")}</b> thru <b>${fmtISO(S.project.week_ending)}</b>` +
    ` · client: <b>${esc((S.project.clients || [])[0] || "—")}</b>`;
  S.unlocked = S.project.latest_sync ? 4 : 1;
  go(1);
  renderStep1();
  if (S.project.latest_sync) { renderStep2(); renderStep3(); }
  icons();
}

function go(n) {
  if (n > S.unlocked) return;
  S.step = n;
  for (let i = 1; i <= 5; i++) {
    $("p" + i).classList.toggle("hide", i !== n);
    const b = $("s" + i + "btn");
    b.classList.toggle("now", i === n);
    b.classList.toggle("done", i < n);
    b.disabled = i > S.unlocked;
  }
  if (n === 4) renderGate();
  window.scrollTo({ top: 0, behavior: "smooth" });
}
function unlockThrough(n) { S.unlocked = Math.max(S.unlocked, n); go(S.step); }

/* ---------------------------------------------------------------- new project */
function openNewProject() { show("newProj"); }
function closeNewProject() { show(S.projects.length ? "work" : "empty"); }

async function createProject() {
  const val = (id) => $(id).value.trim();
  try {
    const body = {
      name: val("npName"), number: val("npNumber"), initials: val("npInitials"),
      clients: val("npClients").split(",").map((s) => s.trim()).filter(Boolean),
      pe: { title: "Project Executive", name: val("npPeName"), phone: val("npPePhone"), email: val("npPeEmail") },
      pm: { title: "Project Manager", name: val("npPmName"), phone: val("npPmPhone"), email: val("npPmEmail") },
      super: { title: "Superintendent", name: val("npSuName"), phone: val("npSuPhone"), email: val("npSuEmail") },
    };
    const { id } = await api("/api/projects", { method: "POST", json: body });
    toast("Project created — now sync its schedule");
    await loadProjects();
    selectProject(id);
  } catch (e) { toast(e.message, true); }
}

/* ================================================================ STEP 1 */
function renderStep1() {
  const sync = S.project.latest_sync;
  $("p1").innerHTML = `
  <div class="card">
    <h3><i data-lucide="calendar-sync"></i>This week's schedule <span class="tag auto">SYNCED — .MPP UPLOAD (ACC LATER)</span></h3>
    <p class="sub">Drop the MS Project file. Milestones, task lists, and the schedule table all
      derive from it — nothing is retyped.${sync ? ` Last sync: <b>${esc(sync.filename)}</b> · ${sync.n_tasks} tasks${sync.is_baseline ? " · baseline snapshot stored" : ""}.` : ""}</p>
    <div class="drop" id="drop">
      <div class="big">${sync ? "Re-sync the schedule" : "Pull schedule for this project"}</div>
      <div class="fmt">drop an .mpp / MSPDI .xml here, or</div>
      <button class="btn primary" onclick="$('schedFile').click()"><i data-lucide="upload"></i>Choose schedule file</button>
      <input type="file" id="schedFile" accept=".mpp,.xml,.mpx" class="hide" onchange="uploadSchedule(this.files[0])">
    </div>
    <div class="parse hide" id="parse"></div>
    <div id="msSetup"></div>
    <div class="hide" id="p1next" style="margin-top:16px">
      <button class="btn primary" onclick="go(2)">Review what changed <i data-lucide="arrow-right"></i></button>
    </div>
  </div>`;
  const drop = $("drop");
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault(); drop.classList.remove("over");
    if (e.dataTransfer.files[0]) uploadSchedule(e.dataTransfer.files[0]);
  });
  if (sync) { $("p1next").classList.remove("hide"); maybeMilestoneSetup(); }
  icons();
}

async function uploadSchedule(file) {
  if (!file) return;
  const parse = $("parse");
  parse.classList.remove("hide");
  parse.innerHTML = `<div class="row"><i data-lucide="loader-2" class="spin lucide"></i>Reading ${esc(file.name)} — MPXJ parser…</div>`;
  icons();
  try {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("week_ending", S.project.week_ending);
    const r = await api(`/api/projects/${S.project.id}/sync`, { method: "POST", body: fd });
    S.project = await api(`/api/projects/${S.project.id}`);
    S.tasks = await api(`/api/projects/${S.project.id}/tasks`);
    S.report = await api(`/api/projects/${S.project.id}/report?week_ending=${r.week_ending}`);
    let rows = `
      <div class="row"><span class="dot"></span>Read from upload — <b>&nbsp;${esc(file.name)}</b></div>
      <div class="row"><span class="dot"></span>${r.n_tasks} tasks read · ${r.n_done} complete · ${r.n_tasks - r.n_done} remaining</div>
      <div class="row"><span class="dot"></span>Current-week and upcoming-week task lists computed</div>`;
    r.moved_milestones.forEach((m) => {
      rows += `<div class="row"><span class="dot o"></span><b>${esc(m.label)}</b>&nbsp;moved ${m.days > 0 ? "+" : ""}${m.days} days
        (${fmtShort(m.from)} → ${fmtShort(m.to)}) — flagged for the gate</div>`;
    });
    r.stale_summaries.forEach((s) => {
      rows += `<div class="row"><span class="dot a"></span>Stale rollup in the file: “${esc(s.name)}” says ${fmtShort(s.finish)} but its work runs to ${fmtShort(s.should_be)}</div>`;
    });
    parse.innerHTML = rows;
    renderStep2(); renderStep3();
    unlockThrough(4);
    $("p1next").classList.remove("hide");
    maybeMilestoneSetup();
    renderRail();
    icons();
  } catch (e) {
    parse.innerHTML = `<div class="row"><span class="dot" style="background:var(--red-500)"></span>${esc(e.message)}</div>`;
  }
}

/* ---- one-time milestone tagging (project setup, §4 step 4) ---- */
function maybeMilestoneSetup() {
  const boxEl = $("msSetup");
  if (S.project.milestone_tags.length || !S.tasks.length) { boxEl.innerHTML = ""; return; }
  const rows = S.tasks.map((t) => `
    <div class="msrow ${t.is_summary ? "summary" : ""}">
      ${t.is_summary ? '<span style="width:16px"></span>' : `<input type="checkbox" id="mst${t.id}" onchange="$('msl${t.id}').style.display=this.checked?'':'none'">`}
      <span class="mid">#${t.id}</span><span class="mn">${esc(t.name)}</span>
      <span class="mf">${fmtShort(t.finish)}</span>
      ${t.is_summary ? "" : `<input type="text" id="msl${t.id}" value="${esc(t.name)}" style="display:none" aria-label="Milestone label">`}
    </div>`).join("");
  boxEl.innerHTML = `
    <h3 style="margin-top:22px"><i data-lucide="milestone"></i>Tag the milestones <span class="tag once">SET ONCE — DATES REFRESH EVERY SYNC</span></h3>
    <p class="sub">Pick the 6–7 tasks the client watches. Their dates become pointers — the report
      can never again contradict the schedule. “Orig. Sched” freezes from this first sync.</p>
    <div class="mspick">${rows}</div>
    <div class="row-end"><button class="btn primary" onclick="saveMilestones()">Save milestones</button></div>`;
  icons();
}

async function saveMilestones() {
  const tags = S.tasks
    .filter((t) => !t.is_summary && $("mst" + t.id)?.checked)
    .map((t) => ({ task_id: t.id, label: $("msl" + t.id).value.trim() || t.name }));
  if (!tags.length) { toast("Pick at least one milestone task", true); return; }
  await api(`/api/projects/${S.project.id}/milestones`, { method: "PUT", json: { tags } });
  S.project = await api(`/api/projects/${S.project.id}`);
  toast(`${tags.length} milestones tagged — orig. dates frozen`);
  $("msSetup").innerHTML = "";
  renderStep2();
  icons();
}

/* ================================================================ STEP 2 */
function renderStep2() {
  const byId = Object.fromEntries(S.tasks.map((t) => [t.id, t]));
  const actuals = S.project.milestone_actuals || {};
  const msRows = S.project.milestone_tags.map((tag) => {
    const t = byId[tag.task_id];
    const actual = actuals[String(tag.task_id)];
    const orig = tag.orig_date, sched = t?.finish;
    let when, pill;
    if (actual) { when = `<span class="new">${fmtShort(actual)}</span>`; pill = '<span class="pill done">COMPLETE</span>'; }
    else if (!t) { when = "—"; pill = '<span class="pill hot">TASK MISSING</span>'; }
    else {
      const delta = Math.round((new Date(sched) - new Date(orig)) / 86400000);
      when = delta > 0
        ? `<span class="old">${fmtShort(orig)}</span> <span class="new moved">${fmtShort(sched)}</span>`
        : `<span class="new">${fmtShort(sched)}</span>`;
      pill = delta > 0 ? `<span class="pill flag">MOVED +${delta}d</span>` : '<span class="pill wait">ON PLAN</span>';
    }
    return `<tr><td>${esc(tag.label)}</td><td><span class="taskref">TASK #${tag.task_id}</span></td>
      <td>${fmtShort(orig)}</td><td>${when}</td><td>${pill}</td></tr>`;
  }).join("");

  $("p2").innerHTML = `
  <div class="card">
    <h3><i data-lucide="milestone"></i>Milestones <span class="tag auto">POINTERS — NEVER RETYPED</span></h3>
    <p class="sub">Each milestone points at a schedule task by ID; dates refresh from every sync.
      A moved milestone shows its old date struck through — the report can no longer contradict the schedule behind it.</p>
    <table><thead><tr><th>Milestone</th><th>Linked task</th><th>Orig. sched</th><th>Sched + delays</th><th></th></tr></thead>
    <tbody>${msRows || '<tr><td colspan="5" class="sub">No milestones tagged yet — tag them in Step 1.</td></tr>'}</tbody></table>
  </div>
  <div class="card">
    <h3><i data-lucide="list-checks"></i>Current week tasks <span class="tag auto">PRE-FILLED — EDIT, ADD, REMOVE</span></h3>
    <p class="sub">Seeded from the schedule for the report week. Untick what didn't happen, remove what
      shouldn't print, add field work the schedule doesn't know about.</p>
    <div id="cwList">${lineRows("current_week")}</div>
    <div class="addrow">
      <input type="text" id="cwAdd" placeholder="Add a task the schedule doesn't have — e.g. 'Touch up paint at reception'"
        onkeydown="if(event.key==='Enter')addLine('current_week','cwAdd')">
      <button class="btn ghost small" onclick="addLine('current_week','cwAdd')">+ Add</button>
    </div>
  </div>
  <div class="card">
    <h3><i data-lucide="calendar-arrow-up"></i>Upcoming week <span class="tag auto">LOOKAHEAD — EDIT, ADD, REMOVE</span></h3>
    <div id="upList">${lineRows("upcoming_week")}</div>
    <div class="addrow">
      <input type="text" id="upAdd" placeholder="Add an upcoming item — e.g. 'Confirm OFCI fixture delivery'"
        onkeydown="if(event.key==='Enter')addLine('upcoming_week','upAdd')">
      <button class="btn ghost small" onclick="addLine('upcoming_week','upAdd')">+ Add</button>
    </div>
  </div>
  <button class="btn primary" onclick="go(3)">Looks right — add field notes <i data-lucide="arrow-right"></i></button>`;
  icons();
}

function lineRows(key) {
  return (S.report[key] || []).map((l, i) => {
    if (l.removed) return "";
    const user = l.source === "user";
    return `<div class="ck">
      <input type="checkbox" ${l.checked !== false ? "checked" : ""} onchange="toggleLine('${key}',${i},this.checked)">
      <span class="t">${esc(l.text)}
        <span class="d ${user ? "userd" : ""}">${user ? "added by you" : esc(l.detail || "")}</span></span>
      <button class="btn ghost small" onclick="removeLine('${key}',${i})" aria-label="Remove">×</button>
    </div>`;
  }).join("") || '<p class="sub">Nothing in this window from the schedule.</p>';
}

async function patchReport(fields) {
  await api(`/api/reports/${S.report.id}`, { method: "PATCH", json: fields });
}
async function toggleLine(key, i, checked) {
  S.report[key][i].checked = checked;
  await patchReport({ [key]: S.report[key] });
}
async function removeLine(key, i) {
  const l = S.report[key][i];
  if (l.source === "user") S.report[key].splice(i, 1);
  else l.removed = true;                      // tombstone — survives re-sync
  await patchReport({ [key]: S.report[key] });
  renderStep2(); go(S.step);
}
async function addLine(key, inputId) {
  const inp = $(inputId), v = inp.value.trim();
  if (!v) return;
  S.report[key].push({ text: v, source: "user", checked: true, removed: false });
  await patchReport({ [key]: S.report[key] });
  inp.value = "";
  renderStep2(); go(S.step);
}

/* ================================================================ STEP 3 */
function renderStep3() {
  const del = S.report.delay_log || [];
  const totals = { weather: 0, other: 0 };
  del.forEach((e) => totals[e.kind] += Number(e.days));
  const thisWeek = del.filter((e) => e.week_ending === S.report.week_ending);
  const cos = S.report.change_orders || [];
  const coTotal = cos.reduce((a, c) => a + (parseFloat(String(c.cost).replace(/,/g, "")) || 0), 0);

  $("p3").innerHTML = `
  <div class="card">
    <h3><i data-lucide="pen-line"></i>Field narrative <span class="tag you">YOUR WORDS — THE PART SOFTWARE CAN'T WRITE</span></h3>
    <label class="fl">Notes on current week
      <textarea rows="2" id="narr" onblur="patchReport({narrative:this.value})">${esc(S.report.narrative || "")}</textarea></label>
    <label class="fl">Needed from client</label>
    <div id="nfcList">${(S.report.needed_from_client || []).map((n, i) => `
      <div class="ck ${n.urgent ? "redline" : ""}">
        <input type="checkbox" ${n.urgent ? "checked" : ""} title="Urgent — renders red" onchange="nfcUrgent(${i},this.checked)">
        <span class="t" style="${n.urgent ? "color:var(--red-500);font-weight:600" : ""}">${esc(n.text)}
          <span class="d">${n.urgent ? "URGENT — renders red on the report" : "tick to mark urgent"}</span></span>
        <button class="btn ghost small" onclick="nfcRemove(${i})">×</button>
      </div>`).join("")}</div>
    <div class="addrow">
      <input type="text" id="nfcAdd" placeholder="e.g. 'Decorative light fixtures (holding up final inspection)'"
        onkeydown="if(event.key==='Enter')nfcAdd()">
      <button class="btn ghost small" onclick="nfcAdd()">+ Add</button>
    </div>
  </div>
  <div class="card">
    <h3><i data-lucide="clock-alert"></i>Delays this week <span class="tag you">GOES INTO THE PERMANENT LOG</span></h3>
    <p class="sub">Entries append to the project's delay log. The to-date tally is a SUM over that log —
      nobody ever types the total again.</p>
    <div class="tallybar">
      <div>Weather to date<b>${totals.weather}</b></div>
      <div>Other to date<b>${totals.other}</b></div>
      <div>Total<b>${totals.weather + totals.other}</b></div>
    </div>
    ${thisWeek.length ? `<table><thead><tr><th>Description</th><th>Dates</th><th>Days</th><th>Type</th></tr></thead>
      <tbody>${thisWeek.map((e) => `<tr><td>${esc(e.desc)}</td><td>${esc(e.dates)}</td><td>${e.days}</td><td>${e.kind}</td></tr>`).join("")}</tbody></table>` : ""}
    <div class="grid3" style="margin-top:4px">
      <label class="fl">Cause<input type="text" id="dlDesc" placeholder="e.g. OFCI light fixtures late"></label>
      <label class="fl">Date/s<input type="text" id="dlDates" placeholder="8/14 – 8/19"></label>
      <label class="fl">Days · type
        <div style="display:flex;gap:8px;margin-top:6px">
          <input type="text" id="dlDays" placeholder="days" style="width:70px">
          <select id="dlKind"><option value="other">other</option><option value="weather">weather</option></select>
          <button class="btn ghost small" onclick="addDelay()">+ Log</button>
        </div></label>
    </div>
  </div>
  <div class="card">
    <h3><i data-lucide="file-diff"></i>Change orders — approved <span class="tag you">MANUAL FOR NOW — ACC SYNC LATER</span></h3>
    ${cos.length ? `<table><thead><tr><th>Description</th><th>Cost</th><th>Approved</th></tr></thead>
      <tbody>${cos.map((c) => `<tr><td>${esc(c.desc)}</td><td class="new">$${esc(c.cost)}</td><td>${esc(c.approved)}</td></tr>`).join("")}
      <tr><td><b>Total approved</b></td><td class="new"><b>$${coTotal.toLocaleString("en-US", { minimumFractionDigits: 2 })}</b></td><td></td></tr></tbody></table>` : '<p class="sub">No approved change orders yet.</p>'}
    <div class="grid3" style="margin-top:4px">
      <label class="fl">Description<input type="text" id="coDesc" placeholder="PCO 5.0 - …"></label>
      <label class="fl">Cost<input type="text" id="coCost" placeholder="1,250.00"></label>
      <label class="fl">Approved date
        <div style="display:flex;gap:8px;margin-top:6px">
          <input type="text" id="coDate" placeholder="8/18/2026">
          <button class="btn ghost small" onclick="addCO()">+ Add</button>
        </div></label>
    </div>
  </div>
  <div class="card">
    <h3><i data-lucide="camera"></i>Photos <span class="tag you">AUTO-ROTATED &amp; SIZED — 4 PER PDF PAGE</span></h3>
    <div class="photos" id="phGrid">
      ${(S.report.photos || []).map((p, i) => `
        <div class="ph"><img src="/api/${esc(p.file)}" alt="">
          <button class="rm" onclick="removePhoto(${i})" aria-label="Remove photo">×</button></div>`).join("")}
      <button class="ph addbtn" onclick="$('phFile').click()">+ add photo</button>
    </div>
    <input type="file" id="phFile" accept="image/*" multiple class="hide" onchange="addPhotos(this.files)">
  </div>
  <button class="btn primary" onclick="go(4)">Run the inspection gate <i data-lucide="arrow-right"></i></button>`;
  icons();
}

async function nfcAdd() {
  const v = $("nfcAdd").value.trim();
  if (!v) return;
  S.report.needed_from_client.push({ text: v, urgent: false });
  await patchReport({ needed_from_client: S.report.needed_from_client });
  renderStep3(); go(S.step);
}
async function nfcUrgent(i, urgent) {
  S.report.needed_from_client[i].urgent = urgent;
  await patchReport({ needed_from_client: S.report.needed_from_client });
  renderStep3(); go(S.step);
}
async function nfcRemove(i) {
  S.report.needed_from_client.splice(i, 1);
  await patchReport({ needed_from_client: S.report.needed_from_client });
  renderStep3(); go(S.step);
}

async function addDelay(prefill) {
  const body = prefill || {
    desc: $("dlDesc").value.trim(), dates: $("dlDates").value.trim(),
    days: parseInt($("dlDays").value, 10) || 1, kind: $("dlKind").value,
    week_ending: S.report.week_ending,
  };
  if (!body.desc) { toast("Give the delay a cause", true); return; }
  await api(`/api/projects/${S.project.id}/delays`, { method: "POST", json: body });
  S.report = await api(`/api/projects/${S.project.id}/report?week_ending=${S.report.week_ending}`);
  toast(`Delay logged — ${body.days} day(s), ${body.kind}`);
  renderStep3(); go(S.step);
}

async function addCO() {
  const desc = $("coDesc").value.trim();
  if (!desc) return;
  await api(`/api/projects/${S.project.id}/change-orders`, {
    method: "POST",
    json: { desc, cost: $("coCost").value.trim(), approved: $("coDate").value.trim() },
  });
  S.report = await api(`/api/projects/${S.project.id}/report?week_ending=${S.report.week_ending}`);
  renderStep3(); go(S.step);
}

async function addPhotos(files) {
  for (const f of files) {
    const fd = new FormData();
    fd.append("file", f);
    try {
      const r = await api(`/api/reports/${S.report.id}/photos`, { method: "POST", body: fd });
      S.report.photos = r.photos;
    } catch (e) { toast(e.message, true); }
  }
  renderStep3(); go(S.step);
}
async function removePhoto(i) {
  const r = await api(`/api/reports/${S.report.id}/photos/${i}`, { method: "DELETE" });
  S.report.photos = r.photos;
  renderStep3(); go(S.step);
}

/* ================================================================ STEP 4 */
async function renderGate() {
  S.gate = await api(`/api/reports/${S.report.id}/gate`);
  const items = S.gate.checks.map((c, i) => {
    const mark = c.status === "pass" ? ["pass", "✓"] :
                 c.status === "overridden" ? ["warn", "!"] :
                 c.status === "warn" ? ["warn", "!"] : ["fail", "✕"];
    let fix = "";
    if (c.status === "fail" && c.fix) {
      if (c.fix.type === "confirm_actual")
        fix = `<div class="fixrow">
          <button class="btn primary small" onclick="fixActual(${c.fix.task_id},'${c.fix.date}')">Confirm actual: ${fmtShort(c.fix.date)}</button>
          <button class="btn ghost small" onclick="overrideCheck('${c.key}')">Override with reason</button></div>`;
      else if (c.fix.type === "log_delay")
        fix = `<div class="fixrow">
          <button class="btn primary small" onclick="fixDelay('${esc(c.fix.label)}',${c.fix.days})">Log it: ${esc(c.fix.label)} slip — ${c.fix.days} days</button>
          <button class="btn ghost small" onclick="overrideCheck('${c.key}')">Override with reason</button></div>`;
    } else if (c.status === "fail") {
      fix = `<div class="fixrow"><button class="btn ghost small" onclick="overrideCheck('${c.key}')">Override with reason</button></div>`;
    } else if (c.status === "overridden") {
      fix = `<div class="fixrow"><span class="pill flag">OVERRIDDEN — ${esc(c.override_reason)}</span></div>`;
    }
    return `<div class="gitem"><div class="gmark ${mark[0]}">${mark[1]}</div>
      <div><div class="gt">${esc(c.title)}</div><div class="gd">${c.detail}</div>${fix}</div></div>`;
  }).join("");

  const n = S.gate.unresolved;
  $("p4").innerHTML = `
  <div class="card gate ${n ? "" : "ok"}">
    <h3><i data-lucide="shield-check"></i>Inspection gate <span class="tag auto">RUNS BEFORE ANY PDF EXISTS</span></h3>
    <p class="sub">The same checks a careful reader would make — run every time, in milliseconds.
      Nothing goes to a client while a check fails.</p>
    ${items}
  </div>
  <button class="btn primary" ${n ? "disabled" : ""} onclick="unlockThrough(5);go(5);renderStep5()">
    ${n ? `Resolve ${n} item${n === 1 ? "" : "s"} to generate` : "Generate the report →"}</button>
  <p class="sub" style="margin-top:10px">In the old workbook these went to the client unnoticed —
    the real 8/14 Smile Point PDF told the client turnover was 8/12 while its own attached schedule said 8/26.</p>`;
  icons();
}

async function fixActual(taskId, dateIso) {
  await api(`/api/projects/${S.project.id}/actuals`, { method: "POST", json: { task_id: taskId, date: dateIso } });
  S.project = await api(`/api/projects/${S.project.id}`);
  toast("Actual recorded — milestone reads as done");
  renderStep2();
  renderGate(); go(4);
}
async function fixDelay(label, days) {
  await addDelay({
    desc: `${label} slip — schedule delay`, dates: "", days, kind: "other",
    week_ending: S.report.week_ending,
  });
  renderGate(); go(4);
}
async function overrideCheck(key) {
  const reason = prompt("Override reason (recorded on the report):");
  if (!reason || !reason.trim()) return;
  await api(`/api/reports/${S.report.id}/override`, { method: "POST", json: { key, reason } });
  S.report = await api(`/api/projects/${S.project.id}/report?week_ending=${S.report.week_ending}`);
  toast("Override recorded");
  renderGate(); go(4);
}

/* ================================================================ STEP 5 */
function renderStep5() {
  $("p5").innerHTML = `
  <div class="card">
    <h3><i data-lucide="file-check"></i>Generate the PDF <span class="tag auto">RENDERED FROM DATA — NOT EDITED BY ANYONE</span></h3>
    <p class="sub">Two formats, same data. <b>Classic</b> is pixel-matched to the workbook PDF clients
      already know; <b>Redesigned</b> is the KPI-led rethink. Generate either — or both and compare.</p>
    <div class="fixrow" style="margin-top:14px">
      <button class="btn primary" id="genV1" onclick="generate('v1')"><i data-lucide="file-text"></i>Generate — Classic format</button>
      <button class="btn ghost" id="genV2" onclick="generate('v2')"><i data-lucide="sparkles"></i>Generate — Redesigned</button>
    </div>
    <div id="genOut"></div>
  </div>`;
  icons();
}

async function generate(version) {
  const out = $("genOut");
  out.innerHTML = `<p class="sub" style="margin-top:14px"><i data-lucide="loader-2" class="spin lucide"></i> Rendering…</p>`;
  icons();
  try {
    const r = await api(`/api/reports/${S.report.id}/generate`, { method: "POST", json: { renderer: version } });
    S.report = await api(`/api/projects/${S.project.id}/report?week_ending=${S.report.week_ending}`);
    renderRail();
    const pdfUrl = `/api/reports/${S.report.id}/pdf/${version}`;
    const mailto = `mailto:${encodeURIComponent(r.email.to.join(","))}?subject=${encodeURIComponent(r.email.subject)}&body=${encodeURIComponent("Team,\n\nPlease see the weekly client report attached.\n\n—")}`;
    out.innerHTML = `
    <div class="okbox fade" style="margin-top:16px">
      <div class="ot">✓ Report generated &amp; filed</div>
      <div class="fileline">${esc(r.filename)} · ${(r.bytes / 1024).toFixed(0)} KB · ${version === "v1" ? "classic format" : "redesigned format"}<br>
      → data/reports/ (in production: Dropbox team folder + archive)</div>
    </div>
    <div class="email">
      <div class="eh">
        <span class="k">To</span><span>${esc(r.email.to.join(", ") || "—")}</span>
        <span class="k">Cc</span><span>${esc(r.email.cc.join(" · "))}</span>
        <span class="k">Subject</span><span>${esc(r.email.subject)}</span>
        <span class="k">Attach</span><span>📎 ${esc(r.filename)}</span>
      </div>
      Team,<br><br>Please see the weekly client report attached.<br><br>—
    </div>
    <div class="fixrow" style="margin-top:14px">
      <a class="btn primary" href="${pdfUrl}" target="_blank" rel="noopener"><i data-lucide="eye"></i>Open the PDF</a>
      <a class="btn ghost" href="${mailto}"><i data-lucide="mail"></i>Open email draft</a>
      <span class="sub">A human still attaches &amp; hits send — nothing sends itself.</span>
    </div>`;
    icons();
    toast(`${r.filename} generated`);
  } catch (e) {
    out.innerHTML = `<p class="sub" style="margin-top:14px;color:var(--red-500)">${esc(e.message)}</p>`;
    if (String(e.message).includes("gate")) { go(4); }
  }
}

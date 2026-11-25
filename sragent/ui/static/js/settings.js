/* Settings (04 §5): the model of each stage and role (the run file's models:; a stage's models are fixed once it
   has started), the budget (the run file's budget:: the total and each stage's limit), every other run setting (the
   one list of settings, sragent/settings.py) and, for benchmark topics, evaluations.
   What to run is not here: each stage page's toolbar runs that stage. */
function renderSettings(){
  const el = $("#v-settings");
  if (!el) return;
  if (!M || !runOpts.agent) { el.innerHTML = `<div class="card"><div class="empty"><span class="spin" style="display:inline-block;margin-bottom:8px"></span><br>Loading models…</div></div>`; return; }
  if (!RS || RS.config !== CFG) loadRunSettings();
  el.innerHTML = `${stageCard()}${budgetCard()}${runSettingsCard()}
    <div class="card"><div class="card-h"><h2>Connection</h2></div><div class="card-b"><div class="row"><button class="btn" onclick="testModel()">${ic("bot","sm")} Test the agent model</button><span id="testres" class="small mut">One tiny call, well under $0.001.</span></div></div></div>
    ${M.benchmark ? evalCard() : ""}`;
  if (M.benchmark) estimate();
}

/* One setting as a form field, for the Settings page and the new-review form. `set` names a function called as
   set(key, value, redraw): buttons and boxes redraw, typed values do not (the field keeps its focus). */
const fmtSetting = v => v === null || v === undefined ? "none" : v === true ? "on" : v === false ? "off" : Array.isArray(v) ? (v.length ? v.join(", ") : "none") : v === "" ? "empty" : String(v);
function settingField(it, val, set, locked){
  const k = it.key, dis = locked ? "disabled" : "";
  const seg = opts => `<div class="seg">${opts.map(([v, l]) => `<button ${dis} class="${String(val) === String(v) ? "on" : ""}" onclick='${set}("${k}", ${JSON.stringify(v)}, true)'>${esc(l)}</button>`).join("")}</div>`;
  let c;
  if (it.kind === "bool") c = seg([[true, "On"], [false, "Off"]]);
  else if (it.kind === "choice") c = seg(it.choices.map(x => [x, x.replace(/_/g, " ")]));
  else if (it.kind === "multi") c = `<div class="row" style="gap:14px">${it.choices.map(x => `<label class="small"><input type="checkbox" ${dis} ${(val || []).includes(x) ? "checked" : ""}
      onchange='${set}("${k}", this.checked ? [...new Set([...(${JSON.stringify(val || [])}), "${x}"])] : (${JSON.stringify(val || [])}).filter(y => y !== "${x}"), true)'> ${esc(x)}</label>`).join("")}</div>`;
  else {
    const num = it.kind === "int" || it.kind === "float";
    c = `<input ${dis} ${num ? `type="number" min="0" step="${it.kind === "int" ? 1 : "any"}" style="width:160px"` : `style="width:100%;max-width:420px"`}
      placeholder="${it.null_ok ? "none" : ""}" value="${esc(val ?? "")}" oninput='${set}("${k}", this.value, false)'>`;
  }
  const lock = locked ? ` <span title="Recorded when the review started. Change it in the run file and accept the change with a reason, or make a new run file.">${badge("fixed: review started", "warn")}</span>`
    : it.fixed ? ` <span title="Fixed once the review has started">${badge("fixed after start")}</span>` : "";
  return `<label>${esc(it.label)}${lock}</label><div>${c}<div class="hint">${esc(it.help)}
      <span class="xs mut"><code>${esc(k)}</code> · default ${esc(fmtSetting(it.default))}${it.source === "included file" ? " · set in an included file" : ""}</span></div>
    ${it.more ? `<details class="more"><summary>More</summary><div class="hint">${esc(it.more)}</div></details>` : ""}</div>`;
}
/* the run file's other settings: each group's main ones, Advanced folded; RS.edits holds the changes until saved */
let RS = null;
async function loadRunSettings(){
  RS = {config: CFG, view: null, edits: {}, adv: RS ? RS.adv : false};
  const v = await api("/api/settings");
  if (!RS || RS.config !== CFG) return;
  RS.view = v;
  if (tab === "settings") renderSettings();
}
const rsVal = it => it.key in RS.edits ? RS.edits[it.key] : it.value;
const rsChanged = () => RS && RS.view && RS.view.items ? RS.view.items.filter(it => it.key in RS.edits && String(RS.edits[it.key]) !== String(it.value ?? "")) : [];
function rsSet(k, v, redraw){ RS.edits[k] = v; if (redraw) renderSettings(); else { const b = $("#rssave"); if (b) b.disabled = !rsChanged().length; } }
function runSettingsCard(){
  const head = `<div class="card-h"><div class="grow"><h2>Run settings</h2><div class="sub">Gates, second readings, full texts, stages and model requests. Saved in the run file${S && S.run.config_rel ? ` <code>${esc(S.run.config_rel)}</code>` : ""}, each on its own line; a running job keeps the settings it started with. Settings marked fixed are recorded when the review starts.</div></div></div>`;
  if (!RS || !RS.view) return `<div class="card" id="runsettings">${head}<div class="card-b small mut">Loading…</div></div>`;
  if (RS.view.error) return `<div class="card" id="runsettings">${head}<div class="card-b small err">${esc(RS.view.error)}</div></div>`;
  const items = RS.view.items.filter(it => it.form);
  const block = (adv) => RS.view.groups.map(g => {
    const its = items.filter(it => it.group === g.key && !!it.advanced === adv);
    return its.length ? `<h3 style="margin:${adv ? "14px" : "18px"} 0 10px">${esc(g.label)}</h3><div class="form">${its.map(it => settingField(it, rsVal(it), "rsSet", it.locked)).join("")}</div>` : "";
  }).join("");
  const nAdv = items.filter(it => it.advanced).length;
  return `<div class="card" id="runsettings">${head}<div class="card-b" style="padding-top:0">${block(false)}
      <details class="more" style="margin-top:18px" ${RS.adv ? "open" : ""} ontoggle="RS.adv=this.open"><summary>Advanced (${nAdv})</summary>${block(true)}</details></div>
    <div class="card-f"><button class="btn primary" id="rssave" onclick="saveRunSettings()" ${rsChanged().length ? "" : "disabled"}>${ic("check","sm")} Save to run file</button>
      <button class="btn ghost" onclick="RS.edits={};renderSettings()">Undo changes</button>
      ${S && S.run.config_rel ? `<button class="btn ghost" data-p="${esc(S.run.config_rel)}" onclick="go(editHash(this.dataset.p))">${ic("edit","sm")} Edit as file</button>` : ""}<span id="rsmsg" class="msg grow"></span></div></div>`;
}
async function saveRunSettings(){
  const changes = Object.fromEntries(rsChanged().map(it => [it.key, RS.edits[it.key]]));
  const r = await api("/api/settings", {changes});
  msg("rsmsg", r);
  if (!r.ok) { toast(r.message || r.error || "Not saved", true); return; }
  toast(r.message || "Saved");
  RS = null; refresh(true); loadRunSettings();
}
/* the budget: the total (a number) and each stage's limit (empty: unlimited); BG holds the edits until saved */
let BG = null;
function budgetCard(){
  const b = S && S.budget;
  if (!b || b.error) return `<div class="card" id="budget"><div class="card-h"><h2>Budget</h2></div><div class="card-b small err">${esc((b && b.error) || "No budget: section in the run file.")}</div></div>`;
  if (!BG) BG = {total: b.total_usd, stages: Object.fromEntries(b.stages.map(x => [x.key, x.limit_usd == null ? "" : x.limit_usd]))};
  const pct = (s, l) => l ? Math.min(100, Math.round(100 * s / l)) : 0;
  const rows = b.stages.map(x => {
    const v = BG.stages[x.key], lim = v === "" ? null : Number(v);
    return `<tr><td>${esc(x.label)}</td><td class="nowrap">${usd(x.spent_usd)}</td>
      <td><div class="field" style="max-width:150px"><span class="mut">$</span><input type="number" min="0" step="0.5" placeholder="unlimited" value="${esc(v)}" oninput="BG.stages['${x.key}']=this.value;BG.dirty=true"></div></td>
      <td style="width:30%">${lim != null ? `<div class="bar" title="${usd(x.spent_usd)} of ${usd(lim)}"><i style="width:${pct(x.spent_usd, lim)}%;${x.spent_usd >= lim ? "background:var(--bad)" : ""}"></i></div>` : `<span class="xs mut">no limit of its own</span>`}</td></tr>`;
  }).join("");
  return `<div class="card" id="budget"><div class="card-h"><div class="grow"><h2>Budget</h2><div class="sub">US dollars this run folder may spend. A model call runs only when the total and its stage both have room. A job that reaches a limit stops cleanly and keeps what it finished; raise the limit and press <b>Resume</b>. Saved in the run file (<code>budget:</code>); it can change at any time.</div></div></div>
    <div class="card-b"><div class="form">
      <label>Total</label><div><div class="row" style="gap:10px"><div class="field" style="max-width:150px"><span class="mut">$</span><input type="number" min="0" step="1" value="${esc(BG.total)}" oninput="BG.total=this.value;BG.dirty=true"></div>
        <span class="small">spent ${usd(b.spent_usd)}</span><div class="bar" style="flex:1;max-width:240px"><i style="width:${pct(b.spent_usd, Number(BG.total))}%"></i></div></div>
        <div class="hint">One hard ceiling for every call of this review. Evaluations have their own (<code>eval.budget_usd</code>).</div></div></div>
      <div class="tw" style="margin-top:12px"><table><thead><tr><th>Stage</th><th>Spent</th><th>Limit</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
      <div class="hint" style="margin-top:6px">Leave a stage empty for no limit of its own (the total still applies).</div></div>
    <div class="card-f"><button class="btn primary" onclick="saveBudget()">${ic("check","sm")} Save</button><span id="budmsg" class="msg"></span></div></div>`;
}
async function saveBudget(){
  const r = await api("/api/budget", {total_usd: BG.total, stages: BG.stages});
  msg("budmsg", r);
  if (r.ok) { BG = null; refresh(); }
}
function editBudget(){ go("#/settings"); setTimeout(() => { const e = document.getElementById("budget"); if (e) e.scrollIntoView({behavior: "smooth"}); }, 300); }
function evalCard(){
  const a = runOpts;
  a.action = "eval";
  const suites = ["all","e2e","screening","stagewise","grounding","synthesis","claim1","claim2","judge"];
  return `<div class="card"><div class="card-h"><div class="grow"><h2>Evaluation</h2><div class="sub">Benchmark topics only. Each evaluation is its own run in eval/runs/ (fresh model calls, its own cost and report).</div></div></div>
    <div class="card-b"><div class="form">
      <label>Suite</label><div><select onchange="runOpts.suite=this.value;estimate()">${suites.map(s => `<option ${a.suite===s?"selected":""}>${s}</option>`).join("")}</select></div>
      <label>Claim-2 cases per type</label><div><input type="number" min="1" placeholder="from config" value="${esc(a.n_cases)}" oninput="runOpts.n_cases=this.value" style="width:120px"></div>
      <label>Agent model</label><div><select style="width:100%" onchange="runOpts.agent={...JSON.parse(this.value),effort:runOpts.agent.effort};estimate()">${modelOptions(a.agent,"agent")}</select></div>
      <label>Judge model</label><div><select style="width:100%" onchange="runOpts.judge={...JSON.parse(this.value),effort:'low'};estimate()">${modelOptions(a.judge,"judge")}</select>
        <div class="hint">Prefer a judge from a different model family than the agent.</div></div>
    </div><div id="est" class="small" style="margin-top:10px"><span class="mut">Estimating…</span></div></div>
    <div class="card-f"><button class="btn primary" onclick="startEval()">${ic("play","sm")} Start the evaluation</button><span id="runmsg" class="msg"></span></div></div>`;
}
async function startEval(){
  const body = {...runOpts, action: "eval", n_cases: runOpts.n_cases ? Number(runOpts.n_cases) : null};
  if (!confirm("Start the evaluation? It makes fresh model calls (the estimate is shown above).")) return;
  const r = await api("/api/run", body);
  $("#runmsg").innerHTML = r.id ? `<span class="saved">${ic("check","sm")} Started: ${esc(r.label || "evaluation")}</span>` : `<span class="err">${esc(r.error || r.message)}</span>`;
  setTimeout(() => refresh(true), 800);
}

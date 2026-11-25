"""Stage audits (pipeline.stage_audits): after title/abstract screening and after data extraction, one look across the
stage's outputs for the ones that look wrong when seen together, then the escalation every second reading follows:
a reason -> the stage's verifier -> a person.

  screen    the agent's title/abstract exclusions, in batches, for records that may be eligible after all. Each
            suspect gets the independent second reading of screening (screening.verify_existing); a disagreement
            forwards the record to its full text, which decides.
  extract   the values of each extraction item across the included studies (a rows item: the rows of each outcome
            group of the pooling plan), for values that look wrong next to the others. Each suspect is read against
            its paper by the extraction verifier: a value the paper reports is recorded as checked; one it does not,
            or does not settle, is a flag for a person with the verifier's reading. No value is changed by the audit.

Both calls are the stage's verifier (models.<stage>.verifier). What an audit has read is kept in an `audit:<stage>`
node (record or extraction -> the version it read), so a record is audited again only when it changed. Off by
default: switch it on after measuring it on a benchmark (docs/refactor/04-refactor-plan.md §8, phase 6).
"""
from __future__ import annotations

import time
from collections import Counter

from . import prompts, rows, schemas
from .context import Ctx

SOURCE = "stage_audit"
MAX_CHARS = 24000          # values or records in one audit call
STAGES = ("screen", "extract")


def wanted(ctx: Ctx, stage: str) -> bool:
    return stage in (ctx.cfg["pipeline"].get("stage_audits") or [])


def _read(st, stage: str) -> dict:
    n = st.get(f"audit:{stage}")
    return dict((n or {}).get("data", {}).get("read") or {})


def _save(st, stage: str, read: dict, n_read: int, found: list[dict]) -> None:
    """What the audit has read (id -> version) and, per run, how much it read and what it found."""
    n = st.get(f"audit:{stage}")
    log = list((n or {}).get("data", {}).get("runs") or [])
    log.append({"ts": time.strftime("%Y-%m-%d %H:%M"), "read": n_read, "suspects": found})
    st.write(f"audit:{stage}", "audit", {"stage": stage, "read": read, "runs": log[-20:]}, depends_on=[],
             reason=f"stage audit of {stage}: {len(found)} suspect(s)")


def _batches(lines: dict, max_chars: int = MAX_CHARS) -> list[dict]:
    out, cur, size = [], {}, 0
    for k, line in lines.items():
        if cur and size + len(line) > max_chars:
            out.append(cur)
            cur, size = {}, 0
        cur[k] = line
        size += len(line) + 1
    return out + ([cur] if cur else [])


# ---------------------------------------------------------------- screening

def screen_todo(st) -> list[str]:
    """The agent's title/abstract exclusions not read twice and not audited since they last changed (a person's
    decision, a rule exclusion and a record already at full text are left out)."""
    read = _read(st, "screen")
    out = []
    for n in st.by_type("screen", active_only=True):
        rid = n["id"].split(":", 1)[1]
        d = n["data"]
        if d.get("stage") != "title_abstract" or d.get("decision") != "exclude" or d.get("rule") or \
                d.get("human_decision") or d.get("screen_verify") or st.get(f"elig:{rid}"):
            continue
        if read.get(rid) != n["version"]:
            out.append(rid)
    return sorted(out)


def screen_audit(ctx: Ctx, protocol: dict) -> dict:
    """The audit of title/abstract exclusions; the suspects are read again by the screening verifier."""
    from .stages import screening
    from .stages.planning import criteria_text
    st = ctx.store
    todo = screen_todo(st)
    if not todo:
        return {"read": 0, "suspects": 0, "outcomes": {}}
    lines = {}
    for rid in todo:
        rec = st.get(f"rec:{rid}")["data"]
        because = ", ".join(st.get(f"screen:{rid}")["data"].get("because") or []) or "-"
        lines[rid] = f"[{rid}] {rec.get('title', '')} | {' '.join(str(rec.get('abstract') or '').split())[:500]} | not met: {because}"
    model = ctx.hub.model("screen", "verifier")
    crit = criteria_text(protocol, "title_abstract")

    def one(batch):
        out = model.chat(ctx.msgs(prompts.AUDIT_SCREEN.format(question=ctx.topic["question"], criteria=crit,
                                                              records="\n".join(batch.values()))),
                         tag="screen_audit", schema=schemas.AUDIT)
        return [(str(s.get("id", "")).strip("[] "), str(s.get("why") or "")[:300]) for s in out.get("suspects") or []
                if isinstance(s, dict) and str(s.get("id", "")).strip("[] ") in batch]
    with ctx.at("screen"):
        found = dict(x for xs in ctx.map(one, _batches(lines), label="Auditing exclusions") for x in xs)
    read = _read(st, "screen")
    read.update({rid: st.get(f"screen:{rid}")["version"] for rid in todo})
    outcomes = {}
    if found:
        screening.verify_existing(ctx, protocol, "all", only=sorted(found))
        for rid in found:
            outcomes[rid] = (st.get(f"screen:{rid}")["data"].get("screen_verify") or {}).get("outcome") or "not read"
            read[rid] = st.get(f"screen:{rid}")["version"]
    _save(st, "screen", read, len(todo), [{"id": rid, "why": why, "outcome": outcomes.get(rid)} for rid, why in found.items()])
    ctx.save()
    c = dict(Counter(outcomes.values()))
    ctx.log(f"[audit] {len(todo)} title/abstract exclusions audited, {len(found)} suspect(s); second reading: {c}")
    return {"read": len(todo), "suspects": len(found), "outcomes": c}


# ---------------------------------------------------------------- extraction

def _value_lines(ctx: Ctx) -> list[tuple[dict, dict]]:
    """(item, {id: line}) for every extraction item: one line per study, or for a rows item one per row, grouped by
    the pooling plan's outcome groups when it pools that item (values compared within a group only); groups with one
    study are left out (nothing to compare with)."""
    from . import meta
    st = ctx.store
    plan = meta.plan_of(ctx.topic)
    out = []
    exts = [(rid, st.get(f"ext:{rid}")) for rid in st.included_ids()]
    exts = [(rid, n) for rid, n in exts if n and n["status"] == "active"]
    for f in ctx.topic.get("extraction_fields") or []:
        name = f["name"]
        if rows.is_rows(f):
            cols = rows.columns_of(f)
            groups: dict = {}
            for rid, n in exts:
                for i, r in enumerate((n["data"]["fields"].get(name) or {}).get("rows") or [], 1):
                    key = tuple(meta.refined(r, plan).values()) if plan and plan["field"] == name else ("all",)
                    groups.setdefault(key, {})[f"{rid}#{i}"] = f"[{rid}#{i}] {rows.row_text(r, cols)}"
            for key, lines in groups.items():
                if len({k.split("#")[0] for k in lines}) >= 2:
                    out.append(({**f, "group": " · ".join(key)}, lines))
        else:
            lines = {rid: f"[{rid}] {' '.join(str((n['data']['fields'].get(name) or {}).get('value') or '').split())[:400]}"
                     for rid, n in exts if (n["data"]["fields"].get(name) or {}).get("value")}
            if len(lines) >= 2:
                out.append((f, lines))
    return out


def extract_todo(st) -> list[str]:
    """Included studies whose extraction changed since the audit last read it."""
    read = _read(st, "extract")
    return sorted(rid for rid in st.included_ids()
                  if st.get(f"ext:{rid}") and st.get(f"ext:{rid}")["status"] == "active"
                  and read.get(rid) != st.get(f"ext:{rid}")["version"])


def extract_audit(ctx: Ctx) -> dict:
    """The audit of extracted values across studies; the suspects are read against their papers by the verifier.
    Every study's values are compared, suspects are taken among the studies not audited since they changed."""
    st = ctx.store
    todo = set(extract_todo(st))
    if not todo:
        return {"read": 0, "suspects": 0, "outcomes": {}}
    model = ctx.hub.model("extract", "verifier")
    calls = [(f, batch) for f, lines in _value_lines(ctx) for batch in _batches(lines)
             if any(k.split("#")[0] in todo for k in batch)]

    def one(job):
        f, batch = job
        item = f["name"] + (f" ({f['group']})" if f.get("group") else "")
        out = model.chat(ctx.msgs(prompts.AUDIT_EXTRACT.format(question=ctx.topic["question"], item=item,
                                                               description=f.get("description", ""),
                                                               values="\n".join(batch.values()))),
                         tag="extract_audit", schema=schemas.AUDIT)
        return [{"id": k, "field": f["name"], "item": item, "description": f.get("description", ""), "line": batch[k],
                 "why": str(s.get("why") or "")[:300]}
                for s in out.get("suspects") or [] if isinstance(s, dict)
                for k in [str(s.get("id", "")).strip("[] ")] if k in batch and k.split("#")[0] in todo]
    with ctx.at("extract"):
        found = [s for ss in ctx.map(one, calls, label="Auditing extracted values") for s in ss]
        outcomes = ctx.map(lambda s: _settle(ctx, model, s), found, label="Reading the doubted values")
    read = _read(st, "extract")
    read.update({rid: st.get(f"ext:{rid}")["version"] for rid in todo})
    for s, o in zip(found, outcomes):
        s["outcome"] = o
    _save(st, "extract", read, len(todo), [{k: s[k] for k in ("id", "field", "why", "outcome")} for s in found])
    ctx.save()
    c = dict(Counter(outcomes))
    ctx.log(f"[audit] values of {len(todo)} studies audited, {len(found)} suspect(s); read against the paper: {c}")
    return {"read": len(todo), "suspects": len(found), "outcomes": c}


def _settle(ctx: Ctx, model, s: dict) -> str:
    """The verifier reads the paper for one doubted value: a value the paper reports is recorded as checked (the flag
    is resolved); one it does not report or does not settle stays a flag for a person."""
    from .evidence import packed, resolve
    from .stages.extraction import context_budget
    st = ctx.store
    rid = s["id"].split("#")[0]
    text, kind = st.text_of(rid)
    out = model.chat(ctx.msgs(prompts.AUDIT_EXTRACT_VERIFY.format(
        rid=rid, item=s["item"], description=s["description"], value=s["line"].split("] ", 1)[-1], why=s["why"],
        kind=kind, text=packed(text, context_budget(ctx)))), tag="extract_audit_verify", schema=schemas.AUDIT_VERIFY)
    verdict = str(out.get("verdict") or "unclear").lower()
    verdict = verdict if verdict in ("correct", "wrong", "unclear") else "unclear"
    sids = [sp["sid"] for sp in resolve(out.get("evidence") or [], text).get("spans", []) if sp.get("sid")]
    where = f"{s['item']}" + (f", row {s['id'].split('#')[1]}" if "#" in s["id"] else "")
    msg = (f"Audit across studies ({where}): {s['why']} The verifier read the paper: {verdict}. "
           f"{str(out.get('explanation') or '')[:300]}" + (f" The paper reports: {out['value'][:200]}." if verdict == "wrong" and out.get("value") else "")
           + (f" (sentences {', '.join(sids[:6])})" if sids else ""))
    f = st.flag(f"ext:{rid}", msg, actor="agent", source=SOURCE)
    if verdict == "correct":
        st.resolve_flag(f"ext:{rid}", f["id"], "the verifier finds that the paper reports the value", actor="agent")
    return verdict

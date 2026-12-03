"""Read-only views of the whole review for the UI and for export (no LLM calls).

studies_list(ctx)        one row per record: status, reason, flags, extraction / RoB summary
study_detail(ctx, rid)   everything about one study: record + links, screening with criteria and evidence,
                         source, extraction with evidence and term checks, RoB, synthesis statements that
                         cite it, all flags, comments, change proposals, full version history
study_markdown(detail)   the same as readable Markdown (copy / download)
history(ctx, ...)        global history: change proposals, human decisions, store changelog, LLM usage
"""
from __future__ import annotations

import csv
import io
import json
import time
from pathlib import Path

from . import state
from .context import Ctx
from .store import criteria_by_id, record_of, study_of
from . import selection

GROUPS = ["included", "pending", "excluded"]


def links(rec: dict, ft: dict | None = None) -> dict:
    out = {}
    if rec.get("pmid"):
        out["PubMed"] = f"https://pubmed.ncbi.nlm.nih.gov/{rec['pmid']}/"
    if rec.get("doi"):
        out["DOI"] = f"https://doi.org/{rec['doi']}"
    pmc = rec.get("pmcid") or (ft or {}).get("pmcid")
    if pmc:
        out["PMC"] = f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmc}/"
        out["Europe PMC"] = f"https://europepmc.org/article/PMC/{pmc.replace('PMC', '')}"
    elif rec.get("pmid"):
        out["Europe PMC"] = f"https://europepmc.org/article/MED/{rec['pmid']}"
    return out


def _stage(s):
    return {"title_abstract": "title/abstract", "full_text": "full text", "retrieval": "full-text retrieval"}.get(s, s or "")


def status_of(st, rid: str) -> tuple[str, str, str]:
    """(group, status label, reason)"""
    sc = selection.study_node(st, rid)
    if not sc:
        return "pending", "not screened yet", ""
    d = sc["data"]
    crit = criteria_by_id(st)
    because = ", ".join(f"{b} ({crit[b]['text'][:70]})" if b in crit else b for b in d.get("because", []))
    hd = d.get("human_decision")
    rv = d.get("eligibility_review") or {}
    if d["decision"] == "exclude":
        if d.get("rule"):
            return "excluded", "excluded (rule)", d.get("rule_reason", d["rule"])
        if hd:
            return "excluded", "excluded (you)", (hd.get("reason") or "") + (f"; {hd['note']}" if hd.get("note") else "")
        if d.get("decided_by") == "extraction+verifier":
            return "excluded", "excluded (extraction + verifier)", because + (f"; verifier: {rv.get('verifier', {}).get('explanation', '')[:160]}" if rv else "")
        if d.get("decided_by") == "verifier":
            return "excluded", "excluded (verifier)", because + f"; {(d.get('screen_verify') or {}).get('explanation', '')[:160]}"
        return "excluded", f"excluded (agent, {_stage(d['stage'])})", because
    if d["decision"] == "include":
        if hd:
            return "included", "included (you)", hd.get("note", "")
        if d.get("decided_by") == "verifier":
            return "included", "included (verifier)", (d.get("screen_verify") or {}).get("explanation", "")[:160]
        return "included", "included", ""
    if d["decision"] == "awaiting":
        sv = d.get("screen_verify") or {}
        if sv.get("outcome") == "pending_disagreement":
            return "pending", "undecided: screener and verifier disagree", f"screener: {because or 'include'}; verifier: {sv.get('decision')} ({sv.get('explanation', '')[:120]})"
        return "pending", "undecided after full-text review", "unclear: " + because
    if d["decision"] == "fulltext_unavailable":
        no = rid in state.unavailable(st)
        return "pending", "full text not retrieved" + (" (declared not obtainable)" if no else ""), d.get("retrieval_note", "")
    if d["decision"] == "parse_failed":
        return "pending", "full text unreadable", d.get("retrieval_note", "")
    if d["decision"] == "forward" or (d["decision"] == "include" and d["stage"] == "title_abstract"):
        return "pending", "forwarded to full-text review", because
    return "pending", f"{d['decision']} ({_stage(d['stage'])})", because


def _study_nodes(st, rid):
    return [f"{k}:{rid}" for k in ("rec", "screen", "ft", "elig", "ext", "rob") if st.get(f"{k}:{rid}")]


def _flags_of(st, rid, derived: dict | None = None):
    """A study's stored flags and derived notes. `derived`: attention.by_node(st), built once for a list of studies
    (it reads the whole review)."""
    from .attention import by_node
    derived = by_node(st) if derived is None else derived
    out = []
    for nid in _study_nodes(st, rid):
        for f in st.get(nid)["flags"] + derived.get(nid, []):
            out.append({**{k: f.get(k) for k in ("id", "text", "status", "actor", "source", "ts", "resolution", "derived")}, "node": nid})
    return out


def _comments(st, targets: set) -> list[dict]:
    return [c for c in st.meta.get("comments", []) if c["target"] in targets]


def studies_list(ctx: Ctx) -> list[dict]:
    st = ctx.store
    cited = {}
    for n in st.by_type("synthesis", active_only=True):
        for c in n["data"]["cites"]:
            cited.setdefault(c, []).append(n["data"]["id"])
    from .attention import by_node
    derived = by_node(st)
    rows = []
    for n in st.by_type("record"):
        rid = n["id"].split(":", 1)[1]
        r = n["data"]
        g, s, why = status_of(st, rid)
        fl = _flags_of(st, rid, derived)
        ext, rob = st.get(f"ext:{rid}"), st.get(f"rob:{rid}")
        ft = (st.get(f"ft:{rid}") or {}).get("data", {})
        rows.append({
            "rid": rid, "title": r.get("title") or "(no title)", "first_author": (r.get("authors") or "").split(",")[0],
            "year": r.get("year", ""), "journal": r.get("journal", ""), "pmid": r.get("pmid", ""), "doi": r.get("doi", ""),
            "group": g, "status": s, "reason": why,
            "source": ft.get("kind", "abstract" if r.get("abstract") else "title only"),
            "flags_open": sum(f["status"] == "open" for f in fl), "flags_total": len(fl),
            "extracted": bool(ext and ext["status"] == "active"),
            "rob_overall": (rob["data"]["overall"] if rob and rob["status"] == "active" else ""),
            "rob_confirmed": bool(rob and rob["data"].get("human_confirmed")),
            "cited_in": ", ".join(cited.get(rid, [])),
            "comments": len(_comments(st, {f"study:{rid}"} | set(_study_nodes(st, rid)))),
            "versions": sum(st.get(x)["version"] for x in _study_nodes(st, rid)),
            "updated": max(st.get(x)["updated"] for x in _study_nodes(st, rid)),
        })
    order = {g: i for i, g in enumerate(GROUPS)}
    return sorted(rows, key=lambda x: (order[x["group"]], x["status"], x["rid"]))


def diff_summary(ntype: str, before, after) -> list[str]:
    if before is None:
        return ["created"]
    if not isinstance(before, dict) or not isinstance(after, dict):
        return [f"{before} → {after}"]
    out = []
    if ntype in ("extraction",) and "fields" in after:
        for k, v in after["fields"].items():
            b = (before.get("fields") or {}).get(k, {}).get("value")
            if b != v.get("value"):
                out.append(f"{k}: “{str(b)[:160]}” → “{str(v.get('value'))[:160]}”")
        return out or ["evidence locations / term checks updated"]
    if ntype in ("screen", "eligibility"):
        if before.get("decision") != after.get("decision"):
            out.append(f"decision: {before.get('decision')} → {after.get('decision')}")
        bc = {a.get("id"): a.get("assessment") for a in before.get("criteria", [])}
        for a in after.get("criteria", []):
            if bc.get(a.get("id")) != a.get("assessment"):
                out.append(f"{a.get('id')}: {bc.get(a.get('id'))} → {a.get('assessment')}")
        if before.get("stage") != after.get("stage"):
            out.append(f"stage: {before.get('stage')} → {after.get('stage')}")
        return out or ["evidence / reasons updated"]
    if ntype == "rob" and "domains" in after:
        bd = {x.get("domain"): x.get("judgment") for x in before.get("domains", [])}
        out = [f"{x.get('domain')}: {bd.get(x.get('domain'))} → {x.get('judgment')}" for x in after["domains"]
               if bd.get(x.get("domain")) != x.get("judgment")]
        if before.get("overall") != after.get("overall"):
            out.append(f"overall: {before.get('overall')} → {after.get('overall')}")
        if after.get("human_confirmed") and not before.get("human_confirmed"):
            out.append("confirmed by you")
        return out or ["rationale / evidence updated"]
    if ntype == "synthesis":
        if before.get("text") != after.get("text"):
            out.append(f"text: “{before.get('text', '')[:200]}” → “{after.get('text', '')[:200]}”")
        if before.get("cites") != after.get("cites"):
            out.append(f"cites: {before.get('cites')} → {after.get('cites')}")
        return out or ["scope / verification updated"]
    if ntype == "fulltext":
        return [f"source: {before.get('origin')} → {after.get('origin')} ({after.get('chars')} chars)"]
    keys = [k for k in set(before) | set(after) if before.get(k) != after.get(k)]
    return [f"{k} changed" for k in keys[:6]] or ["updated"]


def _ntype(st, nid):
    n = st.get(nid)
    return n["type"] if n else nid.split(":", 1)[0]


def _cause_text(e: dict) -> str:
    """One change, described as the cause of another: which output, what happened, why."""
    what = {"create": "created", "update": "changed", "status": f"set {e.get('after')}"}.get(e["op"], e["op"].replace("_", " "))
    why = str(e.get("reason") or "").split(". Note:")[0][:160]
    return f"{e['node']} {what}" + (f" ({why})" if why else "")


def node_history(st, node_ids: list[str], effects: bool = False) -> list[dict]:
    """The change log of these outputs. Each entry names the operation that made it and, when another change set it
    off (a decision that made an extraction out of date, say), that change: `because`, so a chain can be followed.
    effects=True: also the changes to other outputs that these set off, and what those set off in turn."""
    ids = set(node_ids)
    by_seq = {e["seq"]: e for e in st.changelog}
    mine: set = set()
    out = []
    for e in st.changelog:
        if e["node"] not in ids and not (effects and mine & set(e.get("caused_by") or [])):
            continue
        mine.add(e["seq"])
        t = _ntype(st, e["node"])
        if e["op"] in ("create", "update"):
            what = diff_summary(t, e.get("before"), e.get("after"))
        elif e["op"] == "status":
            what = [f"status: {e.get('before')} → {e.get('after')}"]
        elif e["op"] == "flag":
            what = [f"flag {(e.get('after') or {}).get('id', '')} raised"]
        elif e["op"] == "resolve_flag":
            what = [f"flag {e.get('before')} resolved"]
        elif e["op"] in ("comment", "resolve_comment"):
            what = [e["op"].replace("_", " ")]
        else:
            what = [e["op"]]
        causes = [by_seq[c] for c in e.get("caused_by") or [] if c in by_seq]
        out.append({"ts": e["ts"], "node": e["node"], "op": e["op"], "actor": e["actor"],
                    "reason": str(e.get("reason") or "")[:600], "changes": what, "seq": e.get("seq"),
                    "operation": e.get("operation"), "caused_by": e.get("caused_by") or [],
                    "because": [{"seq": c.get("seq"), "node": c["node"], "text": _cause_text(c)} for c in causes]})
    return out


def _groups(st, assessments: list[dict], crit: dict) -> list[dict]:
    """The any_of groups of a study's assessments: name, members, and where the group stands (met when any member is
    met: `via` names those members; not met when every member is not met; else unclear), as screening.rule_decision
    counts it."""
    from .stages.planning import group_names
    names = group_names((st.get("protocol") or {}).get("data") or {})
    out: dict[str, dict] = {}
    for a in assessments:
        c = crit.get(a.get("id")) or {}
        if c.get("type") != "inclusion" or not c.get("any_of"):
            continue
        g = out.setdefault(str(c["any_of"]), {"id": str(c["any_of"]), "name": names.get(str(c["any_of"]), ""), "members": [], "vals": []})
        g["members"].append(a.get("id"))
        g["vals"].append(a.get("assessment"))
    for g in out.values():
        vals = g.pop("vals")
        g["via"] = [m for m, v in zip(g["members"], vals) if v == "met"]
        g["status"] = "met" if g["via"] else "not_met" if all(v == "not_met" for v in vals) else "unclear"
    return list(out.values())


def _changesets(ctx: Ctx, rid: str | None = None) -> list[dict]:
    d = ctx.run_dir / "feedback"
    out = []
    if not d.exists():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            cs = json.loads(p.read_text())
        except ValueError:
            continue
        nodes = [c["node"] for c in cs.get("changes", [])]
        if rid and not (cs.get("rid") == rid or (cs.get("target") and study_of(cs["target"]) == rid)
                        or any(study_of(x) == rid for x in nodes)):
            continue
        out.append({"id": cs["id"], "kind": cs.get("kind", "feedback"), "status": cs.get("status"),
                    "target": cs.get("target"), "request": cs.get("feedback", ""), "verdict": cs.get("verdict"),
                    "explanation": cs.get("explanation", ""), "model": cs.get("model", ""),
                    "cost_usd": cs.get("cost_usd"), "created": cs.get("created"),
                    "changes": [{"node": c["node"], "role": c.get("role"),
                                 "what": diff_summary(_ntype(ctx.store, c["node"]), c.get("before"), c.get("after"))}
                                for c in cs.get("changes", [])]})
    return sorted(out, key=lambda x: -(x["created"] or 0))


def _ev(x: dict) -> list[dict]:
    return [{"sid": s.get("sid"), "section": s.get("section"), "text": s.get("text", "")[:500]}
            for s in (x.get("spans") or [])]


def study_detail(ctx: Ctx, rid: str, with_text: bool = False) -> dict:
    st = ctx.store
    rec = record_of(st, rid)
    if not rec:
        raise KeyError(rid)
    crit = criteria_by_id(st)
    g, s, why = status_of(st, rid)
    ftn, ext, rob = (st.get(f"{k}:{rid}") for k in ("ft", "ext", "rob"))
    sc = selection.study_node(st, rid)       # the study's eligibility: title/abstract and full-text nodes together
    out = {"rid": rid, "group": g, "status": s, "reason": why,
           "record": {k: rec.get(k) for k in ("title", "authors", "journal", "year", "pmid", "doi", "pmcid",
                                              "pub_types", "abstract", "source")},
           "links": links(rec, (ftn or {}).get("data")),
           "pdf_wanted": bool(state.pdf_request(st, rid).get("wanted")),
           "pdf_unavailable": bool(state.pdf_request(st, rid).get("unavailable"))}
    if ftn:
        f = ftn["data"]
        out["source"] = {k: f.get(k) for k in ("kind", "origin", "pmcid", "chars", "local_file", "auto_pdf", "auto_text", "auto_pdf_status", "oa_used")}
        if with_text:
            out["source"]["text"] = f.get("text", "")
    if sc:
        d = sc["data"]
        out["screening"] = {
            "decision": d["decision"], "stage": d.get("stage"), "because": d.get("because", []),
            "rule": d.get("rule"), "rule_reason": d.get("rule_reason"), "human_decision": d.get("human_decision"),
            "llm_decision": d.get("llm_decision"), "llm_reason": d.get("reason"), "version": sc["version"],
            "decided_by": d.get("decided_by"), "eligibility_review": d.get("eligibility_review"),
            "screen_verify": d.get("screen_verify"),
            "title_abstract": d.get("title_abstract"),
            "criteria": [{"id": a.get("id"), "type": (crit.get(a.get("id")) or {}).get("type"),
                          "text": (crit.get(a.get("id")) or {}).get("text", ""), "assessment": a.get("assessment"),
                          "any_of": (crit.get(a.get("id")) or {}).get("any_of"),
                          "reason": a.get("reason") or "", "model_assessment": a.get("model_assessment"),
                          "settled": a.get("settled"),
                          "evidence": _ev(a), "check": (a.get("check") or {}).get("status")}
                         for a in d.get("criteria", [])],
            "groups": _groups(st, d.get("criteria", []), crit)}
    if ext:
        from .rows import columns_of, is_rows
        spec = {f["name"]: f for f in ctx.topic.get("extraction_fields") or []}

        def _rows(k, v):
            if not (k in spec and is_rows(spec[k])):
                return {}
            return {"columns": [c["name"] for c in columns_of(spec[k])],
                    "rows": [{**{c: r.get(c) for c in (x["name"] for x in columns_of(spec[k]))}, "evidence": _ev(r),
                              "check": (r.get("check") or {}).get("status"), "uncovered": r.get("uncovered") or [],
                              "off_list": r.get("off_list") or [], "note": r.get("note") or "",
                              "estimated": r.get("estimated") or [], "figure_read": r.get("figure_read")} for r in v.get("rows") or []]}
        out["extraction"] = {"status": ext["status"], "version": ext["version"], "source_kind": ext["data"].get("source_kind"),
                             "fields": [{"name": k, "value": v.get("value"), "evidence": _ev(v),
                                         "check": (v.get("check") or {}).get("status"), "terms": v.get("terms", []),
                                         "uncovered": v.get("uncovered") or [], "note": v.get("note") or "", "edited": v.get("edited"),
                                         **_rows(k, v)}
                                        for k, v in ext["data"]["fields"].items()]}
    if rob:
        from .stages.rob import reasons_of as rob_reasons
        out["rob"] = {"status": rob["status"], "version": rob["version"], "overall": rob["data"].get("overall"),
                      "confirmed": rob["data"].get("human_confirmed"),
                      "reasons": [r["text"] for r in rob_reasons(rob["data"])], "verify": rob["data"].get("rob_verify"),
                      "domains": [{"domain": x.get("domain"), "judgment": x.get("judgment"), "rationale": x.get("rationale"),
                                   "judgment_agent": x.get("judgment_agent"), "human_note": x.get("human_note"),
                                   "decided_by": x.get("decided_by"),
                                   "evidence": _ev(x)} for x in rob["data"]["domains"]]}
    out["synthesis"] = [{"id": n["id"], "text": n["data"]["text"], "cites": n["data"]["cites"],
                         "support": (n["data"].get("verification") or {}).get("support")}
                        for n in st.by_type("synthesis", active_only=True) if rid in n["data"]["cites"]]
    nodes = _study_nodes(st, rid)
    out["flags"] = _flags_of(st, rid)
    out["comments"] = _comments(st, {f"study:{rid}"} | set(nodes))
    out["proposals"] = _changesets(ctx, rid)
    out["history"] = node_history(st, nodes, effects=True)   # with what its changes set off (statements, say)
    out["nodes"] = nodes
    return out


def study_markdown(d: dict) -> str:
    r = d["record"]
    L = [f"# [{d['rid']}] {r.get('title')}", "",
         f"{r.get('authors', '')}. *{r.get('journal', '')}* {r.get('year', '')}.",
         " · ".join(f"[{k}]({v})" for k, v in d["links"].items()), "",
         f"**Status:** {d['status']}" + (f" ({d['reason']})" if d.get("reason") else "")]
    if d.get("source"):
        L.append(f"**Source used:** {d['source'].get('kind')} ({d['source'].get('origin') or d['source'].get('kind')}, {d['source'].get('chars')} chars)")
    if d.get("screening"):
        s = d["screening"]
        L += ["", "## Screening", f"Decision **{s['decision']}** at {s['stage']}; because {', '.join(s['because']) or '-'}"]
        if s.get("rule"):
            L.append(f"Rule: {s['rule']}: {s.get('rule_reason')}")
        if s.get("human_decision"):
            L.append(f"Your decision: {s['human_decision']}")
        for c in s["criteria"]:
            ev = " ".join(f"[{e['sid']}] “{e['text'][:200]}”" for e in c["evidence"])
            L.append(f"- {c['id']} ({c['type']}) **{c['assessment']}**: {c['text']}  {ev}")
    if d.get("extraction"):
        L += ["", "## Extracted data", "| Item | Value | Evidence |", "|---|---|---|"]
        for f in d["extraction"]["fields"]:
            ev = "<br>".join(f"{e['sid']} ({e['section']}): “{e['text'][:200]}”" for e in f["evidence"])
            v = str(f["value"]).replace("|", "/").replace("\n", " ")
            if f.get("edited"):
                v += f" *(edited by you; was: {str(f['edited'].get('before'))[:80]})*"
            L.append(f"| {f['name']} | {v} | {ev.replace('|', '/')} |")
        for f in d["extraction"]["fields"]:
            if f.get("rows"):
                cols = f["columns"]
                L += ["", f"### {f['name']}", "| # | " + " | ".join(cols) + " | evidence |", "|---" * (len(cols) + 2) + "|"]
                L += [f"| {i} | " + " | ".join("" if r.get(c) is None else str(r[c]).replace("|", "/") for c in cols)
                      + f" | {' '.join(e['sid'] for e in r['evidence'])} |" for i, r in enumerate(f["rows"], 1)]
    if d.get("rob"):
        L += ["", f"## Risk of bias (overall {d['rob']['overall']}{', confirmed' if d['rob'].get('confirmed') else ', draft'})"]
        for x in d["rob"]["domains"]:
            L.append(f"- {x['domain']}: **{x['judgment']}**. {x.get('rationale') or ''}")
    if d.get("synthesis"):
        L += ["", "## Cited in the synthesis"] + [f"- {s['id']}: {s['text']}" for s in d["synthesis"]]
    if d.get("flags"):
        L += ["", "## Flags"] + [f"- {f['id']} [{f['status']}] {f['node']} ({f.get('source')}): {f['text']}"
                                 + (f" → {f['resolution']}" if f.get("resolution") else "") for f in d["flags"]]
    if d.get("comments"):
        L += ["", "## Comments"] + [f"- {c['id']} [{c['status']}] on {c['target']}: {c['text']}" for c in d["comments"]]
    if d.get("proposals"):
        L += ["", "## Change proposals"] + [f"- {p['id']} ({p['kind']}, {p['status']}): {p['request'][:200]}" for p in d["proposals"]]
    if d.get("history"):
        L += ["", "## History"] + [f"- {time.strftime('%Y-%m-%d %H:%M', time.localtime(h['ts']))} {h['node']} {h['op']} "
                                   f"by {h['actor']}: {'; '.join(h['changes'])} ({h['reason'][:160]})" for h in d["history"]]
    return "\n".join(L) + "\n"


def to_csv(rows: list[dict]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    for r in rows:
        w.writerow({k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in r.items()})
    return buf.getvalue()


def review_export(ctx: Ctx, with_text: bool = False) -> dict:
    st = ctx.store
    return {"exported": time.time(), "run": ctx.run_dir.name,
            "protocol": (st.get("protocol") or {}).get("data"),
            "synthesis": [{"id": n["id"], **{k: n["data"].get(k) for k in ("text", "cites", "scope")},
                           "support": (n["data"].get("verification") or {}).get("support"), "version": n["version"]}
                          for n in st.by_type("synthesis", active_only=True)],
            "comments": [c for c in st.meta.get("comments", []) if not c["target"].startswith(("study:", "rec:", "screen:", "ft:", "ext:", "rob:"))],
            "studies": [study_detail(ctx, r["rid"], with_text) for r in studies_list(ctx)]}


def _jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def history(ctx: Ctx, limit: int = 400, actor: str = "", q: str = "") -> dict:
    st = ctx.store
    log = [e for e in st.changelog if (not actor or e["actor"] == actor) and (not q or q in e["node"] or q in str(e.get("reason", "")))]
    log = node_history(st, list({e["node"] for e in log}))
    if actor:
        log = [e for e in log if e["actor"] == actor]
    if q:
        log = [e for e in log if q in e["node"] or q in e["reason"]]
    from .stagespec import KEYS
    usage = _jsonl(ctx.run_dir / "usage.jsonl")
    by_cell = {}      # (stage, role): calls, cache hits, cost, the models and what the calls did (tags)
    for u in usage:
        k = (u.get("stage") or "", u.get("role") or "")
        t = by_cell.setdefault(k, {"stage": k[0], "role": k[1], "calls": 0, "cached": 0, "usd": 0.0, "last": 0,
                                   "models": set(), "tags": set()})
        t["calls"] += 1
        t["cached"] += int(bool(u.get("cached")))
        t["usd"] += float(u.get("usd", 0))
        t["last"] = max(t["last"], u.get("ts", 0))
        t["models"].add(u.get("model") or "")
        t["tags"].add(u.get("tag") or "")
    order = {k: i for i, k in enumerate(KEYS)}
    cells = sorted(by_cell.values(), key=lambda x: (order.get(x["stage"], 99), x["stage"], x["role"]))
    return {"changelog": log[-limit:][::-1], "changelog_total": len(log),
            "proposals": _changesets(ctx),
            "decisions": _jsonl(ctx.run_dir / "human_decisions.jsonl")[::-1][:limit],
            "comments": st.meta.get("comments", [])[::-1],
            "llm_by_cell": [{**c, "models": sorted(c["models"]), "tags": sorted(c["tags"])} for c in cells]}

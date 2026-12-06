"""Stage 6: narrative synthesis as citeable statements, each verified against cited data."""
from __future__ import annotations

import json
import time
import re

from .. import prompts, schemas
from ..context import Ctx
from .extraction import abstract_mark, table_text
from .rob import rob_text
from .. import selection


def statement_deps(st, cites: list[str]) -> list[str]:
    deps = [d for d in ("cfg:question", "cfg:meta_analysis") if st.get(d)]
    for rid in cites:
        for kind in ("ext", "rob"):
            if st.get(f"{kind}:{rid}"):
                deps.append(f"{kind}:{rid}")
    return deps


def related_studies(ctx: Ctx, rid: str) -> list[str] | None:
    """The included studies whose rows fall in the same outcome groups as this study's rows (the meta-analysis plan's
    grouping): what taking it into the synthesis needs to see besides the statements. None without a plan (then the
    whole extraction table is shown)."""
    from .. import meta
    plan = meta.plan_of(ctx.topic)
    if not plan:
        return None
    st = ctx.store

    def keys(r):
        ext = st.get(f"ext:{r}")
        rows = ((ext["data"]["fields"].get(plan["field"]) or {}).get("rows") or []) if ext and ext["status"] == "active" else []
        return {tuple(meta.refined(x, plan).values()) for x in rows if not meta.left_out(x, plan)}
    mine = keys(rid)
    return sorted(r for r in st.included_ids() if r != rid and keys(r) & mine)


def reconcile_citations(st, text: str, cites: list[str]) -> tuple[list[str], list[str]]:
    """Deterministic citation guard: every included study id mentioned in the text must be in
    `cites`; ids of studies that are not (or no longer) included are dropped."""
    import re
    included = set(st.included_ids())
    mentioned = [m for m in re.findall(r"\b(\d{6,9}|d[0-9a-f]{10})\b", text) if m in included]
    fixes = []
    out = []
    for c in cites:
        if c in included and c not in out:
            out.append(c)
        elif c not in included:
            fixes.append(f"dropped non-included {c}")
    for m in mentioned:
        if m not in out:
            out.append(m)
            fixes.append(f"added {m} (mentioned in text)")
    return out, fixes


RETIRED = "retired"   # a statement that cited studies and has none left: no included study supports it


def retire_if_uncited(st, sid: str, had_cites: bool) -> bool:
    """A statement whose every cited study is gone is taken out of the synthesis (status retired),
    not left standing without evidence. Statements written without citations are left alone."""
    n = st.get(sid)
    if had_cites and n and n["status"] == "active" and not n["data"].get("cites"):
        st.set_status(sid, RETIRED, reason="no included study supports it any more (all cited studies removed)")
        return True
    return False


def write_statements(ctx: Ctx, statements: list[dict], reason: str, actor: str = "agent"):
    st = ctx.store
    keep = set()
    for s in statements:
        if not isinstance(s, dict) or not s.get("id") or not s.get("text"):
            continue
        sid = f"syn:{s['id']}"
        old = st.get(sid)
        if old is not None and old["status"] != "active":   # an id of a retired statement: give the new one a fresh id
            k = max([int(x["data"]["id"][1:]) for x in st.by_type("synthesis") if str(x["data"].get("id", ""))[1:].isdigit()] + [0]) + 1
            s = {**s, "id": f"S{k}"}
            sid = f"syn:{s['id']}"
        keep.add(sid)
        cites = [str(c).strip("[] ") for c in s.get("cites", [])]
        cites, fixes = reconcile_citations(st, s["text"], cites)
        data = {"id": s["id"], "text": s["text"], "cites": cites, "scope": s.get("scope", "")}
        for k in ("pooled", "basis"):         # the pooled result a statement reports, and what it was written from (its check reads it)
            v = s.get(k) or (old["data"].get(k) if old is not None and old["status"] == "active" else None)
            if v:                             # a rewording (taking in a new study) keeps its group; refresh_pooled updates it
                data[k] = v
        if fixes:
            data["citation_fixes"] = fixes
        old = st.get(sid)
        if old is None or {k: old["data"].get(k) for k in ("id", "text", "cites", "scope")} != \
                {k: data[k] for k in ("id", "text", "cites", "scope")}:
            st.write(sid, "synthesis", data, depends_on=statement_deps(st, cites), reason=reason, actor=actor)
            if retire_if_uncited(st, sid, bool(old and old["data"].get("cites"))):
                keep.discard(sid)
    return keep


def not_retrieved(st) -> int:
    """Forwarded reports with no usable full text (not retrieved, or an unreadable file)."""
    return sum(1 for n in selection.study_nodes(st) if n["data"]["decision"] in ("fulltext_unavailable", "parse_failed"))


def coverage_note(st) -> str:
    """One sentence for the report: what the synthesis rests on and what was missing."""
    from .. import state
    w = (st.get(state.SCOPE) or {}).get("data", {}).get("written_with") or {}
    now = not_retrieved(st)
    inc = len(st.included_ids())
    parts = []
    if w:
        parts.append(f"The synthesis was first written on {w.get('included')} included studies while {w.get('not_retrieved')} "
                     f"forwarded reports had no full text ({w.get('when')})")
        if inc != w.get("included") or now != w.get("not_retrieved"):
            parts.append(f"it now rests on {inc} included studies with {now} reports still not retrieved")
    elif now:
        parts.append(f"{now} forwarded reports had no full text when this report was made")
    return ("; ".join(parts) + ".") if parts else ""


def pooled_text(g: dict) -> str:
    """One pooled group as text for a prompt: the estimate, its interval, heterogeneity and the sensitivity analyses."""
    P = g["pooled"]
    L = [f"{' · '.join(g['group'].values())} ({g['measure']}, treated / control): pooled ratio {P['ratio']:.2f} "
         f"(95% CI {P['ratio_ci'][0]:.2f} to {P['ratio_ci'][1]:.2f}), {P['k']} studies, random effects with the Hartung-Knapp interval; "
         f"I² = {P['i2']:.0f}%" + (f"; 95% prediction interval {P['ratio_prediction'][0]:.2f} to {P['ratio_prediction'][1]:.2f}"
                                  if P.get("ratio_prediction") else "") + "."]
    for name, x in (g.get("sensitivity") or {}).items():
        L.append(f"Sensitivity, {name}: " + (f"ratio {x['ratio']:.2f} (95% CI {x['ratio_ci'][0]:.2f} to {x['ratio_ci'][1]:.2f}), {x['k']} studies."
                                             if "ratio" in x else f"only {x['k']} studies left, not pooled."))
    n_est = sum(1 for s in g["studies"] if s["estimated"])
    if n_est:
        L.append(f"{n_est} of {P['k']} studies contribute values estimated from a figure (not reported numbers).")
    return "\n".join(L)


def pooled_sentence(g: dict) -> str:
    """The pooled finding of a group in plain words, written by rule from the computed result (no model call): what a
    statement falls back to when the pooled numbers change after it was written."""
    P = g["pooled"]
    r, (lo, hi) = P["ratio"], P["ratio_ci"]
    what = " · ".join(g["group"].values())
    size = "the same as" if abs(r - 1) < 0.005 else f"{abs(r - 1) * 100:.0f}% {'lower' if r < 1 else 'higher'} than"
    head = f"{what}: across {P['k']} studies the pooled {g['measure']} (treated / control) was {r:.2f} (95% CI {lo:.2f} to {hi:.2f})"
    s = [f"{head}: the point estimate is {size} in controls, but the interval includes no effect, so no clear difference "
         "was shown." if lo <= 1 <= hi else f"{head}, that is {size} in controls; the interval excludes no effect."]
    het = "consistent" if P["i2"] < 30 else "moderately inconsistent" if P["i2"] < 60 else "inconsistent" if P["i2"] < 90 else "highly inconsistent"
    pr = P.get("ratio_prediction")
    s.append(f"The studies were {het} (I² = {P['i2']:.0f}%" + (f"; 95% prediction interval {pr[0]:.2f} to {pr[1]:.2f}" if pr else "") + ").")
    for name, x in (g.get("sensitivity") or {}).items():
        lead = {"reported numbers only": "With reported numbers only (no values estimated from figures)",
                "without high risk of bias": f"Without the studies {g.get('high_risk_rule') or 'at high risk of bias'}"
                }.get(name, f"Sensitivity ({name})")
        s.append(f"{lead}, " + (f"{x['k']} studies gave {x['ratio']:.2f} (95% CI {x['ratio_ci'][0]:.2f} to {x['ratio_ci'][1]:.2f})."
                                     if "ratio" in x else f"only {x['k']} {'study was' if x['k'] == 1 else 'studies were'} left, too few to pool."))
    n_est = sum(1 for x in g["studies"] if x["estimated"])
    if n_est:
        s.append(f"{n_est} of {P['k']} studies contribute values estimated from a figure, not reported numbers.")
    n_high = sum(1 for x in g["studies"] if x.get("high_risk"))
    if n_high:
        s.append(f"{'All' if n_high == P['k'] else n_high} of the {P['k']} studies were {g.get('high_risk_rule') or 'at high risk of bias'}.")
    return " ".join(s)


def group_key(pooled: str) -> str:
    """The group a pooled statement reports, read from its pooled text (pooled_text starts "<group> (<measure>,")."""
    return pooled.split(", treated / control)", 1)[0]


_ESTIMATE = re.compile(r"pooled ratio ([\d.]+) \(95% CI ([\d.]+) to ([\d.]+)\)")


def reports_estimate(text: str, pooled: str) -> bool:
    """Whether a statement quotes its group's pooled estimate: the ratio and a bound of its interval."""
    m = _ESTIMATE.search(pooled or "")
    has = lambda x: re.search(rf"(?<![\d.]){re.escape(x)}(?!\d)", text) is not None
    return bool(m) and has(m.group(1)) and (has(m.group(2)) or has(m.group(3)))


REFRESH_SOURCE = "pooled_refresh"


def refresh_pooled(ctx: Ctx, reason: str, skip: set | None = None) -> list[dict]:
    """The statements of a grouped synthesis brought to the current analysis by rule, without a model call: after an
    extracted value, a risk-of-bias rating or the included studies changed, the pooled numbers a statement was
    written from may no longer hold, and a model revising its wording does not know the new ones.

    A statement whose pooled result or basis changed: if it quotes the old estimate it is rewritten as
    pooled_sentence (the numbers are computed, so they are right); otherwise its own words stay and what it rests on
    (`pooled`, `basis`, citations within the group) is updated, so its check reads the new result. Both lose their
    old check (to be checked again). A statement a person edited is not rewritten, and one whose group is no longer
    pooled is not changed: both get a flag for a person. `skip`: statements to leave alone (a changed pooling plan:
    the synthesis is written again). Returns [{node, how, before, after}], how = rewritten | basis | flagged."""
    from .. import graph, meta
    plan = meta.plan_of(ctx.topic)
    if not plan:
        return []
    st = ctx.store
    res = meta.analyse(ctx)
    pooled = {group_key(pooled_text(g)): g for g in res["groups"] if g["pooled"]}
    every = {" · ".join(g["group"].values()) + f" ({g['measure']}": g for g in res["groups"]}
    out = []
    for n in st.by_type("synthesis", active_only=True):
        d = n["data"]
        if not d.get("pooled") or n["id"] in (skip or set()):
            continue
        key = group_key(d["pooled"])
        g = pooled.get(key)
        if g is None:
            now = every.get(key)
            why = (f"Its outcome group ({key.split(' (')[0]}) is no longer pooled: {now['k']} "
                   f"{'study' if now['k'] == 1 else 'studies'} now, fewer than {res['min_studies']}." if now else
                   f"Its outcome group ({key.split(' (')[0]}) is no longer in the analysis (the extracted rows or the "
                   "pooling plan changed).")
            if _flag_once(st, n["id"], why + " Check the statement, or retire it."):
                out.append({"node": n["id"], "how": "flagged", "before": d, "after": d})
            continue
        ptxt, studies, rob = group_basis(ctx, plan, g)
        basis = POOLED_BASIS.format(ptxt, studies, rob)
        by_rule = bool(d.get("written_by_rule") or d.get("refreshed_from"))   # written by the rule: it follows the rule
        if ptxt == d["pooled"] and basis == d.get("basis") and not (by_rule and d["text"] != pooled_sentence(g)):
            if graph.stale_reasons(st, n["id"]):
                st.touch(n["id"])        # what it rests on is what the analysis gives now (a plan change that left it so)
            continue
        if graph.human_pinned(n):
            if ptxt != d["pooled"] and _flag_once(st, n["id"], "The pooled result was computed again after you edited "
                                                  "this statement; it now reads: " + pooled_sentence(g)):
                out.append({"node": n["id"], "how": "flagged", "before": d, "after": d})
            continue
        rids = [s["rid"] for s in g["studies"]]
        new = {k: v for k, v in d.items() if k not in ("verification", "citation_fixes")}
        new.update(pooled=ptxt, basis=basis)
        if by_rule or (ptxt != d["pooled"] and reports_estimate(d["text"], d["pooled"])):
            new.update(text=pooled_sentence(g), cites=rids, refreshed_from=d.get("refreshed_from") or {"text": d["text"], "pooled": d["pooled"]})
            how = "rewritten"
        else:
            new["cites"] = [c for c in d["cites"] if c in rids] or rids
            how = "basis"
        st.write(n["id"], "synthesis", new, depends_on=statement_deps(st, new["cites"]), reason=reason)
        for f in st.get(n["id"])["flags"]:
            if f["status"] == "open" and f.get("source") == "synthesis_verify":
                st.resolve_flag(n["id"], f["id"], "the pooled result was computed again; the statement is checked again",
                                actor="agent")
        out.append({"node": n["id"], "how": how, "before": d, "after": st.get(n["id"])["data"]})
    return out


def add_pooled(ctx: Ctx, reason: str) -> list[str]:
    """A statement for each pooled group that has none (a changed plan made a new group), written by rule from its
    pooled result (pooled_sentence; no model call), to be checked like any other. Returns the new statement ids."""
    from .. import meta
    plan = meta.plan_of(ctx.topic)
    if not plan:
        return []
    st = ctx.store
    have = {group_key(n["data"]["pooled"]) for n in st.by_type("synthesis", active_only=True) if n["data"].get("pooled")}
    new = []
    for g in meta.analyse(ctx)["groups"]:
        if not g["pooled"] or group_key(pooled_text(g)) in have:
            continue
        k = max([int(x["data"]["id"][1:]) for x in st.by_type("synthesis") if str(x["data"].get("id", ""))[1:].isdigit()] + [0]) + 1
        ptxt, studies, rob = group_basis(ctx, plan, g)
        rids = [s["rid"] for s in g["studies"]]
        st.write(f"syn:S{k}", "synthesis", {"id": f"S{k}", "text": pooled_sentence(g), "cites": rids,
                                             "scope": " · ".join(g["group"].values()), "pooled": ptxt,
                                             "basis": POOLED_BASIS.format(ptxt, studies, rob), "written_by_rule": True},
                 depends_on=statement_deps(st, rids), reason=reason)
        new.append(f"syn:S{k}")
    return new


def _flag_once(st, sid: str, text: str) -> bool:
    """One open flag of the refresh per statement: False when this one is already there; an earlier one it replaces
    is resolved."""
    flags = [f for f in st.get(sid)["flags"] if f["status"] == "open" and f.get("source") == REFRESH_SOURCE]
    if any(f["text"] == text for f in flags):
        return False
    for f in flags:
        st.resolve_flag(sid, f["id"], "replaced by a newer check of the pooled result", actor="agent")
    st.flag(sid, text, actor="agent", source=REFRESH_SOURCE)
    return True


def group_basis(ctx: Ctx, plan: dict, g: dict) -> tuple[str, str, str]:
    """What a pooled group's statements rest on, as text: (pooled result, its studies with their effects and rows,
    their risk of bias). The writer and the check both get exactly this."""
    from .. import rows
    st = ctx.store
    cols = rows.columns_of(next(f for f in ctx.topic["extraction_fields"] if f["name"] == plan["field"]))
    lines = []
    for s in g["studies"]:
        ext = st.get(f"ext:{s['rid']}")
        got = (ext["data"]["fields"][plan["field"]].get("rows")) or []
        lines.append(f"[{s['rid']}]{abstract_mark(ext)} {s['label']}: ratio {s['ratio']:.2f} (95% CI {s['ratio_ci'][0]:.2f} to {s['ratio_ci'][1]:.2f})"
                     + (f", weight {s['weight']:.0f}%" if "weight" in s else "") + (", estimated from a figure" if s["estimated"] else "")
                     + (", left out without high risk of bias" if s["high_risk"] else "") + ("; " + "; ".join(s["notes"]) if s["notes"] else ""))
        lines += [f"    row {i}: {rows.row_text(got[i - 1], cols)}" for i in s["rows"] if i <= len(got)]
    rob = rob_text(ctx, [s["rid"] for s in g["studies"]]) or "(not assessed)"
    if g.get("high_risk_rule"):     # the rule of the sensitivity analysis is not the overall rating: say which is which
        out = [s["label"] for s in g["studies"] if s["high_risk"]]
        rob = (f"The sensitivity analysis without high risk of bias leaves out the studies {g['high_risk_rule']}: "
               f"{', '.join(out) or 'none'} ({len(out)} of {len(g['studies'])}). The overall ratings below count every domain, "
               "so they can rate more studies high than that analysis leaves out.\n" + rob)
    return pooled_text(g), "\n".join(lines), rob


def unpooled_basis(ctx: Ctx, plan: dict, res: dict) -> tuple[str, str, str] | None:
    """The groups that were not pooled, as text: per group the studies by direction of effect; why rows could not be
    used; the names of the pooled groups. None when the plan names no direction column or nothing is left."""
    from collections import defaultdict
    from .. import meta
    st = ctx.store
    dcol = (plan.get("columns") or {}).get("direction")
    if not dcol:
        return None
    pooled = [g for g in res["groups"] if g["pooled"]]
    done = {tuple(g["group"].values()) for g in pooled}
    votes: dict = defaultdict(lambda: defaultdict(set))
    for rid in st.included_ids():
        ext = st.get(f"ext:{rid}")
        for r in ((ext["data"]["fields"].get(plan["field"]) or {}).get("rows") or []) if ext and ext["status"] == "active" else []:
            if meta.left_out(r, plan) or not r.get(dcol):
                continue
            key = tuple(meta.refined(r, plan).values())
            if key not in done:
                votes[key][r[dcol]].add(rid)
    ids = lambda v: ", ".join(x + abstract_mark(st.get(f"ext:{x}")) for x in sorted(v)[:8]) + (", …" if len(v) > 8 else "")
    lines = [f"- {' · '.join(k)}: " + "; ".join(f"{d}: {len(v)} ({ids(v)})"
                                                for d, v in sorted(by.items(), key=lambda x: -len(x[1])))
             for k, by in sorted(votes.items(), key=lambda x: -len(set().union(*x[1].values()))) if len(set().union(*by.values())) >= 2]
    if not lines:
        return None
    return ("\n".join(lines[:80]), "; ".join(f"{k}: {v}" for k, v in res["not_used"].items()),
            "; ".join(" · ".join(g["group"].values()) for g in pooled) or "none")


POOLED_BASIS = "POOLED RESULT (computed by code; its numbers are correct by construction):\n{}\n\nSTUDIES IN THIS GROUP " \
               "(effect of each; the extracted rows it comes from):\n{}\n\nRISK OF BIAS (per study: overall and each domain):\n{}"
UNPOOLED_BASIS = "OUTCOME GROUPS NOT POOLED (studies by direction of effect, with their ids):\n{}\n\nWHY ROWS COULD NOT BE USED " \
                 "IN THE POOLING (rows, by reason): {}\n\nPOOLED GROUPS: {}"


def _grouped(ctx: Ctx, plan: dict) -> list[dict]:
    """A review with a meta-analysis plan: one call per pooled group (its pooled result, its studies' rows), and one
    for what could not be pooled. The whole extraction table is never sent in one prompt. Each statement keeps what
    it was written from (`basis`), which is what its check and repair read."""
    from .. import meta
    res = meta.analyse(ctx)
    pooled = [g for g in res["groups"] if g["pooled"]]

    def one(g):
        ptxt, studies, rob = group_basis(ctx, plan, g)
        rids = [s["rid"] for s in g["studies"]]
        out = ctx.writer.chat(ctx.msgs(prompts.SYNTH_POOLED.format(
            question=ctx.topic["question"], group=" · ".join(g["group"].values()) + f" ({g['measure']})", pooled=ptxt,
            studies=studies, rob=rob)), tag="synthesis")
        return [{**s, "pooled": ptxt, "basis": POOLED_BASIS.format(ptxt, studies, rob),
                 "cites": [c for c in (s.get("cites") or rids) if str(c).strip("[] ") in rids] or rids}
                for s in out.get("statements", []) if isinstance(s, dict) and s.get("text")]
    statements = [s for ss in ctx.map(one, pooled, label="Writing the synthesis") for s in ss]
    have = {s["pooled"] for s in statements}
    missing = [" · ".join(g["group"].values()) for g in pooled if group_basis(ctx, plan, g)[0] not in have]   # declined or unusable
    ub = unpooled_basis(ctx, plan, res)
    if ub:
        from ..llm import Refused, UnusableReply
        try:
            out = ctx.writer.chat(ctx.msgs(prompts.SYNTH_UNPOOLED.format(question=ctx.topic["question"], groups=ub[0], not_used=ub[1],
                                                                        pooled=ub[2])), tag="synthesis")
            statements += [{**s, "basis": UNPOOLED_BASIS.format(*ub)} for s in out.get("statements", []) if isinstance(s, dict) and s.get("text")]
        except (Refused, UnusableReply) as e:     # the pooled groups written so far are kept
            ctx.log(f"[synthesis] the groups not pooled were not written: {str(e)[:160]}")
            missing.append("the groups not pooled")
    if missing:
        ctx.log(f"[synthesis] no statements for: {'; '.join(missing)} (declined or unusable; write the synthesis again to retry)")
    return [{**s, "id": f"S{i}"} for i, s in enumerate(statements, 1)]


def synthesize(ctx: Ctx) -> int:
    from .. import meta
    plan = meta.plan_of(ctx.topic)
    if plan:
        statements = _grouped(ctx, plan)
    else:
        out = ctx.writer.chat(ctx.msgs(prompts.SYNTH.format(question=ctx.topic["question"], table=table_text(ctx),
                                                           rob=rob_text(ctx))), tag="synthesis")
        statements = out.get("statements", [])
    keep = write_statements(ctx, statements, "synthesis drafted")
    for n in ctx.store.by_type("synthesis", active_only=True):   # a re-written synthesis replaces the old one
        if n["id"] not in keep:
            ctx.store.set_status(n["id"], "superseded", reason="synthesis re-written")
    from .. import state
    state.set_considered(ctx.store, ctx.store.included_ids(), written_with={
        "included": len(ctx.store.included_ids()), "not_retrieved": not_retrieved(ctx.store), "when": time.strftime("%Y-%m-%d %H:%M")})
    ctx.log(f"[synthesis] {len(statements)} statements")
    if ctx.cfg["pipeline"].get("verify_synthesis", True):
        check(ctx, [n["id"] for n in ctx.store.by_type("synthesis", active_only=True)])
    ctx.save()
    return len(statements)


# a claim that something is absent from the included studies' data (then every study's data is shown to the check);
# hedges such as "evidence is limited" or "few studies" are not absence claims
ABSENCE = re.compile(r"\b(not reported|not available|not provided|not stated|not measured|not estimated|"
                     r"no (data|stud(y|ies)|estimates?|values?|parameters?) (were |was |are |is )?(reported|available|provided|identified|found)|"
                     r"none of the (included )?studies|in (none|no) (of the )?(included )?stud(y|ies))\b", re.I)


def statement_evidence(ctx: Ctx, cites: list[str], text: str = "", basis: str = "") -> str:
    """The cited studies' data with quotes; for a statement that says something is absent or not reported,
    every included study's data as well, so the check can find what the statement says is missing."""
    if basis:      # a statement of a grouped synthesis: judged on exactly what it was written from
        return basis
    ev = table_text(ctx, cites, with_quotes=True) or "(no active cited studies)"
    if text and ABSENCE.search(text):
        others = [r for r in ctx.store.included_ids() if r not in cites]
        if others:
            ev += "\n\nALL OTHER INCLUDED STUDIES (the statement claims an absence; check these too):\n" + table_text(ctx, others)
    return ev


def has_errors(res: dict | None) -> bool:
    """A check that found something the data contradict or do not contain. Its notes (scope, omissions, wording) are
    not errors: they are shown beside the statement and ask nothing of a person."""
    return bool(res) and (bool(res.get("errors")) or res.get("support") == "unsupported")


def verify_one(ctx: Ctx, sid: str, tag: str = "synthesis_verify") -> dict:
    """Check one statement against what it rests on. Errors raise a flag for a person; a flag of an earlier check of
    the statement is closed first (one open flag of the check per statement)."""
    st = ctx.store
    n = st.get(sid)
    d = n["data"]
    res = ctx.hub.model("synthesis", "verifier").chat(ctx.msgs(prompts.SYNTH_VERIFY.format(sid=d["id"], text=d["text"],
                                                                 evidence=statement_evidence(ctx, d["cites"], d["text"], d.get("basis", "")))), tag=tag, schema=schemas.SYNTH_VERIFY)
    n["data"]["verification"] = res
    for f in n["flags"]:
        if f["status"] == "open" and f.get("source") == "synthesis_verify":
            st.resolve_flag(sid, f["id"], "checked again", actor="agent")
    if has_errors(res):
        errs = res.get("errors") or ["the core claim is not in the cited data"]
        st.flag(sid, f"Self-check found {len(errs)} error{'s' if len(errs) != 1 else ''}: " + "; ".join(errs)[:800],
                actor="agent", source="synthesis_verify")
    return res


def repair_one(ctx: Ctx, sid: str) -> str:
    """One repair of a statement the check found errors in: the stage model fixes them against what the statement
    rests on now (or retires it), then the checker looks again. Errors still found after that stay flagged for a
    person (the checker is one model's opinion). Returns what happened: repaired | repaired_with_errors | retired."""
    st = ctx.store
    n = st.get(sid)
    d = n["data"]
    res = d.get("verification") or {}
    out = ctx.writer.chat(ctx.msgs(prompts.SYNTH_REPAIR.format(
        sid=d["id"], text=d["text"], scope=d.get("scope", ""), cites=", ".join(d["cites"]),
        errors="; ".join(res.get("errors") or ["the core claim is not in the cited data"]), notes="; ".join(res.get("notes") or []) or "none",
        evidence=statement_evidence(ctx, d["cites"], d["text"], d.get("basis", "")))), tag="synthesis_repair")
    for f in n["flags"]:
        if f["status"] == "open" and f.get("source") == "synthesis_verify":
            st.resolve_flag(sid, f["id"], "repaired after the self-check", actor="agent")
    if out.get("retire") or not out.get("text"):
        st.set_status(sid, RETIRED, reason=f"retired after the self-check: {str(out.get('why') or 'no supported version')[:200]}")
        return "retired"
    cites = [str(c).strip("[] ") for c in out.get("cites") or d["cites"]]
    cites = [c for c in cites if c in d["cites"]] or list(d["cites"])      # no study the check did not see
    cites, fixes = reconcile_citations(st, out["text"], cites)
    data = {"id": d["id"], "text": str(out["text"]), "cites": cites, "scope": str(out.get("scope") or d.get("scope", "")),
            "repaired_from": {"text": d["text"], "cites": d["cites"], "check": res}}
    for k in ("pooled", "basis"):
        if d.get(k):
            data[k] = d[k]
    if fixes:
        data["citation_fixes"] = fixes
    st.write(sid, "synthesis", data, depends_on=statement_deps(st, cites), reason="repaired after the self-check")
    if retire_if_uncited(st, sid, True):
        return "retired"
    again = verify_one(ctx, sid, tag="synthesis_verify_repair")
    return "repaired_with_errors" if has_errors(again) else "repaired"


def check(ctx: Ctx, sids: list[str]) -> dict:
    """Check the statements given (pipeline.verify_synthesis is the caller's to test). With pipeline.repair_synthesis,
    each one the check finds an error in is repaired once and checked again. Returns {checked: {support: count},
    repaired: {statement: what happened}}; a statement with no usable reply is left unchecked."""
    from collections import Counter
    st = ctx.store
    sids = [s for s in sids if (st.get(s) or {}).get("status") == "active"]
    if not sids:
        return {"checked": {}, "repaired": {}}
    ctx.map(lambda s: verify_one(ctx, s), sids, label="Checking statements")
    got = Counter((st.get(s)["data"].get("verification") or {}).get("support", "unchecked") for s in sids)
    n_err = sum(1 for s in sids if has_errors(st.get(s)["data"].get("verification")))
    n_notes = sum(1 for s in sids if (st.get(s)["data"].get("verification") or {}).get("notes"))
    ctx.log(f"[synthesis] checked {len(sids)} statements: {dict(got)}; {n_err} with errors, {n_notes} with notes")
    repaired = {}
    if n_err and ctx.cfg["pipeline"].get("repair_synthesis", True):
        bad = [s for s in sids if has_errors(st.get(s)["data"].get("verification"))]
        outs = ctx.map(lambda s: (s, repair_one(ctx, s)), bad, label="Repairing statements")
        repaired = {s: r for s, r in outs if s}
        ctx.log(f"[synthesis] repair round on {len(bad)} statements with errors: {dict(Counter(repaired.values()))}")
    return {"checked": dict(got), "repaired": repaired}


def statements_json(ctx: Ctx) -> str:
    return json.dumps([{k: n["data"][k] for k in ("id", "text", "cites", "scope")}
                       for n in ctx.store.by_type("synthesis", active_only=True)], ensure_ascii=False, indent=1)

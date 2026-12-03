"""Bring the review up to date after human input (decisions, edits), dependency-aware. Files added to the
full-text folder are read and screened at Full-text screening (screening.retrieve_all); what follows from them is
out of date or missing in the later stages like any other change.

sync_dependents(ctx)   make extraction / RoB / synthesis consistent with the current eligibility
                       decisions: extract + assess newly included studies, deactivate excluded ones,
                       integrate new studies into the synthesis and remove excluded ones from it
It writes a change summary to the run log and regenerates the reports.
"""
from __future__ import annotations

from . import state
from .context import Ctx
from .stages import report


def pending_changes(ctx: Ctx) -> dict:
    """What sync_dependents would do (no LLM calls) - used by the UI to-do list."""
    st = ctx.store
    inc = set(st.included_ids())
    need_extract = sorted(r for r in inc if st.get(f"ext:{r}") is None)
    need_rob = sorted(r for r in inc if st.get(f"rob:{r}") is None)
    has_syn = bool(st.by_type("synthesis", active_only=True))
    considered = set(state.considered(st) or (inc if not has_syn else []))
    cited = {c for n in st.by_type("synthesis", active_only=True) for c in n["data"]["cites"]}
    if has_syn and not state.considered(st):
        considered = cited | {r for r in inc if st.get(f"ext:{r}")}
    new_for_syn = sorted(r for r in inc if r not in considered) if has_syn else []
    removed = sorted(c for c in cited if c not in inc)
    from . import engine
    p = engine.plan(ctx)
    work = [i for i in p["items"] if i["action"] not in ("kept", "render")]
    return {"need_extract": need_extract, "need_rob": need_rob, "new_for_synthesis": new_for_syn,
            "excluded_but_cited": removed, "has_synthesis": has_syn,
            "stale": {"n": len(work), "summary": p["summary"], "est_usd": p["cost"].get("total_usd"),
                      "kept": [i["node"] for i in p["items"] if i["action"] == "kept"], "lines": engine.describe(p)[:30]}}


def sync_dependents(ctx: Ctx) -> dict:
    """'Update now': everything out of date after a person's decisions, applied on the live store."""
    from . import engine
    pc = pending_changes(ctx)
    cs = engine.execute(ctx, {"id": "sync", "changes": []}, tag="sync", render=True)
    if not cs["changes"]:
        report.write_reports(ctx)
    ctx.save()
    summary = {**{k: v for k, v in pc.items() if k != "stale"}, "synthesis_changes": sorted({c["node"] for c in cs["changes"] if c["node"].startswith("syn:")}),
               "changes": sorted({c["node"] for c in cs["changes"]}), "kept": [k["node"] for k in cs["kept"]]}
    ctx.log(f"[sync] {summary}")
    return summary

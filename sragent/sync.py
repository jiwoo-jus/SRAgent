"""Bring the review up to date after human input (decisions, edits), dependency-aware. Files added to the
full-text folder are read and screened at Full-text screening (screening.retrieve_all); what follows from them is
out of date or missing in the later stages like any other change.

pending_changes(ctx)   what the update engine would do now (engine.plan; no model call), for Needs you
sync_dependents(ctx)   'Update now': the engine's plan applied on the live store (extract and assess newly included
                       studies, retire the outputs of excluded ones, bring the synthesis in line); the reports are
                       written again and a change summary goes to the run log.
"""
from __future__ import annotations

from .context import Ctx
from .stages import report


def pending_changes(ctx: Ctx) -> dict:
    """The update engine's plan, summarised: how many outputs it would bring up to date, by kind and action, its
    estimated cost, what it keeps (a person decided or edited it) and the plan in plain lines."""
    from . import engine
    p = engine.plan(ctx)
    work = [i for i in p["items"] if i["action"] not in ("kept", "render")]
    return {"n": len(work), "summary": p["summary"], "est_usd": p["cost"].get("total_usd"),
            "kept": [i["node"] for i in p["items"] if i["action"] == "kept"], "lines": engine.describe(p)[:30]}


def sync_dependents(ctx: Ctx) -> dict:
    """'Update now': everything out of date after a person's decisions, applied on the live store."""
    from . import engine
    cs = engine.execute(ctx, {"id": "sync", "changes": []}, tag="sync", render=True)
    if not cs["changes"]:
        report.write_reports(ctx)
    ctx.save()
    summary = {"synthesis_changes": sorted({c["node"] for c in cs["changes"] if c["node"].startswith("syn:")}),
               "changes": sorted({c["node"] for c in cs["changes"]}), "kept": [k["node"] for k in cs["kept"]]}
    ctx.log(f"[sync] {summary}")
    return summary

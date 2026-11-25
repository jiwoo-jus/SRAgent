"""What a change does, stage by stage, in words a reviewer reads (the preview dialog before an operation).

One row per stage the change reaches: where the stage stands now, what changes when the operation is applied, and
what then changes when the outputs are brought up to date (with its cost). Stages it does not reach are not listed.
"""
from __future__ import annotations

from .stagespec import STAGES

# node types that are not a stage's product but belong to one (the review's state, rule runs, requests)
_EXTRA = {"approval": "protocol", "strategy": "search", "rules_run": "screen", "pdf_request": "retrieve",
          "cohort": "eligibility", "synthesis_scope": "synthesis", "snowball": "snowball"}
STAGE_OF_TYPE = {t: s.key for s in STAGES for t in s.produces if not t.startswith("[")} | _EXTRA
STAGE_OF_TYPE["record"] = "search"

ACTION_WORDS = {"retire": "set aside", "reactivate": "brought back", "recompute": "redone by the model",
                "first": "done by the model for the first time (newly included)",
                "rederive": "redone by a fixed rule from what is stored (no model call)", "revise": "revised by the model",
                "current": "marked current (nothing to redo)", "kept": "kept unchanged (you decided or edited it)",
                "render": "rendered again", "take_in": "taken into the synthesis (the model revises the statements)"}


def now(st, key: str) -> str:
    """Where a stage stands, in one phrase."""
    from . import selection, state
    if key == "protocol":
        return f"{'approved' if state.approval(st) else 'not approved'}, {len(st.by_type('criterion'))} criteria"
    if key == "search":
        return f"{len(st.by_type('record'))} records"
    if key == "screen":
        return f"{len(selection.screened(st))} screened"
    if key == "retrieve":
        return f"{sum(1 for n in st.by_type('fulltext') if n['data'].get('kind') == 'fulltext')} full texts"
    if key == "eligibility":
        return f"{len(st.included_ids())} included"
    if key == "extract":
        return f"{len(st.by_type('extraction', active_only=True))} extracted"
    if key == "rob":
        return f"{len(st.by_type('rob', active_only=True))} assessed"
    if key == "synthesis":
        return f"{len(st.by_type('synthesis', active_only=True))} statements"
    return ""


def _short(nid: str) -> str:
    return nid.split(":", 1)[1] if ":" in nid else nid


def _changed(live, after, nid: str) -> str | None:
    """One changed node, in words; None for what the stage row says already (the included count)."""
    from .studies import diff_summary
    a, b = after.get(nid), live.get(nid)
    if a is None or a["type"] == "cohort":
        return None
    if b is None:
        return f"{_short(nid)}: new"
    if a["type"] in ("screen", "eligibility") and a["data"].get("decision") != b["data"].get("decision"):
        return f"{_short(nid)}: {b['data'].get('decision')} → {a['data'].get('decision')}"
    if a["status"] != b["status"]:
        return f"{_short(nid)}: {b['status']} → {a['status']}"
    if a["data"] == b["data"]:      # only marked current with the new protocol
        return None
    what = "; ".join(diff_summary(a["type"], b["data"], a["data"]))
    return f"{_short(nid)}: {what[:140]}" if what else None


def _grouped(items: list[dict]) -> list[str]:
    """Planned steps of one stage: '2 set aside (G01, G02)'."""
    by: dict[str, list[str]] = {}
    for i in items:
        action = "take_in" if i["node"].startswith("syn:+") else i["action"]
        if action == "recompute" and any(str(w).startswith("included, not") for w in i.get("why") or []):
            action = "first"          # an output that does not exist yet (engine.plan: "included, not extracted")
        by.setdefault(action, []).append(i["rid"] or _short(i["node"]))
    out = []
    for action, ids in by.items():
        ids = sorted(set(ids))
        out.append(f"{len(ids)} {ACTION_WORDS.get(action, action)}" + (f" ({', '.join(ids[:6])}{' …' if len(ids) > 6 else ''})" if ids else ""))
    return out


def table(ctx, live, after=None, changed: list[str] = (), items: list[dict] = (), apply_items: bool = False,
          apply_note: str = "") -> list[dict]:
    """The rows of the preview: {stage, label, now, apply: [..], update: [..], usd}. `after`: the review once the
    operation is applied (a sandbox copy), `changed`: the nodes it changes, `items`: what then becomes out of date
    (the update engine's plan); apply_items: the operation is the update itself, so its plan is what applying does.
    apply_note: what applying does to the changed nodes when it cannot be worked out here (a model's answer)."""
    from .engine import _cost
    rows = {s.key: {"stage": s.key, "label": s.label, "now": now(live, s.key), "apply": [], "update": [], "usd": 0.0}
            for s in STAGES}
    for nid in changed:
        n = (after or live).get(nid) or live.get(nid)
        key = STAGE_OF_TYPE.get(n["type"]) if n else None
        if not key:
            continue
        line = apply_note and f"{_short(nid)}: {apply_note}" or (after is not None and _changed(live, after, nid))
        if line:
            rows[key]["apply"].append(line)
    if after is not None and after.included_ids() != live.included_ids():
        rows["eligibility"]["apply"].insert(0, f"{len(live.included_ids())} → {len(after.included_ids())} included")
    by_stage: dict[str, list[dict]] = {}
    for i in items:
        if i["action"] not in ("render", "current"):   # nothing to redo: not worth a line
            by_stage.setdefault(STAGE_OF_TYPE.get(i["type"], ""), []).append(i)
    for key, its in by_stage.items():
        if key in rows:
            rows[key]["apply" if apply_items else "update"] += _grouped(its)
            rows[key]["usd"] = round(_cost(ctx, its).get("total_usd") or 0.0, 4)
    return [r for r in rows.values() if r["apply"] or r["update"]]


# ---------------------------------------------------------------- the plan in two sentences (the preview's narrator)
NOUNS = {"screen": "title/abstract decision", "eligibility": "full-text decision", "extraction": "extraction",
         "rob": "risk-of-bias assessment", "synthesis": "synthesis statement", "fulltext": "full text",
         "protocol": "protocol", "criterion": "criterion", "search": "search", "record": "record"}


def _counted(types: list[str]) -> str:
    """'2 extractions, 1 synthesis statement' (most first)."""
    from collections import Counter
    def noun(t, k):
        w = NOUNS.get(t, t.replace("_", " "))
        return w if k == 1 else (w[:-1] + "ies" if w.endswith("y") else w + "s")
    parts = [f"{k} {noun(t, k)}" for t, k in Counter(types).most_common()]
    return ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1] if parts else ""


def narrate(st, changed: list[str], items: list[dict], cost: dict, model_op: bool = False, update_all: bool = False) -> str:
    """The preview in two sentences, by rule from the engine's plan (no model call: it runs in the page's request, and
    its numbers are the plan's): what the operation changes and what then follows, with the model calls and their
    cost; then what it leaves as it is, and why (a person decided, confirmed or edited it; a policy or a changed
    pooling plan leaves it to a person)."""
    work = [i for i in items if i["action"] not in ("kept", "current", "render")]
    kept = [i for i in items if i["action"] == "kept"]
    calls = sum(r.get("calls", 0) for r in (cost or {}).get("rows") or [])
    usd = (cost or {}).get("total_usd") or 0.0
    money = f" ({calls} model call{'s' if calls != 1 else ''}, about ${usd:.2f})" if calls else " (no model calls)"
    take_in = sum(1 for i in work if i["node"].startswith("syn:+"))
    types = [i["type"] for i in work if not i["node"].startswith("syn:+") and i["action"] != "retire"]
    gone = [i["type"] for i in work if i["action"] == "retire"]
    follow = "; ".join(x for x in (
        _counted(types) and f"{_counted(types)} brought up to date",
        gone and f"{_counted(gone)} set aside",
        take_in and f"{take_in} new {'study' if take_in == 1 else 'studies'} taken into the synthesis") if x)
    if update_all:
        first = f"The update does this: {follow}{money}." if work else "There is nothing the update can do now."
    else:
        types_changed = [(st.get(n) or {}).get("type", n.split(":", 1)[0]) for n in changed]
        what = _counted([x for x in types_changed if x in NOUNS]) or "nothing a reader sees"   # not the review's own state
        first = (f"The model redoes {what}; its new answer is shown to you as a proposal to accept or reject"
                 if model_op else f"Applying this changes {what}")
        first += (f"; then what depends on it follows: {follow}{money}." if work
                  else f"; nothing else becomes out of date{'' if model_op else money}.")
    pinned = [i for i in kept if i.get("pinned")]
    others = [i for i in kept if not i.get("pinned")]
    if not kept:
        return first + " Nothing a person decided, confirmed or edited is changed."
    why = []
    if pinned:
        why.append(f"{_counted([i['type'] for i in pinned])} that a person decided, confirmed or edited "
                   f"({', '.join(sorted({_short(i['node']) for i in pinned})[:6])}) "
                   + ("is kept as it is" if len(pinned) == 1 else "are kept as they are"))
    if others:
        reasons = sorted({"the pooling plan changed (write the synthesis again)" if any("pooling plan changed" in str(w) for w in i["why"])
                          else f"the update policy says {i['policy']}" if i.get("policy") else "re-planning is a person's call"
                          for i in others})
        why.append(f"{_counted([i['type'] for i in others])} {'is' if len(others) == 1 else 'are'} left to you because "
                   + "; ".join(reasons))
    return first + " It leaves the rest: " + "; ".join(why) + "."

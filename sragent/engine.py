"""One update engine for everything downstream of a change.

Whatever changed (a person's decision, a corrected value, an edited protocol, an accepted settings change,
a new full text), the consequences are computed the same way:

  plan(ctx)      the stale nodes (graph.stale: a dependency moved on since the node was computed) and the
                 missing outputs (an included study without extraction, a study the synthesis never saw),
                 each with the action that brings it up to date and an estimated cost. No model call.
  execute(ctx)   runs the plan in dependency order, in rounds, until nothing is stale: screening is
                 re-assessed only on the criteria that changed; an output a person decided, confirmed or
                 edited is kept (and reported), never overwritten; the synthesis is revised statement by
                 statement; the report is rendered last.

The same function serves "Update now" and the next `sragent run` (on the live store: changes are applied)
and feedback or a manual edit (on a sandbox store: changes become a proposal). `execute` records every
change it makes in a change set so the caller can show, propose or log it.
"""
from __future__ import annotations

import copy
from collections import defaultdict

from . import graph, selection
from .context import Ctx
from .store import study_of

MAX_ROUNDS = 4


# ---------------------------------------------------------------- the plan

def _changed_criteria(st, node: dict, protocol: dict) -> list[str]:
    """Criteria added or changed since this screen node last saw the protocol (from the protocol's history), and
    those it was never assessed on."""
    from .stages.screening import NOT_ASSESSED
    rec = (node.get("dep_versions") or {}).get("protocol")
    p = st.get("protocol")
    if not p or rec is None or rec >= p["version"]:
        return []
    old = next((h["data"] for h in p["history"] if h["version"] == rec), None)
    if old is None:
        return [c["id"] for c in protocol.get("criteria", []) if c.get("type") != "practical"]
    before = {c["id"]: c for c in old.get("criteria", [])}
    assessed = {a.get("id") for a in node["data"].get("criteria", []) if a.get("assessment") != NOT_ASSESSED}
    out = []
    for c in protocol.get("criteria", []):
        if c.get("type") == "practical":
            continue
        b = before.get(c["id"])
        if b is None or c["id"] not in assessed or any(b.get(k) != c.get(k) for k in ("type", "text", "stage", "any_of")):
            out.append(c["id"])
    return out


def _reassess_excluded(ctx: Ctx) -> str:
    """The choice made with the last change of the criteria; without one, the run file's setting."""
    revisions = ctx.store.meta.get("protocol_revisions") or [{}]
    return revisions[-1].get("reassess_excluded") or ctx.cfg["pipeline"]["reassess_excluded"]


def plan(ctx: Ctx, roots: set[str] | None = None, reassess_excluded: str | None = None) -> dict:
    """What is out of date and what to do about it. `roots`: only consequences of these nodes (a feedback
    proposal must not pick up unrelated stale work). `reassess_excluded`: plan under this choice (a preview comparing both)."""
    from .stages.screening import could_lift_exclusion
    st = ctx.store
    reassess_excluded = reassess_excluded or _reassess_excluded(ctx)
    protocol = (st.get("protocol") or {}).get("data") or {}
    inc = set(st.included_ids())
    scope = None
    if roots:
        scope = set(roots)
        for r in roots:
            scope.update(st.descendants(r))
    items = []
    stale = graph.stale(st)
    for nid, reasons in stale.items():
        n = st.get(nid)
        if scope is not None and not ({r["dep"] for r in reasons} & scope) and nid not in scope:
            continue
        deps = {r["dep"] for r in reasons}
        k = len(items)
        why = [f"{r['dep']} {r['why']}" for r in reasons]
        pinned = graph.human_pinned(n)
        t = n["type"]
        rid = study_of(nid)
        if t in ("screen", "eligibility"):
            superseded = t == "screen" and (st.get(f"elig:{rid}") or {}).get("status") == "active"
            if n["data"].get("rule"):
                items.append(_item(nid, t, "rederive", why, False, rid))      # rule exclusions follow the rules step
            elif superseded or (t == "eligibility" and deps <= {f"screen:{rid}"}):
                # screened on its full text: the full-text node decides; a full-text node whose title/abstract
                # node moved (a restored rule exclusion, a revised forward) has nothing to redo
                items.append(_item(nid, t, "current", why, pinned, rid))
            elif t == "eligibility" and any(d.startswith("ft:") for d in deps) and not pinned:
                items.append(_item(nid, t, "recompute", why, False, rid, stage="full_text"))   # screened again on the new text
            else:
                crits = _changed_criteria(st, n, protocol) if ("protocol" in deps or any(d.startswith("crit:") for d in deps)) else []
                stage = "full_text" if t == "eligibility" else "title_abstract"
                crits = [c for c in crits if not (stage == "title_abstract" and _crit(protocol, c).get("stage") == "full_text")]
                if pinned:   # a person decided: the new criteria are assessed and shown beside the decision, which is kept
                    items.append(_item(nid, t, "recompute" if crits else "current", why, True, rid, criteria=crits, stage=stage))
                elif crits and n["data"]["decision"] == "exclude" and reassess_excluded == "needed" \
                        and not could_lift_exclusion(protocol, n["data"].get("criteria", []), stage, crits):
                    items.append(_item(nid, t, "rederive", why, False, rid, stage=stage, not_reassessed=crits))
                else:
                    items.append(_item(nid, t, "recompute" if crits else "rederive", why, False, rid, criteria=crits, stage=stage))
        elif t == "extraction":
            if rid not in inc:
                items.append(_item(nid, t, "retire", why, pinned, rid))
            elif deps <= {f"screen:{rid}", f"elig:{rid}"}:
                items.append(_item(nid, t, "current", why, pinned, rid))     # the decision is still include: nothing to redo
            else:
                items.append(_item(nid, t, "recompute", why, pinned, rid))   # a person's edited values are kept
        elif t == "rob":
            if rid not in inc:
                items.append(_item(nid, t, "retire", why, pinned, rid))
            elif deps <= {f"screen:{rid}", f"elig:{rid}"}:
                items.append(_item(nid, t, "current", why, pinned, rid))
            elif pinned:
                items.append(_item(nid, t, "kept", why, True, rid))          # confirmed by a person: noted, kept
            else:
                items.append(_item(nid, t, "recompute", why, False, rid))
        elif t == "synthesis":
            if "cfg:meta_analysis" in deps:
                # the pooling plan changed (groups, rows, columns): the statements are written again from the new
                # analysis (Synthesis: Write again), not revised one by one
                items.append(_item(nid, t, "kept", why + ["the pooling plan changed: write the synthesis again"], pinned, rid,
                                   manual=True))
            elif pinned:
                items.append(_item(nid, t, "kept", why, True, rid))
            elif n["data"].get("pooled"):
                # a statement of a pooled group: its numbers come from the analysis, so it is brought to the analysis
                # computed again (synthesis.refresh_pooled), not reworded by the model
                items.append(_item(nid, t, "rederive", why, False, rid, sources=sorted(deps)))
            else:
                items.append(_item(nid, t, "revise", why, False, rid, sources=sorted(deps)))
        elif t == "report":
            items.append(_item(nid, t, "render", why, False, None))
        elif t in ("protocol", "search", "criterion"):
            items.append(_item(nid, t, "kept", why, False, None, manual=True))   # re-planning is a person's call
        for it in items[k:]:
            it.setdefault("deps", sorted(deps))
    # extraction items or risk-of-bias domains added to the config after an output was made: the new setting node
    # is not among the output's dependencies yet, so it is not "stale", but the output is incomplete
    planned = {i["node"] for i in items}
    fdeps, ddeps = set(graph.field_deps(ctx.cfg)) - {"cfg:question"}, set(graph.domain_deps(ctx.cfg)) - {"cfg:rob_tool"}
    for t, want, action in (("extraction", fdeps, "recompute"), ("rob", ddeps, "recompute")):
        for n in st.by_type(t, active_only=True):
            rid = study_of(n["id"])
            new = sorted(want - set(n["depends_on"]))
            if not new or rid not in inc or n["id"] in planned or (scope is not None and not (set(new) & scope) and n["id"] not in scope):
                continue
            names = ", ".join(x.split(":", 1)[1] for x in new)
            pinned = graph.human_pinned(n)
            if t == "rob" and pinned:
                items.append(_item(n["id"], t, "kept", [f"new domain(s) {names}; confirmed by you, so kept"], True, rid, deps=new))
            else:
                items.append(_item(n["id"], t, action, [f"new item(s) {names}"], pinned, rid, deps=new))   # a person's edited values are kept
    # outputs that are missing (not stale: they do not exist yet)
    has_syn = bool(st.by_type("synthesis", active_only=True))
    from . import state
    considered = set(state.considered(st) or [])
    for rid in sorted(inc):
        if scope is not None and not ({f"screen:{rid}", f"elig:{rid}"} & scope):
            continue
        back = False
        dec = [selection.node_id(st, rid)]       # the decision that includes it
        if not st.get(f"ext:{rid}") and f"ext:{rid}" not in {i["node"] for i in items}:
            items.append(_item(f"ext:{rid}", "extraction", "recompute", ["included, not extracted"], False, rid, deps=dec))
        elif st.get(f"ext:{rid}") and st.get(f"ext:{rid}")["status"] != "active" and \
                f"ext:{rid}" not in {i["node"] for i in items}:
            items.append(_item(f"ext:{rid}", "extraction", "reactivate", ["included again"], False, rid, deps=dec))
            back = True   # a study included again: the statements that cited it must get it back (history)
        if st.get(f"ext:{rid}") and not st.get(f"rob:{rid}") and f"rob:{rid}" not in {i["node"] for i in items}:
            items.append(_item(f"rob:{rid}", "rob", "recompute", ["included, not assessed"], False, rid, deps=[f"ext:{rid}"]))
        if has_syn and (rid not in considered or back):
            items.append(_item(f"syn:+{rid}", "synthesis", "revise",
                               ["included again, dropped from the synthesis" if back else "included, not in the synthesis"], False, rid,
                               deps=dec + [f"ext:{rid}"]))
    # active outputs of studies that are no longer included
    for n in st.by_type("extraction", active_only=True) + st.by_type("rob", active_only=True):
        rid = study_of(n["id"])
        if rid not in inc and n["id"] not in {i["node"] for i in items} and (scope is None or {f"screen:{rid}", f"elig:{rid}"} & scope):
            items.append(_item(n["id"], n["type"], "retire", ["study no longer included"], graph.human_pinned(n), rid,
                               deps=[selection.node_id(st, rid)]))
    for n in st.by_type("synthesis", active_only=True):
        gone = [c for c in n["data"].get("cites", []) if c not in inc]
        if gone and n["id"] not in {i["node"] for i in items} and (scope is None or any({f"screen:{c}", f"elig:{c}"} & scope for c in gone)):
            pooled = n["data"].get("pooled") and not graph.human_pinned(n)
            items.append(_item(n["id"], "synthesis", "rederive" if pooled else "revise", [f"cites excluded {', '.join(gone)}"], graph.human_pinned(n),
                               None, sources=[selection.node_id(st, c) for c in gone], deps=[selection.node_id(st, c) for c in gone]))
    return {"items": items, "cost": _cost(ctx, items),
            "summary": _summary(items)}


def _crit(protocol: dict, cid: str) -> dict:
    return next((c for c in protocol.get("criteria", []) if c["id"] == cid), {})


# The engine's whole vocabulary: what it does to an out-of-date node ...
VERBS = ("rederive", "recompute", "revise", "retire", "reactivate", "render")
# ... and what it reports when there is nothing to do: kept (a person decided, confirmed or edited it, or re-planning
# is a person's call) and current (its inputs moved but nothing it rests on changed: marked current)
RESULTS = ("kept", "current")


def _item(node, ntype, action, why, pinned, rid, **extra) -> dict:
    """One planned step. `deps`: the inputs whose change made it necessary; the change it writes is recorded as
    caused by their last change (the study page follows a chain of changes back through them)."""
    assert action in VERBS + RESULTS, action
    return {"node": node, "type": ntype, "action": action, "why": why, "pinned": pinned, "rid": rid, **extra}


def _because(st, i: dict, local: bool = False):
    """The changes an item writes, recorded as caused by the last change of each input that made it out of date."""
    return st.because([st.last_change(d) for d in i.get("deps") or []], local=local)


def _each(ctx: Ctx, cs: dict, items: list[dict], fn, label: str) -> None:
    """One step for many studies, in parallel and saved as it goes (ctx.map): an update that stops keeps the studies
    it finished, and run again it continues with the rest (they are no longer out of date). fn(part, item) records
    its changes in `part`; they are added to the change set in the order of the plan."""
    st = ctx.store

    def one(i):
        part = {"changes": []}
        with _because(st, i, local=True):
            fn(part, i)
        return part["changes"]

    for changes in ctx.map(one, items, label=label):
        cs["changes"] += changes


def _summary(items: list[dict]) -> dict:
    c = defaultdict(int)
    for i in items:
        c[f"{i['type']}:{i['action']}"] += 1
    return dict(sorted(c.items()))


def _cost(ctx: Ctx, items: list[dict]) -> dict:
    """What the plan's model calls cost, with the second readings the run file asks for: the screening verifier
    (pipeline.verify_screening), the risk-of-bias verifier (verify_rob), a long paper's parts and their merge, and the
    eligibility re-check an extraction can raise."""
    import math
    from .estimate import CONFLICT_RATE, RECHECK_RATE, REPAIR_RATE, ROB_FLAG_RATE, estimate_stages
    p = ctx.cfg["pipeline"]
    calls = defaultdict(int)
    budget = int(p.get("context_chars", 60000))
    vs = p.get("verify_screening") or "off"
    for i in items:
        a, t = i["action"], i["type"]
        if a == "recompute" and t in ("screen", "eligibility"):
            full = i.get("stage") != "title_abstract"
            calls["screen_full_text" if full else "screen_title_abstract"] += 1
            if full and vs in ("full_text", "all"):
                calls["screen_verify"] += 1
            elif full and vs == "conflict":
                calls["screen_verify"] += CONFLICT_RATE
        elif a == "recompute" and t == "extraction":
            parts = max(1, -(-len(ctx.store.text_of(i["rid"])[0]) // budget)) if i.get("rid") else 1
            calls["extract"] += parts + (1 if parts > 1 else 0)                 # one call per part, plus the merge
            calls["eligibility_verify"] += RECHECK_RATE
            if i.get("rid") and not ctx.store.get(f"rob:{i['rid']}"):          # a new study: its risk of bias follows
                calls["rob"] += 1
                if (p.get("verify_rob") or "off") == "flagged":
                    calls["rob_verify"] += ROB_FLAG_RATE
        elif a == "recompute" and t == "rob":
            calls["rob"] += 1
            if (p.get("verify_rob") or "off") == "flagged":
                calls["rob_verify"] += ROB_FLAG_RATE
        elif a == "revise" and i["node"].startswith("syn:+"):
            calls["synthesis_integrate"] += 1                                   # the study taken into the synthesis
            calls["synthesis_verify"] += 1
        elif a == "revise":
            calls["feedback"] += 1
            calls["synthesis_verify"] += 1
        elif a == "rederive" and t == "synthesis":                              # by rule; its check is a call
            calls["synthesis_verify"] += 1
            if p.get("verify_synthesis", True) and p.get("repair_synthesis", True):   # an error found: one repair, one more check
                calls["synthesis_repair"] += REPAIR_RATE
                calls["synthesis_verify"] += REPAIR_RATE
    calls = {k: math.ceil(v) for k, v in calls.items()}
    try:
        from .estimate import sizes
        e = estimate_stages(calls, ctx.cfg, measured=sizes(ctx))
    except Exception:
        return {"total_usd": None, "rows": []}
    return {"total_usd": e["total_usd"], "range_usd": e["range_usd"], "rows": e["rows"]}


# ---------------------------------------------------------------- execution

def execute(ctx: Ctx, cs: dict | None = None, roots: set[str] | None = None, tag: str = "update",
            render: bool = True, max_rounds: int = MAX_ROUNDS, policy: bool = True) -> dict:
    """Run the plan until nothing in scope is stale. Every change goes into `cs["changes"]` (before/after)
    and `cs["kept"]` lists what a person pinned. On a sandbox store this is a proposal; on the live store
    it is applied, except what `update_policy` says to propose (done in a sandbox and saved as a proposal,
    `cs["proposed"]`) or to leave to a person (`manual`). policy=False: the caller is already in a sandbox."""
    from . import rules
    from .stages import report
    cs = cs if cs is not None else {"id": tag, "changes": []}
    cs.setdefault("changes", [])
    cs.setdefault("kept", [])
    cs.setdefault("rounds", [])
    st = ctx.store
    protocol = (st.get("protocol") or {}).get("data") or {}
    pol = dict(ctx.cfg.get("update_policy") or {}) if policy else {}
    deferred: dict[str, dict] = {}
    for rnd in range(max_rounds):
        p = plan(ctx, roots)
        for i in p["items"]:    # the policy: what a person wants to see first is not applied
            if i["action"] in RESULTS + ("render",):
                continue
            mode = pol.get("screen" if i["type"] == "eligibility" else i["type"], "auto")   # update_policy.screen: both stages
            if mode == "propose":
                deferred.setdefault(i["node"], i)
                i["action"] = "kept"; i["manual"] = False; i["policy"] = "propose"
            elif mode == "manual":
                i["action"] = "kept"; i["manual"] = True; i["policy"] = "manual"
        todo = [i for i in p["items"] if i["action"] not in ("kept", "render")]
        kept = [i for i in p["items"] if i["action"] == "kept"]
        cs["rounds"].append({"round": rnd, "summary": p["summary"], "est_usd": p["cost"].get("total_usd")})
        for k in kept:
            if k["node"] not in {x["node"] for x in cs["kept"]}:
                cs["kept"].append({"node": k["node"], "why": k["why"], "pinned": k["pinned"], "manual": k.get("manual", False)})
        if not todo:
            break
        # 1. the screening rules (a changed rule set, a disabled rule): deterministic, first
        if any(i["type"] in ("screen", "eligibility") for i in todo) and st.get("cfg:screening_rules"):
            rules.apply(ctx, protocol)
        # 2. screening: re-assess only the changed criteria; re-derive the rest (a person's decision stays)
        _each(ctx, cs, [x for x in todo if x["type"] in ("screen", "eligibility") and x["action"] != "current"],
              lambda part, i: _screen(ctx, part, i, protocol, tag), "Updating screening decisions")
        for i in [x for x in todo if x["action"] == "current"]:
            st.touch(i["node"], _live_deps(st, i["node"]))
        # 3. statuses follow the included set (free)
        _statuses(ctx, cs)
        # 4. extraction, then risk of bias, for the stale and the missing
        inc = set(st.included_ids())
        _each(ctx, cs, [x for x in todo if x["type"] == "extraction" and x["action"] in ("recompute", "reactivate") and x["rid"] in inc],
              lambda part, i: _extract(ctx, part, i), "Updating data extraction")
        _each(ctx, cs, [x for x in todo if x["type"] == "rob" and x["action"] == "recompute" and x["rid"] in inc and st.get(f"ext:{x['rid']}")],
              lambda part, i: _rob(ctx, part, i), "Updating risk of bias")
        # 5. the synthesis: revise the statements the changes reach, integrate new studies, check what changed
        _synthesis(ctx, cs, [x for x in todo if x["type"] == "synthesis"], tag)
    if deferred:
        cs["proposed"] = propose(ctx, sorted(deferred), tag)
    if render and st.get("protocol") and st.by_type("synthesis", active_only=True) and cs["changes"]:
        report.write_reports(ctx)
    return cs


def propose(ctx: Ctx, nodes: list[str], tag: str = "update") -> str | None:
    """Bring the given out-of-date nodes up to date in a sandbox and save the result as a proposal
    (a change set Needs you offers to accept or reject). Returns the change set id."""
    import dataclasses
    import time
    from . import feedback
    t0, usd0 = time.time(), ctx.hub.tracker.spent
    sb = dataclasses.replace(ctx, store=ctx.store.clone())
    cs = {"id": f"UP{int(t0 * 1000) % 10**9}", "kind": "update", "label": "Update of out-of-date outputs",
          "feedback": f"Bring {len(nodes)} out-of-date output(s) up to date: {', '.join(nodes[:8])}{' …' if len(nodes) > 8 else ''}",
          "target": nodes[0] if len(nodes) == 1 else None, "verdict": "update", "changes": [], "status": "proposed",
          "created": t0, "mode": {"verify": False, "propagate": True}, "policy": "propose"}
    execute(sb, cs, roots=None, tag=tag, render=False, policy=False)
    cs["changes"] = [c for c in cs["changes"] if c["node"] in set(nodes) or c["node"].startswith("syn:")] or cs["changes"]
    cs["explanation"] = f"{len(cs['changes'])} output(s) would change (update_policy: propose)."
    cs["cost_usd"] = round(ctx.hub.tracker.spent - usd0, 5)
    cs["seconds"] = round(time.time() - t0, 1)
    if not cs["changes"]:
        cs["status"] = "no_change"
        feedback._save_changeset(ctx, cs)
        return None
    feedback.sandbox_delta(ctx.store, sb.store, cs)
    feedback.record_bases(ctx.store, cs)
    feedback._save_changeset(ctx, cs)
    for n in nodes[:1]:
        if ctx.store.get(n):
            ctx.store.flag(n, f"{cs['label']} {cs['id']} pending review", actor="agent", source="update")
    return cs["id"]


def preview(ctx: Ctx, node_id: str) -> dict:
    """What a change to this node would reach, before it is made: the plan on a copy where the node has
    a new version. No model call; the cost is an estimate."""
    import dataclasses
    st = ctx.store
    asked = node_id
    if node_id.startswith(("screen:", "elig:")):   # a study's eligibility: the node that holds its decision
        node_id = selection.node_id(st, node_id.split(":", 1)[1])
    if not st.get(node_id):
        return {"node": asked, "items": [], "summary": {}, "cost": {"total_usd": 0}, "reach": {}, "lines": []}
    sb = dataclasses.replace(ctx, store=st.clone())
    sb.store.nodes[node_id]["version"] += 1
    p = plan(sb, roots={node_id})
    items = [i for i in p["items"] if i["node"] != node_id]
    by_type = defaultdict(list)
    for i in items:
        by_type[i["type"]].append(i["node"])
    return {"node": asked, "items": items, "summary": _summary(items), "cost": _cost(ctx, items),
            "reach": {t: sorted(v) for t, v in by_type.items()},
            "lines": describe({"items": items})[:20]}


def _record(cs: dict, node: str, before, after, action: str, role: str = "dependent", **extra) -> None:
    from .feedback import _changed
    if before is not None and after is not None and isinstance(before, dict) and isinstance(after, dict) and \
            not _changed(before, after, extra.get("ntype", "")) and extra.get("status_only") is None:
        return
    cs["changes"].append({"node": node, "role": role, "before": before, "after": after, "action": action,
                          **{k: v for k, v in extra.items() if k not in ("ntype", "status_only")}})


def _live_deps(st, node_id: str) -> list[str]:
    """A node's inputs without the criteria removed from the protocol (a retired input would keep it out of date for good)."""
    return [d for d in st.get(node_id)["depends_on"] if not (d.startswith("crit:") and (st.get(d) or {}).get("status") != "active")]


def _screen(ctx: Ctx, cs: dict, i: dict, protocol: dict, tag: str) -> None:
    from .stages import screening
    st = ctx.store
    n = st.get(i["node"])
    if not n:
        return
    before = copy.deepcopy(n["data"])
    rid = i["rid"]
    if n["data"].get("rule"):            # excluded by a screening rule: the rules step decided it; nothing to re-derive
        st.touch(i["node"], _live_deps(st, i["node"]))
        return
    if i["action"] == "recompute" and i.get("criteria"):    # only the criteria that changed
        screening.reassess(ctx, protocol, rid, i["criteria"], i["stage"], tag_suffix=f"_{tag}")
    elif i["action"] == "recompute":                          # the whole record again (a new full text)
        screening.review_one(ctx, protocol, rid)
    else:   # rederive from the stored assessments (a removed criterion, a changed policy); never includes without a full text
        d = dict(n["data"])
        if i.get("not_reassessed"):
            d["criteria"] = screening.mark_not_assessed(d.get("criteria", []), i["not_reassessed"])
        dec, because, stage, by_rule = screening.rederive(protocol, d, ctx.cfg["pipeline"].get("fulltext_unclear", "await"))
        if (dec, because, stage) != (d["decision"], d.get("because"), d["stage"]):
            d.update({"decision": dec, "because": because, "stage": stage})
            d.pop("unclear_by_rule", None)
            if by_rule:
                d["unclear_by_rule"] = by_rule
        st.write(n["id"], n["type"], d, depends_on=_live_deps(st, n["id"]), reason=f"{tag}: decision re-derived ({'; '.join(i['why'])[:160]})")
    after = st.get(i["node"])["data"]
    _record(cs, i["node"], before, after, i["action"], ntype=n["type"])


def _statuses(ctx: Ctx, cs: dict) -> None:
    st = ctx.store
    inc = set(st.included_ids())
    for n in st.by_type("extraction") + st.by_type("rob"):
        rid = study_of(n["id"])
        want = "active" if rid in inc else "excluded"
        if n["status"] in ("active", "excluded") and n["status"] != want:
            with st.because([st.last_change(selection.node_id(st, rid))]):   # caused by the decision it follows
                st.set_status(n["id"], want, reason="follows the eligibility decision")
            _record(cs, n["id"], {"status": "excluded" if want == "active" else "active"}, {"status": want},
                    "reactivate" if want == "active" else "retire", status_only=True)


def _extract(ctx: Ctx, cs: dict, i: dict) -> None:
    from .stages import extraction, fulltext
    st = ctx.store
    rid = i["rid"]
    if st.get(f"ft:{rid}") is None:
        fulltext.fetch_one(ctx, rid)
    old = st.get(f"ext:{rid}")
    before = copy.deepcopy(old["data"]) if old else None
    sc = selection.decision_node(st, rid)
    screen_before = copy.deepcopy(sc["data"]) if sc else None
    extraction.extract_one(ctx, rid)
    new = st.get(f"ext:{rid}")
    if new is not None:   # absent when the eligibility re-check after a first extraction set the study aside
        _record(cs, f"ext:{rid}", before, new["data"], i["action"], ntype="extraction")
    sc = selection.decision_node(st, rid)
    if screen_before and sc and screen_before.get("decision") != sc["data"].get("decision"):
        _record(cs, sc["id"], screen_before, copy.deepcopy(sc["data"]), "eligibility_review", ntype=sc["type"])


def _rob(ctx: Ctx, cs: dict, i: dict) -> None:
    from .stages import rob
    st = ctx.store
    rid = i["rid"]
    old = st.get(f"rob:{rid}")
    before = copy.deepcopy(old["data"]) if old else None
    rob.rob_one(ctx, rid)
    _record(cs, f"rob:{rid}", before, st.get(f"rob:{rid}")["data"], i["action"], ntype="rob")


def _synthesis(ctx: Ctx, cs: dict, items: list[dict], tag: str) -> None:
    from . import feedback
    from .stages import synthesis
    st = ctx.store
    if not st.by_type("synthesis", active_only=True):
        return
    inc = set(st.included_ids())
    touched = set()
    for i in [x for x in items if x["action"] == "revise" and not x["node"].startswith("syn:+")]:
        n = st.get(i["node"])
        if not n or n["status"] != "active":
            continue
        gone = [c for c in n["data"].get("cites", []) if c not in inc]
        if gone:   # a cited study left the review: deterministic first, then the wording
            for rid in gone:
                with st.because([st.last_change(selection.node_id(st, rid))]):   # caused by the decision that excluded it
                    r = feedback._revise_dependent(ctx, cs, i["node"], selection.node_id(st, rid), {"included": True, "study": rid},
                                                   {"included": False, "study": rid}, tp=tag)
                    n2 = st.get(i["node"])
                    if n2["status"] != "active":
                        break
                    if r is None and rid in n2["data"].get("cites", []):     # the model did not drop it: do it ourselves
                        d = dict(n2["data"])
                        d["cites"] = [c for c in d["cites"] if c != rid]
                        feedback.apply_revised(ctx, i["node"], d, reason=f"{tag}: {rid} is no longer included")
                        _record(cs, i["node"], n2["data"], st.get(i["node"])["data"], "revise", ntype="synthesis")
            touched.add(i["node"])
            continue
        # an upstream output of a cited study changed: one revision per statement, with the change that
        # matters most (an extracted value before a risk-of-bias rating); the others are current after it
        srcs = [st.get(x) for x in (i.get("sources") or []) if st.get(x) and st.get(x)["type"] in ("extraction", "rob")]
        srcs.sort(key=lambda x: x["type"] != "extraction")
        if srcs:
            src = srcs[0]
            rec = (n.get("dep_versions") or {}).get(src["id"])
            old = next((h["data"] for h in src["history"] if h["version"] == rec), None) if rec else None
            with _because(st, i):
                feedback._revise_dependent(ctx, cs, i["node"], src["id"], old or {}, src["data"], tp=tag)
                if st.get(i["node"])["status"] == "active":
                    st.touch(i["node"])
            touched.add(i["node"])
    for i in [x for x in items if x["action"] == "revise" and x["node"].startswith("syn:+")]:   # a study to take in
        rid = i["rid"]
        if rid in inc and st.get(f"ext:{rid}") and st.get(f"ext:{rid}")["status"] == "active":
            before = {n["id"] for n in st.by_type("synthesis", active_only=True)}
            with _because(st, i):
                feedback._include_study(ctx, cs, rid, tp=tag, integrate=True)
            touched |= {c["node"] for c in cs["changes"] if c["node"].startswith("syn:")} - before | \
                {n["id"] for n in st.by_type("synthesis", active_only=True)} - before
    # the statements of pooled groups: brought to the analysis as it is now (a changed value, a study in or out),
    # by rule; not those of a changed pooling plan (written again, a person's call)
    plan_changed = {nid for nid, rs in graph.stale(st).items() if any(r["dep"] == "cfg:meta_analysis" for r in rs)}
    refreshed = set()
    for c in synthesis.refresh_pooled(ctx, f"{tag}: the pooled result was computed again", skip=plan_changed):
        refreshed.add(c["node"])
        if c["how"] != "flagged":
            _record(cs, c["node"], c["before"], c["after"], "rederive", ntype="synthesis")
            touched.add(c["node"])
    for i in [x for x in items if x["action"] == "rederive"]:
        n = st.get(i["node"])
        if not n or n["status"] != "active":
            continue
        gone = [c for c in n["data"].get("cites", []) if c not in inc]
        if gone:      # its group is no longer pooled, so the refresh left it: the excluded studies are dropped
            d = {**n["data"], "cites": [c for c in n["data"]["cites"] if c not in inc]}
            with _because(st, i):
                st.write(i["node"], "synthesis", d, depends_on=synthesis.statement_deps(st, d["cites"]),
                         reason=f"{tag}: {', '.join(gone)} no longer included")
            _record(cs, i["node"], n["data"], st.get(i["node"])["data"], "rederive", ntype="synthesis")
        elif i["node"] not in refreshed:
            st.touch(i["node"])          # what it rests on moved, the pooled result did not: current
    from . import state
    state.set_considered(st, inc)
    if ctx.cfg["pipeline"].get("verify_synthesis", True):     # checked, and repaired where the check finds an error
        live = [s for s in sorted(touched) if st.get(s) and st.get(s)["status"] == "active"]
        before = {s: copy.deepcopy(st.get(s)["data"]) for s in live}
        for sid, how in synthesis.check(ctx, live)["repaired"].items():
            if how == "retired":
                _record(cs, sid, {"status": "active"}, {"status": synthesis.RETIRED}, "retire", status_only=True)
            else:
                _record(cs, sid, before[sid], st.get(sid)["data"], "repair", ntype="synthesis")
    # statements with no citation left after all that: retired (recorded)
    for n in st.by_type("synthesis", active_only=True):
        if n["data"].get("cites") == [] and any(h["data"].get("cites") for h in n["history"]):
            st.set_status(n["id"], synthesis.RETIRED, reason="no included study supports it any more")
            _record(cs, n["id"], {"status": "active"}, {"status": synthesis.RETIRED}, "retire", status_only=True)


def describe(p: dict) -> list[str]:
    """Plain lines for Needs you and the log."""
    lines = []
    for i in p["items"]:
        if i["action"] == "kept":
            lines.append(f"{i['node']}: kept ({'decided or edited by you' if i['pinned'] else 'needs a person'}): {'; '.join(i['why'])[:120]}")
        elif i["action"] == "recompute" and i.get("criteria"):
            lines.append(f"{i['node']}: re-assess criteria {', '.join(i['criteria'])}")
        else:
            lines.append(f"{i['node']}: {i['action']} ({'; '.join(i['why'])[:120]})")
    return lines

"""Stage 4: data extraction with supporting passages + term normalisation.

Every field = {"value", "evidence": sentence ids, "spans"/"quote": the located sentences,
"check": location status, "terms": DB validation (if any)}.
A value with no sentence behind it is flagged for the reviewer; a number not found as written and a term a vocabulary
does not list are markers beside the value.
"""
from __future__ import annotations

import json
import re

from .. import prompts, rows, schemas, terms
from ..context import Ctx
from ..evidence import attach, chunks, cites_of, data_chars, packed, segment


def fields_text(fields: list[dict]) -> str:
    return "\n".join(rows.prompt_text(f) if rows.is_rows(f) else
                     f"- {f['name']}{' [' + f['kind'] + ']' if f.get('kind') in ('drug', 'disease') else ''}: {f['description']}"
                     for f in fields)


def validate_field_terms(value: str, kind: str, entities: list[str] | None = None,
                         known: list[str] | None = None) -> list[dict]:
    cands = [e for e in (entities or []) if isinstance(e, str) and e.strip()]
    if not cands:
        cands = terms.candidate_terms(value, kind, known or [])
    out = []
    for t in list(dict.fromkeys(cands))[:4]:
        v = terms.validate(t, kind)
        if v["status"] != "skipped":
            out.append({k: v[k] for k in ("term", "status", "preferred", "ids")})
    return out


def known_terms(ctx: Ctx) -> list[str]:
    p = (ctx.store.get("protocol") or {}).get("data", {})
    out = []
    for kc in p.get("key_concepts", []):
        out.append(kc["term"])
        out += (kc.get("validation") or {}).get("synonyms", []) or []
    return out


def postprocess(ctx: Ctx, rid: str, fields_out: dict, text: str, src_node: str) -> tuple[dict, list]:
    spec = {f["name"]: f for f in ctx.topic["extraction_fields"]}
    evidence = []
    clean = {}
    for name, f in spec.items():
        if rows.is_rows(f):
            clean[name], ev = _postprocess_rows(f, fields_out.get(name), text, src_node)
            evidence += ev
            continue
        raw = fields_out.get(name) or {"value": "NR"}
        if not isinstance(raw, dict):
            raw = {"value": str(raw)}
        ents = raw.get("entities") if isinstance(raw.get("entities"), list) else None
        item = {"value": str(raw.get("value", "NR"))}
        if isinstance(raw.get("note"), str) and raw["note"].strip():
            item["note"] = raw["note"].strip()[:300]
        if item["value"].strip().upper() != "NR":
            cites = cover_numbers(item, cites_of(raw), text)
            evidence.append(attach(item, cites, text, f"{name}={item['value'][:80]}", src_node))
            if f.get("kind") in ("drug", "disease") and ctx.cfg["pipeline"].get("validate_terms", True):
                item["terms"] = validate_field_terms(item["value"], f["kind"], ents, known_terms(ctx))
                if ents:
                    item["entities"] = ents
        clean[name] = item
    return clean, evidence


def _best_sentences(nums: list[str], text: str, most: int = 2) -> list[str]:
    """Where a row's numbers are in the source, when the model cited nothing: the sentence (or table row) holding the
    most of them, then the one holding the most of the rest (n is often in Methods, the value in Results). At most
    `most` sentences; a tie goes to the first."""
    left = [re.compile(r"(?<![\w.])" + re.escape(n) + r"(?![\w.])")
            for n in dict.fromkeys(nums) if not (n.isdigit() and int(n) < 10)]
    segs = [(s["sid"], _norm_numbers(s["text"])) for s in segment(text)]
    out = []
    while left and len(out) < most:
        sid, hit = max(((sid, [r for r in left if r.search(t)]) for sid, t in segs), key=lambda x: len(x[1]), default=(None, []))
        if not hit:
            break
        out.append(sid)
        left = [r for r in left if r not in hit]
    return out


def _postprocess_rows(f: dict, raw, text: str, src_node: str) -> tuple[dict, list]:
    """A rows item: each row's numbers checked against its cited sentences (a number found in exactly one other
    sentence gets it cited; one found nowhere is listed in row["uncovered"]), its sentences located."""
    raw = raw if isinstance(raw, dict) else {}
    got = rows.clean(f, raw.get("rows"))
    cols = rows.columns_of(f)
    evidence = []
    for i, r in enumerate(got, 1):
        probe = {"value": rows.numbers_of(r, cols)}
        cites = cover_numbers(probe, r.pop("evidence", []), text) if probe["value"] else r.pop("evidence", [])
        if not cites and probe["value"]:      # the model cited nothing (evidence is optional for rows): the best sentence
            cites = _best_sentences(probe["value"].split(), text)
            if cites:
                probe["auto_evidence"] = cites
        for k in ("uncovered", "auto_evidence"):
            if probe.get(k):
                r[k] = probe[k]
        evidence.append(attach(r, cites, text, f"{f['name']}[{i}] {rows.row_text(r, cols)[:80]}", src_node))
    item = {"value": rows.summary(f, got), "rows": got}
    if isinstance(raw.get("note"), str) and raw["note"].strip():
        item["note"] = raw["note"].strip()[:300]
    return item, evidence


_NUM = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w.])")


MAX_COVER = 8   # citations a value may end up with after coverage (the extractor is asked for up to MAX_IDS)
_STOP = set("""the and for with from that this were was are not but than then into over under per each both all any
some most more less also only after before during between within without study studies patients patient subjects
subject data analysis analyses results result values value mean median range years year weeks week days day dose doses
group groups cohort cohorts phase trial trials reported report using used based total number level levels
""".split())


_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                      "fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_NUMWORD = re.compile(r"\b(" + "|".join(_TENS) + r")(?:[- ](" + "|".join(w for w in _UNITS if w != "zero") + r"))?\b|\b("
                      + "|".join(_UNITS) + r")\b", re.I)


def _words_to_digits(m: re.Match) -> str:
    tens, unit, single = m.group(1), m.group(2), m.group(3)
    if single:
        return str(_UNITS[single.lower()])
    return str(_TENS[tens.lower()] + (_UNITS[unit.lower()] if unit else 0))


def _norm_numbers(text: str) -> str:
    """Forms seen in papers made comparable to the value's digits: 31·8 and 31,8 become 31.8; .222 becomes 0.222;
    "twenty-four" becomes 24."""
    t = re.sub(r"(?<=\d)[·,](?=\d)", ".", text)
    t = re.sub(r"(?<![\w.])\.(?=\d)", "0.", t)
    return _NUMWORD.sub(_words_to_digits, t)


def _terms(value: str) -> list[str]:
    """Distinctive words of a value that a cited sentence should carry: capitalised names, acronyms, hyphenated or
    long technical words. Common words and anything with digits (numbers are covered separately) are skipped."""
    out = []
    for w in re.findall(r"[A-Za-z][A-Za-z\-/]{3,}", value):
        lw = w.lower().strip("-/")
        if lw in _STOP or len(lw) < 4:
            continue
        if w[0].isupper() or w.isupper() or "-" in w or len(lw) >= 9:
            out.append(w)
    return list(dict.fromkeys(out))


def cover_numbers(item: dict, cites: list, text: str) -> list:
    """Every number and every distinctive term in a value should be in a cited sentence. One that is not, but occurs
    in exactly one sentence of the source, gets that sentence cited (recorded in item["auto_evidence"], up to
    MAX_COVER citations); one that occurs in several sentences is left as it is (it is in the paper; which sentence
    is not guessed). A number found nowhere in the source, in any decimal form (31·8, 31,8, .222), is listed in
    item["uncovered"] for the reviewer: it may be a sum or a rounding the model made."""
    # single-digit integers (phase 1, 3 cohorts, week 5) carry little and match everywhere: not checked
    nums = [n for n in _NUM.findall(item["value"]) if len(n) <= 12 and not (n.isdigit() and int(n) < 10)]
    terms = _terms(item["value"])
    if not nums and not terms:
        return cites
    segs = segment(text)
    by_id = {s["sid"]: s for s in segs}
    norm = {s["sid"]: _norm_numbers(s["text"]) for s in segs}
    ids = [c for c in cites if isinstance(c, str) and c in by_id]
    cited_text = " ".join(norm[i] for i in ids)
    added, uncovered = [], []

    def place(rx, texts):
        nonlocal cited_text
        if rx.search(cited_text):
            return True
        where = [s for s in segs if rx.search(texts[s["sid"]])]
        if len(where) == 1 and where[0]["sid"] not in ids and len(ids) + len(added) < MAX_COVER:
            added.append(where[0]["sid"])
            cited_text += " " + norm[where[0]["sid"]]
            return True
        return bool(where)

    for n in dict.fromkeys(nums):
        if not place(re.compile(r"(?<![\w.])" + re.escape(n) + r"(?![\w.])"), norm):
            uncovered.append(n)
    for t in terms:   # terms are never flagged: wording may differ; only a missing citation is repaired
        place(re.compile(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", re.I), {s["sid"]: s["text"] for s in segs})
    if added:
        item["auto_evidence"] = added
    if uncovered:
        item["uncovered"] = uncovered
    return list(cites) + added


def context_budget(ctx: Ctx) -> int:
    return int(ctx.cfg["pipeline"]["context_chars"])


def _merge(ctx: Ctx, rid: str, outs: list[dict], text: str) -> tuple[dict, list]:
    """Per field: one candidate -> keep; several different candidates -> one merge call."""
    spec = {f["name"]: f for f in ctx.topic["extraction_fields"]}
    by_id = {s["sid"]: s for s in segment(text)}
    final, need = {}, {}
    for name in spec:
        if rows.is_rows(spec[name]):    # rows from every part, each once; no merge call
            seen, got = set(), []
            for o in outs:
                v = (o.get("fields") or {}).get(name)
                for r in (v.get("rows") if isinstance(v, dict) else None) or []:
                    k = json.dumps({a: b for a, b in r.items() if a != "evidence"} if isinstance(r, dict) else r, sort_keys=True, default=str)
                    if k not in seen:
                        seen.add(k)
                        got.append(r)
            final[name] = {"rows": got}
            continue
        cands = []
        for o in outs:
            v = (o.get("fields") or {}).get(name)
            if isinstance(v, dict) and str(v.get("value", "NR")).strip().upper() != "NR":
                if all(str(v.get("value")).strip() != str(c.get("value")).strip() for c in cands):
                    cands.append(v)
        if not cands:
            final[name] = {"value": "NR", "evidence": []}
        elif len(cands) == 1:
            final[name] = cands[0]
        else:
            need[name] = cands
    merge_info = []
    if need:
        lines = []
        for name, cands in need.items():
            f = spec[name]
            lines.append(f"- {name}{' [' + f['kind'] + ']' if f.get('kind') in ('drug', 'disease') else ''}: {f['description']}")
            for i, c in enumerate(cands, 1):
                ev = " ".join(f"[{x}] {by_id[x]['text'][:240]}" for x in cites_of(c) if x in by_id)
                lines.append(f"    candidate {i}: {c.get('value')}\n      evidence: {ev or '(none)'}")
        out = ctx.writer.chat(ctx.msgs(prompts.EXTRACT_MERGE.format(rid=rid, candidates="\n".join(lines))), tag="extract_merge")
        for name in need:
            v = (out.get("fields") or {}).get(name)
            final[name] = v if isinstance(v, dict) else need[name][0]
        merge_info = sorted(need)
    return final, merge_info


def _protocol(st) -> dict:
    return (st.get("protocol") or {}).get("data") or {}


def _doubt(st, raw) -> dict | None:
    """A valid eligibility doubt from the extraction reply: a known, non-practical criterion id and a reason."""
    crits = {c["id"]: c for c in _protocol(st).get("criteria", [])}
    if not isinstance(raw, dict) or not raw.get("why"):
        return None
    c = crits.get(str(raw.get("criterion", "")).strip())
    if not c or c.get("type") == "practical":
        return None
    return {"criterion": c["id"], "text": c["text"], "why": str(raw["why"])[:400]}


DOUBT_SOURCE = "eligibility_doubt"


def recheck_eligibility(ctx: Ctx, rid: str, doubt: dict) -> str:
    """Extraction read the whole paper and claims the study is not eligible (the upward check). A second agent, the
    eligibility stage's verifier, reads the paper with that claim and the screening's assessment,
    and settles it:

      the verifier says include                  the study stays included (two readings against one); recorded, no question
      the verifier says exclude, the agent decided   excluded by "extraction + verifier"; its outputs are set aside
      the verifier says exclude, a person decided    both agents disagree with a person: the decision stands until the
                                                      person answers the question (keep, exclude, or screen again)

    Both claims, the verdict, its evidence and the outcome are recorded on the decision node (`eligibility_review`) and
    shown on the study page. Returns 'exclude' or 'kept'."""
    import time
    from ..evidence import joined, packed, resolve
    from ..selection import decision_node
    from .screening import SCREEN_FLAG_SOURCES, human_decided
    st = ctx.store
    sc = decision_node(st, rid)          # the full-text decision that included the study
    if not sc:
        return "kept"
    cid, why = doubt["criterion"], doubt["why"]
    crit = next((c for c in _protocol(st).get("criteria", []) if c["id"] == cid), {"id": cid, "type": "inclusion", "text": doubt.get("text", "")})
    first = next((a for a in sc["data"].get("criteria", []) if a.get("id") == cid), {})
    text, kind = st.text_of(rid)
    # the verifier reads what the extraction read when it raised the doubt: the paper within the extraction's budget,
    # or, for a paper read in parts, that part
    budget = context_budget(ctx)
    if doubt.get("part") and data_chars(text) > budget:
        src, kind = chunks(text, budget)[doubt["part"] - 1], f"{kind}, part {doubt['part']} of {doubt['parts']}"
    else:
        src = packed(text, budget)
    checker = ctx.hub.model("eligibility", "verifier")
    out = checker.chat(ctx.msgs(prompts.ELIGIBILITY_VERIFY.format(
        cid=cid, ctype=crit.get("type", "inclusion"), ctext=crit.get("text", ""),
        screen_assessment=first.get("assessment", "not assessed"),
        screen_reason=f" ({first['reason']})" if first.get("reason") else "",
        why=why, kind=kind, text=src)), tag="eligibility_verify", schema=schemas.ELIGIBILITY_VERIFY)
    verdict = "exclude" if str(out.get("verdict", "")).lower().startswith("exclude") else "include"
    spans = resolve(out.get("evidence") or [], text).get("spans", [])
    review = {"claim": {"by": "extraction", "criterion": cid, "why": why, "ts": time.strftime("%Y-%m-%d %H:%M")},
              "verifier": {"by": checker.name, "verdict": verdict, "explanation": str(out.get("explanation") or ""),
                           "evidence": [sp.get("sid") for sp in spans if sp.get("sid")], "quote": joined(spans)}}
    d = dict(sc["data"])
    person = human_decided(d)
    if verdict == "include":
        review["outcome"] = "stays_included"
        d["eligibility_review"] = review
        reason = f"eligibility reviewed after extraction ({cid}): the verifier finds it eligible, so it stays included"
        outcome = "kept"
    elif person:
        review["outcome"] = "asks_you"
        d["eligibility_review"] = review
        reason = f"eligibility reviewed after extraction ({cid}): both agents say exclude; your inclusion stands until you answer"
        outcome = "kept"
    else:
        review["outcome"] = "excluded"
        crits = [dict(a, **({"assessment": "met" if crit.get("type") == "exclusion" else "not_met", "reported": True,
                             "reason": f"after extraction, confirmed by the verifier: {review['verifier']['explanation'][:200]}",
                             "evidence": review["verifier"]["evidence"], "reviewed_after_extraction": True}
                            if a.get("id") == cid else {})) for a in d.get("criteria", [])]
        d.update({"criteria": crits, "decision": "exclude", "because": [cid], "decided_by": "extraction+verifier",
                  "eligibility_review": review})
        d.pop("unclear_by_rule", None)
        reason = f"excluded after extraction: the verifier agreed with the extraction's doubt on {cid}"
        outcome = "exclude"
    with st.because([st.last_change(f"ext:{rid}")]):   # the extraction's doubt set off this review
        st.annotate(sc["id"], d, reason=reason)
    for f in st.get(sc["id"])["flags"]:   # earlier screening notices and doubts: settled by this review
        if f["status"] == "open" and f.get("source") in SCREEN_FLAG_SOURCES + (DOUBT_SOURCE,):
            st.resolve_flag(sc["id"], f["id"], f"eligibility reviewed after extraction: {review['outcome']}", actor="agent")
    if outcome == "exclude":
        for kind_ in ("ext", "rob"):
            nid = f"{kind_}:{rid}"
            if st.get(nid) and st.get(nid)["status"] == "active":
                with st.because([st.last_change(sc["id"])]):   # set aside by the decision just made
                    st.set_status(nid, "excluded", reason="study excluded after the eligibility review")
    if review["outcome"] == "asks_you":
        st.flag(sc["id"], f"After extraction, two agents say this study fails {cid}; you included it.", actor="agent", source=DOUBT_SOURCE)
    ctx.log(f"[extract] {rid}: eligibility doubt on {cid}; verifier says {verdict}; outcome {review['outcome']}")
    return outcome


def extract_one(ctx: Ctx, rid: str) -> dict:
    st = ctx.store
    text, kind = st.text_of(rid)
    src_node = f"ft:{rid}" if st.get(f"ft:{rid}") else f"rec:{rid}"
    budget = context_budget(ctx)
    fields_spec = fields_text(ctx.topic["extraction_fields"])
    schema = schemas.extract(ctx.topic["extraction_fields"])
    from .planning import criteria_text
    crit_spec = criteria_text(_protocol(st), "full_text") or "(none recorded)"
    mode, merged, lookups = "single", [], []

    def ask(msgs):     # pipeline.evidence_locator: the extractor may look up sentences anywhere in the paper
        if not ctx.cfg["pipeline"].get("evidence_locator"):
            return ctx.writer.chat(msgs, tag="extract", schema=schema)
        from .. import tools
        out, trace = ctx.writer.chat_tools(msgs, tools.locator(st, rid), tag="extract")
        lookups.extend({"tool": x["tool"], "input": x["input"]} for x in trace)
        return out
    if data_chars(text) <= budget:
        out = ask(ctx.msgs(prompts.EXTRACT.format(question=ctx.topic["question"], fields=fields_spec, criteria=crit_spec,
                                                  kind=kind, rid=rid, text=packed(text, budget))))
        raw_fields = out.get("fields", {})
        doubt = _doubt(st, out.get("eligibility_doubt"))
    else:   # long paper: read it in consecutive parts (same sentence ids), then merge differing values
        parts = chunks(text, budget)
        outs = [ask(ctx.msgs(prompts.EXTRACT.format(
            question=ctx.topic["question"], fields=fields_spec, criteria=crit_spec, kind=f"{kind}, part {i} of {len(parts)}",
            rid=rid, text=part))) for i, part in enumerate(parts, 1)]
        raw_fields, merged = _merge(ctx, rid, outs, text)
        mode = f"{len(parts)} parts"
        doubt = next(({**d, "part": i, "parts": len(parts)} for i, d in
                      ((i, _doubt(st, o.get("eligibility_doubt"))) for i, o in enumerate(outs, 1)) if d), None)
    if doubt:
        if recheck_eligibility(ctx, rid, doubt) == "exclude":   # not included any more: no active extraction is stored
            return {}
    fields, evidence = postprocess(ctx, rid, raw_fields, text, src_node)
    old = st.get(f"ext:{rid}")
    kept = keep_human_edits(old, fields)
    # values read from a figure belong to the old rows; a fresh extraction words its rows anew, so they cannot be
    # matched safely and are dropped: say how many, so the figures are read again rather than lost unnoticed
    from ..figures import readings
    was = (old or {}).get("data") or {}
    dropped = max(0, readings(was.get("fields") or {}) - readings(fields)) or int(was.get("figure_readings_dropped") or 0)
    ftn = st.get(f"ft:{rid}")
    data = {"rid": rid, "source_kind": kind, "fields": fields, "read_mode": mode, "merged_fields": merged,
            "source_version": ftn["version"] if ftn else None}
    if doubt:
        data["eligibility_doubt"] = doubt
    if lookups:
        data["evidence_lookups"] = lookups[:40]      # what the extractor looked up in the paper (evidence locator)
    if kept:
        data["kept_human_edits"] = kept
    if dropped:
        data["figure_readings_dropped"] = dropped
    from ..graph import field_deps
    from ..selection import node_id
    st.write(f"ext:{rid}", "extraction", data, depends_on=[node_id(st, rid), src_node] + field_deps(ctx.cfg), evidence=evidence,
             reason="extracted" + (f"; {dropped} row(s) read from figures before were replaced: read the figures again" if dropped else ""))
    # a value with no sentence behind it (check "none"), a number not found as written (item["uncovered"]) and a term
    # not found in RxNorm/PubChem/ChEMBL/MONDO (item["terms"]) are markers shown beside the value, not flags: a reader
    # checks them when it matters
    return data


def keep_human_edits(old: dict | None, fields: dict) -> list[str]:
    """A value a person edited survives a re-extraction: the person's value, note and evidence are kept
    and the fresh one is stored beside it as `agent_value`. Returns the field names kept."""
    kept = []
    for name, item in ((old or {}).get("data", {}).get("fields") or {}).items():
        if isinstance(item, dict) and item.get("edited") and name in fields:
            fresh = fields[name]
            fields[name] = {**item, "agent_value": fresh.get("value"), "agent_evidence": fresh.get("evidence", [])}
            if "rows" in fresh:
                fields[name]["agent_rows"] = fresh["rows"]
            kept.append(name)
    return kept


def source_changed(st, node_id: str) -> bool:
    """The full text was retrieved again (e.g. without truncation) after this output was made."""
    n, rid = st.get(node_id), node_id.split(":", 1)[1]
    ft = st.get(f"ft:{rid}")
    return bool(n and ft and n["data"].get("source_version") != ft["version"])


def extract_all(ctx: Ctx, only: list[str] | None = None) -> int:
    st = ctx.store
    rids = only or [rid for rid in st.included_ids() if (st.get(f"ext:{rid}") or {}).get("status") != "active"
                    or source_changed(st, f"ext:{rid}")]                 # not extracted, cleared, or the text changed
    ctx.log(f"[extract] extracting {len(rids)} studies")
    ctx.map(lambda r: extract_one(ctx, r), rids)
    ctx.save()
    return len(rids)


def table_text(ctx: Ctx, rids: list[str] | None = None, with_quotes: bool = False) -> str:
    st = ctx.store
    rids = rids if rids is not None else st.included_ids()
    spec = {f["name"]: f for f in ctx.topic.get("extraction_fields") or []}
    out = []
    for rid in rids:
        n = st.get(f"ext:{rid}")
        if not n or n["status"] != "active":
            continue
        f = n["data"]["fields"]
        if with_quotes:
            d = {k: {"value": _value_text(spec.get(k), v), "evidence": v.get("quote", "")} for k, v in f.items()}
        else:
            d = {k: _value_text(spec.get(k), v) for k, v in f.items()}
        out.append(f"[{rid}]{abstract_mark(n)} " + json.dumps(d, ensure_ascii=False))
    return "\n".join(out)


ABSTRACT_ONLY = " (abstract only)"


def abstract_mark(ext: dict | None) -> str:
    """What the synthesis writer and its check are told about a study read without its full text."""
    return ABSTRACT_ONLY if ext and ext["data"].get("source_kind") == "abstract" else ""


def _value_text(f: dict | None, item: dict) -> str:
    """An item's value as the synthesis reads it: a rows item with its rows."""
    return rows.as_text(f, item) if f and rows.is_rows(f) and item.get("rows") else item["value"]


def revalidate_terms(ctx: Ctx) -> dict:
    """Re-run term validation on stored extractions (no LLM calls); the results are markers beside the values."""
    from collections import Counter
    c = Counter()
    kinds = {f["name"]: f.get("kind") for f in ctx.topic["extraction_fields"]}
    for n in ctx.store.by_type("extraction"):
        for name, item in n["data"]["fields"].items():
            if kinds.get(name) in ("drug", "disease") and not item["value"].upper().startswith("NR"):
                item["terms"] = validate_field_terms(item["value"], kinds[name], item.get("entities"), known_terms(ctx))
                c.update(t["status"] for t in item["terms"])
    ctx.save()
    return dict(c)

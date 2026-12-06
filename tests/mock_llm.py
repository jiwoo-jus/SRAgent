"""Deterministic mock LLM: returns schema-valid JSON for every prompt in sragent.prompts, chosen by the template's
name (prompts.Prompt): the rendered prompt carries it, and a prompt passed as plain text is matched to the template
whose opening it starts with.

Used to test all code paths offline (no API cost). Not a model of quality.
"""
from __future__ import annotations

import json
import re

from sragent import prompts


def _json_after(text: str, marker: str):
    i = text.find(marker)
    if i < 0:
        return None
    j = text.find("{", i)
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[j:])
        return obj
    except ValueError:
        return None


def _ids(text: str):
    return list(dict.fromkeys(re.findall(r"^\[([\w]+)\]", text, flags=re.M)))


def template_of(messages) -> str:
    """The name of the template the last message was rendered from."""
    pid = prompts.prompt_of(messages)
    if pid:
        return pid.split("@")[0]
    u = str(messages[-1]["content"])
    heads = sorted(((str.__str__(p).split("{", 1)[0], n) for n, p in prompts.registry().items()), key=lambda x: -len(x[0]))
    return next((n for h, n in heads if h.strip() and u.startswith(h)), "")


def mock_fn(messages, mode):
    u = messages[-1]["content"]
    name = template_of(messages)
    if name == "REVIEWER_TASK":
        ids = re.findall(r"\[ext:(\w+)\]", u)[:2] or ["x"]
        return json.dumps({"errors": [{"location": f"ext:{i} sample_size", "error_type": "extraction", "description": "mismatch",
                                       "proposed_correction": "fix"} for i in ids] +
                                     [{"location": "S2", "error_type": "synthesis", "description": "overgeneralised", "proposed_correction": "restore"}]})
    if name == "PLAN":
        return json.dumps({"title": "T", "question": "Q", "pico": {"population": "humans", "intervention_or_exposure": "emicizumab",
                           "comparator": "NR", "outcomes": ["PK"], "study_designs": ["any"]},
                           "criteria": [{"id": "I1", "type": "inclusion", "text": "about emicizumab", "stage": "title_abstract"},
                                        {"id": "I2", "type": "inclusion", "text": "human data", "stage": "title_abstract"},
                                        {"id": "I3", "type": "inclusion", "text": "PK data", "stage": "title_abstract"},
                                        {"id": "P1", "type": "practical", "text": "full text in English", "stage": "full_text"}],
                           "key_concepts": [{"term": "emicizumab", "kind": "drug"}],
                           **({"risk_of_bias": {"tool": "RoB 2" if "chose the tool: RoB 2" in u else "Custom: PK studies",
                                                "domains": [{"name": "Selection of Participants", "description": "Were participants selected without bias?"},
                                                            {"name": "missing_outcome_data", "description": "Were PK outcomes available for nearly all participants?"},
                                                            {"name": "bad", "description": ""}]}}
                              if '"risk_of_bias"' in u else {})})
    if name == "SEARCH_QUERY":
        return json.dumps({"concept_blocks": [], "query": "emicizumab[tiab]", "rationale": "mock"})
    if name == "SCREEN":
        rec = u.split("RECORD", 1)[1].split("For each criterion return", 1)[0]   # the record only, not the stage rule after it
        ok = "emicizumab" in rec.lower() or "ace910" in rec.lower()
        q = rec.split("Title:", 1)[-1][:40].strip()
        return json.dumps({"criteria": [{"id": i, "assessment": "met" if ok else "not_met", "evidence": ["s1"]} for i in ("I1", "I2", "I3")],
                           "decision": "include" if ok else "exclude", "reason": "mock", "confidence": 0.9})
    if name == "EXTRACT":
        src = u.split('"""', 1)[1]
        q = src.strip()[:60]
        names = re.findall(r"^- (\w+):", u.split("ITEMS:", 1)[1].split("SOURCE", 1)[0], flags=re.M)
        part = re.search(r"part (\d+) of", u)
        sfx = f" (part {part.group(1)})" if part else ""
        return json.dumps({"fields": {n: {"value": f"{n} value 12 participants{sfx}", "evidence": ["s1", "s2"]} for n in names}})
    if name == "ROB_VERIFY":          # the verifier's second look at a flagged draft
        doms = re.findall(r"^- (\w+):", u.split("DOMAINS:", 1)[1].split("STUDY EXTRACTION", 1)[0], flags=re.M)
        if "children" in u.split("SOURCE (", 1)[1]:
            return json.dumps({"decided": False, "domains": [{"domain": doms[0], "judgment": "some_concerns", "agree": False,
                               "rationale": "could be either", "evidence": ["s2"]}], "overall": "low",
                               "explanation": "Whether the model was validated externally is a judgement a person has to make."})
        return json.dumps({"decided": True, "domains": [{"domain": doms[0], "judgment": "high", "agree": False,
                           "rationale": "no comparison group", "evidence": ["s1"]}], "overall": "high",
                           "explanation": "A case series has no comparison group."})
    if name == "ROB":
        doms = re.findall(r"^- (\w+):", u.split("DOMAINS:", 1)[1].split("STUDY EXTRACTION", 1)[0], flags=re.M)
        src = u.split('"""', 1)[1].strip()[:80]
        doubt = "case series" in src or "children" in src                 # the agent doubts one domain of these two
        return json.dumps({"domains": [{"domain": d, "judgment": "low", "rationale": "mock", "evidence": ["s2"]} for d in doms],
                           "overall": "low", "doubts": [{"domain": doms[0], "reason": "the text supports two readings"}] if doubt else []})
    if name == "SYNTH":
        ids = _ids(u.split("INCLUDED STUDIES", 1)[1])
        return json.dumps({"statements": [{"id": f"S{k + 1}", "text": f"Statement {k + 1} reports 12 participants in adults.",
                                           "cites": ids[k::3] or ids[:1], "scope": "adults"} for k in range(3)]})
    if name == "SYNTH_VERIFY":
        return json.dumps({"support": "supported", "errors": [], "notes": [], "overgeneralization": False})
    if name == "FEEDBACK_VERIFY" and "UNCLEAR" in u.split("TARGET OUTPUT", 1)[0]:
        return json.dumps({"verdict": "unclear_request", "explanation": "cannot tell", "clarification_question": "Which value?",
                           "evidence": [], "revised": None})
    if name == "FEEDBACK_VERIFY":
        node = _json_after(u, "TARGET OUTPUT")
        if "should not have been excluded" in u and node and "criteria" in node:
            for a in node["criteria"]:
                a["assessment"] = "met"
        elif node and "fields" in node:
            k = next(iter(node["fields"]))
            node["fields"][k]["value"] = node["fields"][k]["value"] + " (corrected)"
        wrong = "WRONG" in u
        return json.dumps({"verdict": "unsupported" if wrong else "supported", "explanation": "mock",
                           "evidence_quote": "", "revised": None if wrong else node})
    if name == "FEEDBACK_APPLY":
        node = _json_after(u, "TARGET OUTPUT")
        return json.dumps({"revised": node, "explanation": "applied"})
    if name == "IMPACT":
        ids = re.findall(r"^\[([^\]]+)\]", u.split("CANDIDATE RELATED OUTPUTS:", 1)[1], flags=re.M)
        return json.dumps({"updates": [{"id": i, "needs_update": i.startswith("syn:"), "reason": "mock"} for i in ids]})
    if name == "REVISE_DEPENDENT":
        node = _json_after(u, "OUTPUT TO REVISE")
        if node and "text" in node:
            node["text"] = node["text"] + " [revised]"
        return json.dumps({"revised": node, "explanation": "mock"})
    if name == "SYNTH_INTEGRATE":
        st = json.loads(u.split("CURRENT STATEMENTS:", 1)[1].split("OTHER INCLUDED STUDIES", 1)[0])
        rid = re.search(r"NEW STUDY \[(\w+)\]", u).group(1)
        if st:
            st[0]["cites"].append(rid)
        return json.dumps({"statements": st, "changed_ids": [st[0]["id"]] if st else []})
    if name == "CONSISTENCY":
        return json.dumps({"contradictions": []})
    if name == "INJECT_OVERGEN":
        t = re.search(r"STATEMENT: (.*)", u).group(1)
        return json.dumps({"text": t.replace("in adults", "in all patients") + " overall", "what_changed": "dropped adults"})
    if name == "INJECT_FALSE_FEEDBACK":
        return json.dumps({"feedback": "WRONG: the sample size is 999.", "false_claim": "999"})
    if name == "JUDGE_MATCH":
        return json.dumps({"identifies_error": True, "correction_correct": False, "rationale": "mock"})
    if name == "JUDGE_GENUINE":
        return json.dumps({"genuine_error": False, "rationale": "mock"})
    if name == "JUDGE_REVISION":
        rev = u.split("REVISED version (after feedback):", 1)[1].split("THE ERROR", 1)[0].strip()
        gold = u.split("GOLD (correct) version:", 1)[1].split("CORRUPTED", 1)[0].strip()
        return json.dumps({"fixed": "yes" if rev == gold else "no", "introduced_new_error": False, "rationale": "mock"})
    if name == "JUDGE_UNCHANGED":
        return json.dumps({"introduced_new_error": False, "rationale": "mock"})
    if name == "FIELD_JUDGE":
        names = re.findall(r"- name: (\w+)", u)
        return json.dumps({"items": [{"name": n, "label": "supported", "issue": ""} for n in names]})
    if name == "DECOMPOSE":
        ids = re.findall(r"^(ext:\w+|syn:\w+)", u.split("OUTPUTS", 1)[1], flags=re.M)
        fb = u.split("FEEDBACK:", 1)[1].split("OUTPUTS", 1)[0].strip()
        if "every" in fb.lower():
            return json.dumps({"requests": [{"target": i, "pmid": "", "feedback": fb} for i in ids[:2]]})
        return json.dumps({"requests": [{"target": "NEW_PAPER", "pmid": "", "feedback": fb}]})
    if name == "REPAIR":
        node = _json_after(u, "OUTPUT [")
        return json.dumps({"revised": node, "explanation": "repaired"})
    if name == "EXTRACT_MERGE":
        names = re.findall(r"^- (\w+)", u.split("ITEMS AND CANDIDATES:", 1)[1], flags=re.M)
        return json.dumps({"fields": {n: {"value": f"{n} merged value", "evidence": ["s1"]} for n in names}})
    if name == "SOURCE_CHECK":
        return json.dumps({"label": "supported", "rationale": "mock"})
    if name == "SCREEN_VERIFY":
        rec = u.split("RECORD (", 1)[1].split("THE SCREENER'S ASSESSMENTS", 1)[0]
        if "Valoctocogene" in rec and "DECISION: exclude" in u:       # a title/abstract exclusion the verifier disputes
            return json.dumps({"decision": "uncertain", "agree": False, "explanation": "gene therapy for haemophilia; could report emicizumab comparators",
                               "differs_on": [{"id": "I1", "assessment": "unclear", "reason": "comparator not described", "evidence": ["s1"]}]})
        if "DECISION: awaiting" in u:                                      # the screener could not decide: the verifier reads
            if "case series" in rec:
                return json.dumps({"decision": "include", "agree": False, "explanation": "original PK data are reported",
                                   "differs_on": [{"id": "I3", "assessment": "met", "reason": "PK data in the results", "evidence": ["s1"]}]})
            return json.dumps({"decision": "uncertain", "agree": True, "explanation": "cannot tell either", "differs_on": []})
        if "children" in rec and "full/text" in u and "DECISION: include" in u:   # a full-text inclusion the verifier disputes
            return json.dumps({"decision": "exclude", "agree": False, "explanation": "the children cohort reports no PK of its own",
                               "differs_on": [{"id": "I3", "assessment": "not_met", "reason": "no original PK data", "evidence": ["s1"]}]})
        return json.dumps({"decision": "include", "agree": True, "explanation": "same reading", "differs_on": []})
    if name == "SCREEN_VERIFY_BLIND":                    # the blind verifier: no screener's answer shown
        rec = u.split("RECORD (", 1)[1]
        if "case series" in rec:
            return json.dumps({"decision": "include", "explanation": "original PK data are reported",
                               "assessments": [{"id": "I3", "assessment": "met", "reason": "PK data in the results", "evidence": ["s1"]}]})
        return json.dumps({"decision": "uncertain", "explanation": "cannot tell", "assessments": []})
    if name == "ELIGIBILITY_VERIFY":
        return json.dumps({"verdict": "include" if "VERIFIER_DISAGREES" in u else "exclude",
                           "explanation": "mock verifier", "evidence": ["s1"]})
    if name == "PLAN_REVISE":
        cur = _json_after(u, "CURRENT PROTOCOL (JSON):")
        if "risk-of-bias" in u.split("REQUEST FROM THE REVIEW TEAM:", 1)[1].split("\n", 1)[0]:
            cur["risk_of_bias"] = {"tool": "ROBINS-I", "domains": [{"name": "confounding", "description": "Was confounding controlled?"},
                                                                   {"name": "missing_outcome_data", "description": "Were PK outcomes available for nearly all participants?"}]}
            return json.dumps({"protocol": cur, "explanation": "ROBINS-I fits non-randomised PK studies", "changed_ids": []})
        for c in cur.get("criteria", []):
            if c["id"] == "I2":
                c["text"] = c["text"] + " (widened as asked)"
        return json.dumps({"protocol": cur, "explanation": "I2 widened", "changed_ids": ["I2"]})
    if name == "SEARCH_VARIANTS":
        return json.dumps({"variants": [{"name": f"Variant {i}", "query": f"emicizumab[tiab] AND block{i}[tiab]",
                                         "rationale": f"differs in block {i}", "expect": ["sensitive", "balanced", "precise"][i % 3]}
                                        for i in range(1, 6)]})
    if name == "SEARCH_REFINE":
        cur = u.split("CURRENT QUERY", 1)[1].split("\n", 2)[1].strip()
        return json.dumps({"query": cur + " NOT review[pt]", "explanation": "added NOT review[pt]; reports indexed as reviews are lost"})
    if name == "LOCATE":
        return json.dumps({"target": "NEW_PAPER", "field": "", "pmid": ""})
    return json.dumps({"ok": True})

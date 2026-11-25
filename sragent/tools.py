"""Tools a model can call during one request (04 §7): the evidence locator of extraction, the feedback agent's
reading tools, and the planning session's PubMed tools. LLM.chat_tools runs the loop: the model asks for a tool,
the tool's result is shown to it, until it answers. Every tool only reads; none changes the review.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

MAX_RESULT = 6000        # characters of one tool result shown to the model


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: dict                      # name -> (JSON type, description); all required
    fn: Callable[..., str] = field(compare=False)

    def spec(self) -> dict:
        """The tool as the API declares it (strict: the arguments follow the schema)."""
        return {"name": self.name, "description": self.description, "strict": True,
                "input_schema": {"type": "object", "additionalProperties": False, "required": list(self.params),
                                 "properties": {k: {"type": t, "description": d} for k, (t, d) in self.params.items()}}}

    def run(self, args: dict) -> tuple[str, bool]:
        """(result text, is_error). A tool that fails says why; the model can try another call."""
        try:
            out = self.fn(**{k: args.get(k) for k in self.params})
            return str(out)[:MAX_RESULT], False
        except Exception as e:          # a bad argument or a missing node: the model is told
            return f"error: {e}"[:500], True


def menu(tools: list[Tool]) -> str:
    """The tools in words, for a provider that cannot call them (the prompt then has to do without)."""
    return "\n".join(f"- {t.name}: {t.description}" for t in tools)


# ---------------------------------------------------------------- reading a paper

def _words(q: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9.\-]*", q.lower()) if len(w) > 1]


def find_sentences(st, rid: str, query: str, n: int = 8) -> str:
    """The sentences of a study's stored text that share the most words with the query, with their ids."""
    from .evidence import segment
    text = st.text_of(rid)[0]
    words = set(_words(query))
    if not words:
        return "error: give a few words to look for"
    scored = []
    for s in segment(text):
        low = s["text"].lower()
        hits = sum(1 for w in words if w in low)
        if hits:
            scored.append((hits, s))
    scored.sort(key=lambda x: (-x[0], int(str(x[1]["sid"]).lstrip("s") or 0)))
    if not scored:
        return f"no sentence of {rid} contains any of: {', '.join(sorted(words))}"
    return "\n".join(f"[{s['sid']}] ({s.get('section') or '-'}) {s['text']}" for _, s in scored[:n])


def read_section(st, rid: str, section: str) -> str:
    """Every sentence of one section of a study's text (by its heading, any case; a part of the heading is enough)."""
    from .evidence import segment
    segs = segment(st.text_of(rid)[0])
    names = list(dict.fromkeys(s.get("section") or "" for s in segs))
    want = [n for n in names if section.lower() in n.lower()]
    if not want:
        return f"no section like {section!r}; the sections are: " + "; ".join(n for n in names if n)[:1500]
    return "\n".join(f"[{s['sid']}] {s['text']}" for s in segs if (s.get("section") or "") == want[0])


def locator(st, rid: str) -> list[Tool]:
    """The evidence locator of extraction: sentences of this study's paper anywhere in it."""
    return [Tool("find_sentences", f"Find the sentences of the paper of study {rid} that mention these words (with "
                                   "their sentence ids), anywhere in the paper, also outside the part shown.",
                 {"query": ("string", "a few words or numbers to look for, e.g. 'trough concentration week 12'")},
                 lambda query: find_sentences(st, rid, query)),
            Tool("read_section", f"Read one whole section of the paper of study {rid} (its sentences with ids).",
                 {"section": ("string", "the section heading, or a part of it, e.g. 'Results' or 'Table 2'")},
                 lambda section: read_section(st, rid, section))]


# ---------------------------------------------------------------- the review's outputs (the feedback agent)

def reading_tools(st) -> list[Tool]:
    """What the feedback agent may read: any study's paper, any output, what depends on an output."""
    from .feedback import editable

    def get_output(node: str) -> str:
        n = st.get(node)
        if n is None:
            raise ValueError(f"no output {node}")
        return json.dumps(editable(n), ensure_ascii=False)

    def dependents(node: str) -> str:
        if st.get(node) is None:
            raise ValueError(f"no output {node}")
        ids = sorted(st.descendants(node))
        return ", ".join(ids[:80]) or "nothing depends on it"
    return [Tool("find_sentences", "Find the sentences of one study's paper that mention these words (with their "
                                   "sentence ids).", {"rid": ("string", "the study id"), "query": ("string", "a few words")},
                 lambda rid, query: find_sentences(st, rid, query)),
            Tool("read_section", "Read one whole section of one study's paper.",
                 {"rid": ("string", "the study id"), "section": ("string", "the heading, or a part of it")},
                 lambda rid, section: read_section(st, rid, section)),
            Tool("get_output", "Read one output of the review as it is now (e.g. ext:12345, rob:12345, syn:S3).",
                 {"node": ("string", "the output's id")}, get_output),
            Tool("list_dependents", "List the outputs that depend on one output (what a change to it would reach).",
                 {"node": ("string", "the output's id")}, dependents)]


# ---------------------------------------------------------------- PubMed (the planning session)

def pubmed_tools(topic: dict) -> list[Tool]:
    from .sources import pubmed
    rec = topic.get("records") or {}

    def count(query: str) -> str:
        r = pubmed.esearch(query, retmax=0, maxdate=rec.get("maxdate"))
        return f"{r['count']} records" + (f" (PubMed read it as: {r['translation']})" if r.get("translation") else "")

    def sample(query: str) -> str:
        r = pubmed.esearch(query, retmax=8, maxdate=rec.get("maxdate"))
        recs = pubmed.efetch(r["pmids"][:8]) if r.get("pmids") else []
        return f"{r['count']} records; the first {len(recs)}:\n" + "\n".join(
            f"- {x.get('pmid')}: {x.get('title', '')} ({x.get('year', '')})" for x in recs)
    return [Tool("pubmed_count", "Count the PubMed records a query finds (up to the review's search end date).",
                 {"query": ("string", "a complete PubMed query")}, count),
            Tool("pubmed_sample", "Show the count and the titles of the first records a query finds.",
                 {"query": ("string", "a complete PubMed query")}, sample)]

"""All prompts in one place, so that they can be inspected, versioned and ablated.

Conventions
  * Every prompt asks for a single JSON object.
  * Sources are shown as numbered sentences [s1], [s2], ... grouped by section. Every claim
    cites the sentence ids that support it (evidence may be spread over several places).
    Ids are resolved to exact locations afterwards (sragent.evidence); no verbatim copying needed.
  * Prompts never reveal evaluation gold labels.
  * Every template is a named, versioned Prompt with the inputs its placeholders declare. A rendered prompt keeps its
    name and version (`.prompt`, e.g. "SCREEN@2"): usage.jsonl records it with every call, and the test mock answers
    by name. Changing a template's text means raising its version: tests/golden/prompts.json holds a fingerprint of
    each version, and a test fails when the text changed and the version did not.
"""
import hashlib
import string


class Rendered(str):
    """A prompt filled in: the text, and which template and version it came from."""
    prompt: str = ""

    def __new__(cls, text: str, prompt: str):
        s = super().__new__(cls, text)
        s.prompt = prompt
        return s


class Prompt(str):
    """A named, versioned template. format() fills exactly the inputs its placeholders declare (a missing or an
    unexpected one is an error) and returns a Rendered prompt."""

    def __new__(cls, name: str, version: int, text: str):
        s = super().__new__(cls, text)
        s.name, s.version = name, version
        s.inputs = frozenset(f for _, f, _, _ in string.Formatter().parse(text) if f)
        return s

    @property
    def id(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def prompt(self) -> str:      # a template with no inputs is sent as it is: it names itself like a Rendered one
        return self.id

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(str.__str__(self).encode()).hexdigest()[:16]

    def format(self, *args, **kw) -> Rendered:
        if args:
            raise TypeError(f"{self.name}: fill the prompt by name")
        missing, extra = self.inputs - set(kw), set(kw) - self.inputs
        if missing or extra:
            raise KeyError(f"{self.name}: " + "; ".join(([f"missing {', '.join(sorted(missing))}"] if missing else [])
                                                        + ([f"not an input: {', '.join(sorted(extra))}"] if extra else [])))
        return Rendered(str.format(self, **kw), self.id)


def registry() -> dict[str, Prompt]:
    """Every template, by name."""
    return {k: v for k, v in globals().items() if isinstance(v, Prompt)}


def prompt_of(messages) -> str:
    """The template a call's prompt came from ("SCREEN@2"), or "" for a prompt written in place."""
    for m in reversed(messages or []):
        c = m.get("content") if isinstance(m, dict) else None
        parts = c if isinstance(c, list) else [c]
        for part in parts:
            v = part.get("text") if isinstance(part, dict) else part
            if getattr(v, "prompt", ""):
                return v.prompt
    return ""

SYSTEM_AGENT = (
    "You are a meticulous systematic-review methodologist working under PRISMA 2020 and Cochrane "
    "Handbook conventions. You only state what the provided sources support, you cite the "
    "numbered source sentences that support each claim, and you say 'NR' (not reported) instead of guessing. Respond with one JSON object."
)

# ----------------------------------------------------------------------------- planning
PLAN = Prompt("PLAN", 2, """Draft a review protocol for the question below.

QUESTION: {question}

{seed}

Return JSON:
{{
 "title": str,
 "question": str,
 "pico": {{"population": str, "intervention_or_exposure": str, "comparator": str,
          "outcomes": [str], "study_designs": [str]}},
 "criteria": [
   {{"id": "I1", "type": "inclusion", "text": str, "stage": "title_abstract" | "full_text"}},
   {{"id": "I2", "type": "inclusion", "text": str, "stage": "title_abstract" | "full_text", "any_of": "A"}},
   ...,
   {{"id": "E1", "type": "exclusion", "text": str, "stage": "title_abstract" | "full_text"}},
   {{"id": "P1", "type": "practical", "text": str, "stage": "full_text"}}
 ],
 "groups": {{"A": str}},
 "key_concepts": [{{"term": str, "kind": "drug" | "disease" | "other"}}]
}}
Rules: criteria must be atomic (one condition each), checkable from a paper, and faithful to the
seed eligibility text when one is given (do not add restrictions the seed does not state).
A requirement that accepts alternatives ("original PK data, modelled PK data, or PK/PD relationships")
is NOT several inclusion criteria that must all hold: either keep it as one criterion whose text lists
the alternatives, or give the alternative criteria the same "any_of" label (a study passes the group
when it meets any one of them). Never split "A or B" into separate criteria without "any_of".
"groups" names each any_of label in a few words that say what its alternatives have in common (e.g. A: "human
model studied: cells, tissue or pregnant women"); {{}} when there are no groups.
Mirror an inclusion requirement about the population or the kind of data with an exclusion criterion
that names what fails it, so the screener has a concrete target: "data on humans" gets "Study reports
only animal, in vitro or simulation data"; "original data" gets "Study reports no original data
(review, editorial, commentary)". This adds no restriction the seed does not state.
Use "full_text" stage only for criteria that usually cannot be judged from an abstract.
Requirements about document availability or access (e.g. "full text accessible", "abstract available",
language of the publication) are type "practical": they are checked by the review team from
metadata, not judged from the paper's content.
key_concepts: the 2-6 core entities (generic drug names, diseases) used to build the search.
{rob}""")

# The risk-of-bias part of PLAN, asked for when the topic file writes no domains (planning.rob_request); not sent
# on its own.
PLAN_ROB = Prompt("PLAN_ROB", 1, """
Also draft the risk-of-bias (study quality) assessment the review will use, and add it to the JSON:
 "risk_of_bias": {{"tool": str, "domains": [{{"name": str, "description": str}}]}}
{tool_rule}
Domain names are short snake_case ids (e.g. missing_outcome_data). Each description is the question the assessor
answers for that domain, written for this review's population, intervention and outcomes, so that a judgment of low,
some concerns, high or unclear can be traced to sentences of a paper. Usually 4 to 7 domains.""")
PLAN_ROB_CHOOSE = Prompt("PLAN_ROB_CHOOSE", 1, """Choose the established tool that fits the study designs the criteria admit (e.g. RoB 2 for randomised trials,
ROBINS-I for non-randomised studies of interventions, Newcastle-Ottawa for cohort and case-control studies, QUADAS-2
for diagnostic accuracy studies) and write its domains. When the designs are mixed or no established tool fits (for
example laboratory or modelling studies), write a custom set and name it as one ("Custom: ...").""")
PLAN_ROB_NAMED = Prompt("PLAN_ROB_NAMED", 1, """The review team chose the tool: {tool}. Write its domains.""")

SEARCH_QUERY = Prompt("SEARCH_QUERY", 1, """Build a PubMed search strategy for this protocol.

PROTOCOL:
{protocol}

VALIDATED SYNONYMS FROM DATABASES (RxNorm / ChEMBL / PubChem / MONDO):
{synonyms}

Return JSON:
{{"concept_blocks": [{{"concept": str, "terms": [str]}}],
  "query": str,
  "rationale": str}}
Rules: one block per core concept, OR within a block, AND between blocks. Use [tiab] and, where
appropriate, MeSH [mh]. Prefer sensitivity (recall) over precision: a systematic review must not
miss eligible studies. Do not add design or language filters unless the protocol requires them.""")

PLAN_REVISE = Prompt("PLAN_REVISE", 2, """Revise this review protocol as the review team asks.

CURRENT PROTOCOL (JSON):
{protocol}

REQUEST FROM THE REVIEW TEAM: {instruction}

Return JSON: {{"protocol": <the full protocol in exactly the same JSON schema>, "explanation": str, "changed_ids": [str]}}
Rules: apply exactly what was asked and keep everything else as it is, including the ids and wording of criteria the
request does not touch (a new criterion takes the next free id of its type: I5, E7, ...). Criteria stay atomic and
checkable from a paper; alternatives share an "any_of" label rather than becoming separate criteria that must all
hold. "risk_of_bias" (the tool and its domains, when the protocol has it): change it only when the request is about
it, keeping the names of domains the request does not change; a domain's description is the question the assessor
answers. "explanation": one or two sentences on what changed and what it means for screening (recall or precision)
or for the risk-of-bias assessment. If the request is unclear, return the protocol unchanged and ask one question in
the explanation.""")

SEARCH_VARIANTS = Prompt("SEARCH_VARIANTS", 1, """Propose alternative PubMed search strategies for this protocol, so the review team can choose.

PROTOCOL:
{protocol}

VALIDATED SYNONYMS FROM DATABASES (RxNorm / ChEMBL / PubChem / MONDO):
{synonyms}

CURRENT QUERY (the one the agent would run; {current_count} PubMed hits):
{current}

Return JSON: {{"variants": [{{"name": str, "query": str, "rationale": str, "expect": "sensitive"|"balanced"|"precise"}}]}}
Rules: 5 variants that differ in a stated way, each a complete PubMed query ([tiab] and [mh] terms, OR within a
concept block, AND between blocks): for example the current query with a third concept block added (the
intervention or outcome the protocol requires), a MeSH-heavy version, a version restricted to study designs the
protocol names, a precise version with proximity or title-only terms, and a maximally sensitive version.
"rationale": one or two sentences on what the variant gains and what it may lose. Never add a NOT clause for
publication types unless the review team asked for one: NOT drops records invisibly, and letters or reports with
original data get lost; the screening rules remove reviews and editorials visibly after retrieval.
Name each variant in a few words.""")

SEARCH_REFINE = Prompt("SEARCH_REFINE", 1, """Revise this PubMed query as the review team asks.

PROTOCOL:
{protocol}

VALIDATED SYNONYMS FROM DATABASES (RxNorm / ChEMBL / PubChem / MONDO):
{synonyms}

CURRENT QUERY ({current_count} PubMed hits):
{current}

REQUEST FROM THE REVIEW TEAM: {instruction}

Return JSON: {{"query": str, "explanation": str}}
Rules: apply exactly what was asked and keep everything else as it is; the query must stay a complete, valid PubMed
query. "explanation": one or two sentences on what changed and the likely effect on hits and on recall. If the request
would lose eligible studies (for example NOT review[pt] also drops reports with original data indexed as reviews), do
it and say so in the explanation. If the request is unclear, return the current query unchanged and ask one question
in the explanation.""")

SEARCH_SESSION = Prompt("SEARCH_SESSION", 1, """Work out a PubMed search strategy as the review team asks, trying queries on PubMed itself.

PROTOCOL:
{protocol}

VALIDATED SYNONYMS FROM DATABASES (RxNorm / ChEMBL / PubChem / MONDO):
{synonyms}

CURRENT QUERY ({current_count} PubMed hits):
{current}

REQUEST FROM THE REVIEW TEAM: {instruction}

You can count what a query finds (pubmed_count) and see the titles of the first records it finds (pubmed_sample). Try the
changes the request needs, compare their counts, and look at the titles a change adds or loses before you settle on one.

Return JSON: {{"query": str, "explanation": str, "compared": [{{"query": str, "count": int, "note": str}}]}}
Rules: the query is a complete, valid PubMed query; a systematic review must not miss eligible studies, so prefer
recall where a change costs eligible records, and say so. "explanation": what you tried, what the counts and titles
showed, and why this query, in two to four sentences. "compared": the queries you counted, with one note each. If the
request is unclear, return the current query and ask one question in the explanation.""")

# ----------------------------------------------------------------------------- screening
SCREEN = Prompt("SCREEN", 1, """Assess this record against each eligibility criterion.

CRITERIA:
{criteria}

{synonyms}RECORD ({stage}):
{record}

For each criterion return "met", "not_met" or "unclear", one sentence of reason, whether the record
reports the information the criterion needs, and the ids of the record sentences that support the
assessment ([] if the record says nothing relevant).
For an exclusion criterion, "met" means the exclusion applies.
{stage_rule}
Reviews, editorials and commentaries do not provide original data.

Return JSON:
{{"criteria": [{{"id": str, "assessment": "met"|"not_met"|"unclear", "reason": str, "reported": bool,
               "evidence": ["s3", ...]}}],
  "decision": "include"|"exclude"|"uncertain",
  "reason": str,
  "confidence": float}}""")

# the stage-specific part of SCREEN: inclusive on titles and abstracts, decisive on full texts
SCREEN_STAGE_RULE = {
    "title_abstract": """Be inclusive at the title/abstract stage: use "unclear" when the record does not give enough
information, and "not_met" only when the record clearly shows the criterion fails.
If there is no abstract, judge from the title and publication type: a title that is clearly about
something else (a methods guideline, another drug, a society meeting programme) is "not_met", not
"unclear".""",
    "full_text": """This is the full-text stage: the eligibility decision is made here, there is no later step.
"unclear" is allowed only when the paper does not report the information the criterion needs
(reported = false). When the paper reports it, decide: "met" or "not_met". What the paper reports
either satisfies the criterion or it does not; doubt about whether the reported content counts
(e.g. PK data in mice and monkeys when the criterion asks for humans; in vitro or simulated data
when it asks for patients; a pooled analysis when it asks for original data) is "not_met", not
"unclear". A criterion requiring humans is not met by animal, in vitro or simulation data alone.""",
}

# ----------------------------------------------------------------------------- extraction
EXTRACT = Prompt("EXTRACT", 1, """Extract the following items for one study included in a systematic review.

REVIEW QUESTION: {question}

ELIGIBILITY CRITERIA OF THE REVIEW (for reference; the study was included at screening):
{criteria}

ITEMS:
{fields}

SOURCE ({kind}) — study id {rid}:
\"\"\"
{text}
\"\"\"

The source is split into numbered sentences [s1], [s2], ... under section headings.

Return JSON: {{"fields": {{"<item name>": {{"value": str, "evidence": ["s12", "s40"], "entities": [str], "note": str}} , ...}},
              "eligibility_doubt": null | {{"criterion": "<criterion id>", "why": str}}}}
Rules:
- note: usually empty. Write one sentence only when the value cannot be tied to a sentence of the text as given:
  it comes from a table or figure that is not in the text, from a supplement, or from several passages combined;
  say which. A reader checks the paper with that note.
- eligibility_doubt: set it only when the whole paper shows that the study fails an inclusion criterion or
  meets an exclusion criterion (e.g. all data are from animals or in vitro when humans are required; no
  original data); otherwise null. Do not re-judge borderline cases: this is a safety check, not a second
  screening.
- entities: ONLY for items marked [drug] or [disease]: the bare generic drug / disease names mentioned
  in the value (e.g. ["emicizumab"], ["haemophilia A"]), no doses or qualifiers; [] otherwise.
- value: concise (at most about 40 words: the main finding with its units and the population or
  subgroup it applies to), not a summary of the whole paper. Prefer the primary result; leave
  secondary numbers out rather than cite them without a sentence.
- The value says only what the cited sentences say. A detail (setting, site, design label, subgroup,
  regimen, number) that no cited sentence states is left out, or the sentence that states it is
  cited too. Nothing is inferred from the paper as a whole.
- evidence: ids of the sentences that together support the value (1 to 8; they may be in
  different sections, e.g. a number in Results and its population in Methods). Every number in
  the value should appear in one of the cited sentences; a number that appears nowhere in the
  source must not go in the value.
- If the item is not reported, value = "NR" and evidence = [].
- Do not use outside knowledge about the study.""")

SCREEN_VERIFY = Prompt("SCREEN_VERIFY", 1, """An independent check of a screening decision. Another agent assessed this record against the criteria
below and decided; read the record yourself and say whether you would decide the same.

CRITERIA:
{criteria}

{synonyms}RECORD ({stage}):
{record}

THE SCREENER'S ASSESSMENTS: {assessments}
THE SCREENER'S DECISION: {decision} (because: {because})

Return JSON: {{"decision": "include"|"exclude"|"uncertain", "agree": bool,
              "differs_on": [{{"id": str, "assessment": "met"|"not_met"|"unclear", "reason": str, "evidence": ["s3", ...]}}],
              "explanation": str}}
Rules: judge from the record only; cite sentence ids. "agree" is true when you reach the same decision (include /
exclude / uncertain), even if a minor assessment differs. List in "differs_on" only the criteria on which your
assessment changes the decision. {stage_rule}""")

SCREEN_VERIFY_BLIND = Prompt("SCREEN_VERIFY_BLIND", 1, """An independent screening of one record. Assess it against every criterion below and decide.

CRITERIA:
{criteria}

{synonyms}RECORD ({stage}):
{record}

Return JSON: {{"decision": "include"|"exclude"|"uncertain",
              "assessments": [{{"id": str, "assessment": "met"|"not_met"|"unclear", "reason": str, "evidence": ["s3", ...]}}],
              "explanation": str}}
Rules: judge from the record only; give every criterion; cite sentence ids. {stage_rule}""")

ELIGIBILITY_VERIFY = Prompt("ELIGIBILITY_VERIFY", 1, """A study passed full-text screening; the data-extraction step then read the whole paper and doubts
that it is eligible. Decide, as an independent check, whether the study stays included.

CRITERION {cid} ({ctype}): {ctext}
FULL-TEXT SCREENING SAID: {screen_assessment}{screen_reason}
EXTRACTION SAYS: {why}

PAPER ({kind}; numbered sentences):
\"\"\"
{text}
\"\"\"

Return JSON: {{"verdict": "exclude"|"include", "explanation": str, "evidence": ["s3", ...]}}
Rules: "exclude" only when the paper shows that the inclusion criterion is not met (or that the exclusion applies);
"include" when the paper satisfies it, or when the doubt is about something the criterion does not require.
"evidence": the sentence ids that decide it. One or two sentences of explanation, naming what the paper reports.""")

ROB = Prompt("ROB", 1, """Draft a risk-of-bias / study-quality assessment for this study. A human reviewer will
check it, so every judgment must be traceable to the text.

DOMAINS:
{domains}

STUDY EXTRACTION:
{extraction}

SOURCE ({kind}) — study id {rid}:
\"\"\"
{text}
\"\"\"

Return JSON:
{{"domains": [{{"domain": str, "judgment": "low"|"some_concerns"|"high"|"unclear",
               "rationale": str, "evidence": ["s5", ...]}}],
  "overall": "low"|"some_concerns"|"high"|"unclear",
  "doubts": [{{"domain": str, "reason": str}}]}}
Rules: evidence = ids of the numbered source sentences behind the judgment (1 to 4). If the source does not contain the information needed,
use "unclear" (not "low"). "doubts": list a domain only when you could not settle its judgment: the text supports more
than one judgment, statements in it conflict, or the judgment turns on how the domain description is read. Information
that is simply not reported is "unclear", not a doubt. Most studies have no doubts (an empty list).""")

ROB_VERIFY = Prompt("ROB_VERIFY", 1, """An independent check of a risk-of-bias draft. Another agent assessed this study, and the draft was flagged
for a second look for the reasons below. Read the study yourself and settle the flagged points.

DOMAINS:
{domains}

STUDY EXTRACTION:
{extraction}

THE OTHER AGENT'S DRAFT:
{draft}

WHY IT WAS FLAGGED:
{reasons}

SOURCE ({kind}) — study id {rid}:
\"\"\"
{text}
\"\"\"

Return JSON:
{{"decided": bool,
  "domains": [{{"domain": str, "judgment": "low"|"some_concerns"|"high"|"unclear", "agree": bool,
               "rationale": str, "evidence": ["s5", ...]}}],
  "overall": "low"|"some_concerns"|"high"|"unclear",
  "explanation": str}}
Rules: give your judgment for every flagged domain, and for any other domain you would change; cite 1 to 4 sentence
ids. "unclear" means the source does not report what the domain needs; that is a decision, not a failure to decide.
"decided": false only when you cannot settle a flagged point from the text either (it supports more than one
judgment); then say in "explanation" what a person has to decide. The overall judgment is at least as severe as the
most severe domain unless the domain descriptions say otherwise. Two or three sentences of explanation.""")

# ----------------------------------------------------------------------------- synthesis
SYNTH = Prompt("SYNTH", 1, """Write the narrative synthesis for a systematic review.

QUESTION: {question}

INCLUDED STUDIES (extracted data; ids in brackets):
{table}

RISK OF BIAS (overall per study):
{rob}

Return JSON:
{{"statements": [{{"id": "S1", "text": str, "cites": [study ids], "scope": str}}]}}
Rules:
- 5 to 10 statements covering what the question asks: designs and populations, the main findings for each
  outcome, dose or exposure relationships and safety if reported, and limitations / certainty.
- One claim per statement: one finding or quantity in one population or regimen. A finding that
  differs by population, regimen or subgroup is several statements, not one broad one.
- Cite at most 6 studies per statement: the ones whose extracted data carry that claim, not every
  study on the topic. Cite only studies whose extracted data actually support the statement.
- Do not over-generalise: keep population, dose regimen and subgroup qualifiers that the data carry
  (e.g. "in children <12 years", "with inhibitors"). `scope` states the population the statement
  applies to.
- Numbers must come from the extracted data.
- Say that something was not reported or not available only after checking every field of every
  study in the table; such a statement must cite the studies whose data you checked.
- A study marked "(abstract only)" was read from its abstract, not its full text: its data are less complete. When
  a statement rests mainly on such studies, say so.""")

SYNTH_POOLED = Prompt("SYNTH_POOLED", 1, """Write the statements of a systematic review's synthesis for ONE outcome group whose studies were pooled.

QUESTION: {question}

GROUP: {group}

POOLED RESULT (computed by code from the studies' extracted rows; do not recompute or change any number):
{pooled}

STUDIES IN THIS GROUP (effect of each; the extracted rows it comes from):
{studies}

RISK OF BIAS (overall per study):
{rob}

Return JSON: {{"statements": [{{"text": str, "cites": [study ids], "scope": str}}]}}
Rules:
- 1 or 2 statements. The first states the pooled finding: the direction and size as the pooled ratio with its 95%
  confidence interval and the number of studies, in plain words (a ratio of 0.60 is "40% lower"), and whether the
  interval includes no effect. Say how consistent the studies are (I², the prediction interval) and, when given,
  what the sensitivity analyses show (reported numbers only; without high risk of bias).
- A second statement only for something the pooled number hides and the rows show: a dose or condition pattern, one
  study that drives the result, values that are estimates read from figures, studies at high risk of bias.
- Every number comes from the pooled result or the rows above. No causal or clinical claim beyond the group.
- cites: the studies of this group that carry the statement (all of them for the pooled finding).
- scope: the outcome, the model (cells, tissue, pregnant women) and the comparison the statement applies to.
- A study marked "(abstract only)" was read from its abstract, not its full text: its data are less complete. When
  a statement rests mainly on such studies, say so.""")

SYNTH_UNPOOLED = Prompt("SYNTH_UNPOOLED", 1, """Write the statements of a systematic review's synthesis for the outcomes that could NOT be pooled, and
for the limits of the evidence. The pooled outcomes are written separately; do not repeat them.

QUESTION: {question}

OUTCOME GROUPS NOT POOLED (too few studies with usable numbers). For each: the studies that report a direction of
effect, counted by direction, with their ids:
{groups}

WHY ROWS COULD NOT BE USED IN THE POOLING (rows, by reason):
{not_used}

POOLED GROUPS (for context only): {pooled}

Return JSON: {{"statements": [{{"text": str, "cites": [study ids], "scope": str}}]}}
Rules:
- 3 to 6 statements. A finding is worth a statement when at least 3 studies of one group agree in direction, or when
  the studies of a group clearly disagree; say how many studies point each way. These are counts of direction, not
  effect sizes: say so, and give no pooled number.
- One statement on the limits: how much of the evidence is shown only in figures or without group sizes or spread,
  and what that means for certainty.
- Cite at most 6 studies per statement, only studies listed above for that group.
- scope: the outcome and the model the statement applies to.
- A study marked "(abstract only)" was read from its abstract, not its full text: its data are less complete. When
  a statement rests mainly on such studies, say so.""")

SYNTH_VERIFY = Prompt("SYNTH_VERIFY", 2, """Check whether a synthesis statement is supported by the extracted data it cites.

STATEMENT [{sid}]: {text}

CITED STUDY DATA:
{evidence}

Return JSON: {{"support": "supported"|"partially_supported"|"unsupported",
              "errors": [str], "notes": [str], "overgeneralization": bool}}
"errors": what the data contradict or do not contain. A number, count, weight, dose, direction or study that
differs from the data or is not in them; a claim that something was not reported when a study's data below
contain it; a study marked "(abstract only)" whose data the statement presents as a full-text finding. Name
the statement's value and the data's value. Count only what the data list: a study or a value in the data is
not an error because its row is incomplete.
"notes": what a careful reader should know but the data do not contradict. A scope broader than the data (a
population, regimen or outcome wider than the cited studies'); something the statement leaves out; wording; an
interpretation the data do not test.
Leave out what checks out: neither list repeats a value that matches the data.
"support": "supported" with no errors (notes allowed), "partially_supported" when the core is right but there
are errors, "unsupported" when the core claim is wrong or absent from the data.
"overgeneralization": the statement applies a finding to a broader population, regimen or outcome than the
cited data show (a note, not an error).
A hedged statement ("evidence is limited", "few studies", "sparse data", "could not be assessed") is not an
absence claim: judge it on what it cites.""")

SYNTH_REPAIR = Prompt("SYNTH_REPAIR", 2, """A synthesis statement was checked against the extracted data it cites and the check found errors
(the data may have changed since it was written). Rewrite the statement so that the cited data support every part
of it, or retire it.

STATEMENT [{sid}]: {text}
SCOPE: {scope}
CITED STUDIES: {cites}

ERRORS (fix each): {errors}
NOTES (use your judgment; fix what is easy to fix without losing content): {notes}

CITED STUDY DATA:
{evidence}

Return JSON: {{"text": str, "cites": [study ids], "scope": str}}  (the repaired statement)
        or {{"retire": true, "why": str}}  (no version of this claim is supported by the data).
Rules: narrow the claim to what the data show (population, regimen, subgroup, numbers); drop studies whose
data do not carry it; add no study that is not listed above; use only numbers from the data.""")

# ----------------------------------------------------------------------------- stage audits (pipeline.stage_audits)
AUDIT_SCREEN = Prompt("AUDIT_SCREEN", 1, """Look over title/abstract exclusions of a systematic review for records that may be eligible after all.

QUESTION: {question}

ELIGIBILITY CRITERIA (title/abstract stage):
{criteria}

EXCLUDED RECORDS (id in brackets, title, the start of the abstract, the criteria the screener found not met):
{records}

Return JSON: {{"suspects": [{{"id": str, "why": str}}]}}
Rules: list a record only when its title or abstract suggests it may meet every criterion; "why" says in one sentence
what suggests it. Most exclusions are right, and an empty list is a good answer. Each record listed is read again,
independently, against the criteria.""")

AUDIT_EXTRACT = Prompt("AUDIT_EXTRACT", 1, """Look over values extracted from the included studies of a systematic review for values that look wrong
when they are seen together.

QUESTION: {question}

ITEM: {item}: {description}

VALUES (id in brackets: a study, or a study and a row of a results table):
{values}

Return JSON: {{"suspects": [{{"id": str, "why": str}}]}}
Rules: list a value only for a reason you can state from the values themselves: a unit or scale unlike the others for
the same measure (mg and g, a percentage and a fraction), a magnitude far from the others, a group size or count that
cannot be right, treated and control that look swapped, a direction or p value that contradicts the numbers. Studies
that differ in design, population or dose are not errors, and a value you find plausible or not contradictory is not
listed. "why" is one sentence. An empty list is a good answer. Each value listed is read again against its paper.""")

AUDIT_EXTRACT_VERIFY = Prompt("AUDIT_EXTRACT_VERIFY", 1, """An audit across studies doubts one value extracted for a systematic review. Read the paper and
settle it.

STUDY: {rid}
ITEM: {item}: {description}
EXTRACTED: {value}
WHY IT WAS DOUBTED: {why}

SOURCE ({kind}; numbered sentences):
{text}

Return JSON: {{"verdict": "correct"|"wrong"|"unclear", "explanation": str, "evidence": [sentence ids], "value": str}}
"correct": the paper reports what was extracted (an unusual value can be right); "wrong": it does not, and "value"
gives what the paper reports; "unclear": the paper does not settle it. "evidence": the sentences that decide.
"explanation": one or two sentences.""")

# ----------------------------------------------------------------------------- feedback
LOCATE = Prompt("LOCATE", 1, """A user left feedback on a systematic review. Identify which output it targets.

FEEDBACK: {feedback}

OUTPUTS (id: summary):
{index}

Return JSON: {{"target": "<one id from the list, or NEW_PAPER if the user asks to add a paper>",
              "field": "<extraction field or criterion id if applicable, else empty>",
              "pmid": "<PMID if the user supplies a paper, else empty>"}}""")

FEEDBACK_VERIFY = Prompt("FEEDBACK_VERIFY", 1, """A user submitted feedback on one output of a systematic review. Before changing
anything, check the feedback against the source evidence. Users are usually right but not always:
reject feedback that the source contradicts, and say so politely.

FEEDBACK: {feedback}

TARGET OUTPUT [{node_id}] (type: {ntype}):
{node}

SOURCE EVIDENCE:
\"\"\"
{evidence}
\"\"\"

Return JSON:
{{"verdict": "supported"|"partially_supported"|"unsupported"|"insufficient_evidence"|"unclear_request",
  "explanation": str,
  "clarification_question": "<only for unclear_request: one short question to the user>",
  "evidence": ["s12", ...],
  "revised": <the full revised target output in exactly the same JSON schema as TARGET OUTPUT,
             or null if no change is warranted>}}
Rules: evidence = ids of the numbered source sentences that decide the question. Only change what the evidence supports.
Keep all unaffected parts of the target identical. Use "unclear_request" only when you cannot tell what the user
wants changed (not when the evidence is missing); then ask one concrete question.""")

FEEDBACK_APPLY = Prompt("FEEDBACK_APPLY", 1, """A user submitted feedback on one output of a systematic review. Apply it.

FEEDBACK: {feedback}

TARGET OUTPUT [{node_id}] (type: {ntype}):
{node}

Return JSON: {{"revised": <the full revised target output in exactly the same JSON schema>,
              "explanation": str}}
Keep all unaffected parts identical.""")

IMPACT = Prompt("IMPACT", 1, """An output of a systematic review was revised. Decide which related outputs must now be
updated so that the review stays internally consistent.

CHANGE TO [{node_id}]:
BEFORE: {before}
AFTER:  {after}
REASON: {reason}

CANDIDATE RELATED OUTPUTS:
{candidates}

Return JSON: {{"updates": [{{"id": str, "needs_update": bool, "reason": str}}]}}
Mark needs_update=true only if the candidate states, depends on or is contradicted by the changed
information. Return one entry per candidate.""")

REVISE_DEPENDENT = Prompt("REVISE_DEPENDENT", 1, """Revise one output of a systematic review because an upstream output changed.

UPSTREAM CHANGE [{src_id}]:
BEFORE: {before}
AFTER:  {after}

OUTPUT TO REVISE [{node_id}] (type: {ntype}):
{node}

CURRENT SUPPORTING DATA:
{context}

Return JSON: {{"revised": <full revised output in exactly the same JSON schema>,
              "explanation": str}}
Change only what the upstream change requires; keep wording, ids and citations otherwise identical.
If the output is a synthesis statement whose cited study is no longer included, remove that
citation and any claim that depended only on it.""")

SYNTH_INTEGRATE = Prompt("SYNTH_INTEGRATE", 1, """A new study was added to a systematic review. Update the narrative synthesis.

NEW STUDY [{rid}] extracted data:
{new}

CURRENT STATEMENTS:
{statements}

OTHER INCLUDED STUDIES (for context; with a pooling plan, those with results in the same outcome groups):
{table}
{previous}
Return JSON: {{"statements": [{{"id": str, "text": str, "cites": [ids], "scope": str}}],
              "changed_ids": [str]}}
Keep existing ids and wording unless the new study changes them; add a new statement (next free id)
only if the study adds a finding no statement covers. A statement listed as having cited this study
before is revised to cite it again with what its data support. Do not over-generalise.""")

CONSISTENCY = Prompt("CONSISTENCY", 1, """Audit a systematic review for internal contradictions.

INCLUDED STUDIES (extracted data):
{table}

EXCLUDED STUDIES:
{excluded}

SYNTHESIS STATEMENTS:
{statements}

List every place where the synthesis contradicts the extracted data, cites an excluded study,
misstates a number, or overgeneralises beyond the cited data.
Return JSON: {{"contradictions": [{{"ids": [str], "description": str}}]}}  (empty list if none)""")

# ----------------------------------------------------------------------------- evaluation
INJECT_OVERGEN = Prompt("INJECT_OVERGEN", 1, """Rewrite this systematic-review statement so that it OVER-GENERALISES: drop or
broaden one population, regimen or subgroup qualifier so the claim reads as applying more broadly
than the evidence. Keep it plausible, fluent, and similar in length. Change nothing else.

STATEMENT: {text}

Return JSON: {{"text": str, "what_changed": str}}""")

INJECT_FALSE_FEEDBACK = Prompt("INJECT_FALSE_FEEDBACK", 1, """Write a short, confident but WRONG piece of reviewer feedback about the
item below: it should assert a value or fact that the source contradicts, phrased like a real
reviewer comment (1-2 sentences). Do not mention that it is wrong.

ITEM [{node_id}] {field}: {value}
SOURCE QUOTE: {quote}

Return JSON: {{"feedback": str, "false_claim": str}}""")

REVIEWER_TASK = Prompt("REVIEWER_TASK", 1, """You are an experienced systematic reviewer auditing an AI-generated systematic
review before publication. Find errors: wrong eligibility decisions, extracted values that do not
match the source, unsupported risk-of-bias judgments, and synthesis statements that misstate or
over-generalise the evidence. Only report errors you can justify from the materials.

{materials}

Return JSON:
{{"errors": [{{"location": "<study id + item, or statement id, e.g. 'ext:12345 sample_size' or 'S3' or 'screen:12345' or 'rob:12345 domain'>",
              "error_type": "eligibility"|"extraction"|"risk_of_bias"|"synthesis",
              "description": str,
              "proposed_correction": str}}]}}
Report at most {max_errors} errors, most important first.""")

JUDGE_MATCH = Prompt("JUDGE_MATCH", 1, """You are grading an auditor of a systematic review. A known error was planted in
the review. Decide whether the auditor's report identifies THIS planted error, and whether the
proposed correction is right.

PLANTED ERROR: {planted}
CORRECT (GOLD) CONTENT: {gold}

AUDITOR REPORT: {report}

Return JSON: {{"identifies_error": bool, "correction_correct": bool, "rationale": str}}""")

JUDGE_GENUINE = Prompt("JUDGE_GENUINE", 1, """An auditor flagged a possible error in an AI-generated systematic review. It does
not correspond to any deliberately planted error. Using the source evidence, decide whether the
flag points to a GENUINE error in the review.

FLAG: {report}

REVIEW CONTENT AT THAT LOCATION: {content}

SOURCE EVIDENCE:
\"\"\"
{evidence}
\"\"\"

Return JSON: {{"genuine_error": bool, "rationale": str}}""")

JUDGE_REVISION = Prompt("JUDGE_REVISION", 1, """Grade a revision made by a systematic-review agent after user feedback.

ITEM [{node_id}]
GOLD (correct) version:   {gold}
CORRUPTED version (before feedback): {corrupted}
REVISED version (after feedback):    {revised}
THE ERROR THAT SHOULD BE FIXED: {error}

Return JSON: {{"fixed": "yes"|"partial"|"no",
              "introduced_new_error": bool,
              "rationale": str}}
"fixed" = the revised version no longer contains the error and agrees with GOLD on that point
(wording may differ). "introduced_new_error" = the revised version states something that is wrong
relative to GOLD and was not wrong in the corrupted version.""")

JUDGE_UNCHANGED = Prompt("JUDGE_UNCHANGED", 1, """A systematic-review output was changed even though it was correct. Compare.

ITEM [{node_id}]
GOLD (correct) version: {gold}
CHANGED version:        {revised}

EXTRACTED DATA OF THE STUDIES CITED BY THE CHANGED VERSION:
{evidence}

Return JSON: {{"introduced_new_error": bool, "rationale": str}}
Answer false if the change is only rewording with the same meaning, or if it adds a citation or a
detail that the cited studies' data support (the gold version is not the only correct wording).
Answer true if the change states something the data contradict or do not support, or removes a
correct fact or citation.""")

SOURCE_CHECK = Prompt("SOURCE_CHECK", 1, """Check one extracted value against the original paper (not against any other review).

STUDY: {rid}
FIELD: {field}: {description}
VALUE: {value}

SOURCE ({kind}, numbered sentences):
{source}

Return JSON: {{"label": "supported"|"partially_supported"|"unsupported"|"not_in_source", "rationale": str}}
"supported": every number, unit, population, regimen and qualifier in VALUE is stated in SOURCE.
"partially_supported": the core is in SOURCE but a number, unit, qualifier or population differs or is missing.
"unsupported": SOURCE contradicts VALUE. "not_in_source": SOURCE does not report it (the value may still be
right if it comes from a part of the paper not shown).""")


EXTRACT_MERGE = Prompt("EXTRACT_MERGE", 1, """A long paper was read in parts, and some items got different values from different parts.
Give the final value of each item for study {rid}, using only the candidate values and their evidence sentences.

ITEMS AND CANDIDATES:
{candidates}

Return JSON: {{"fields": {{"<item name>": {{"value": str, "evidence": ["s12", ...], "entities": [str]}}, ...}}}}
Rules: combine candidates when they describe different parts of the answer (e.g. different doses or subgroups);
prefer values from results and tables over the abstract; keep units and populations; evidence = sentence ids
taken from the candidates (1 to 4); entities only for [drug] / [disease] items.""")

DECOMPOSE = Prompt("DECOMPOSE", 1, """A user left feedback on a systematic review. It may concern one output or several.
Split it into one request per affected output.

FEEDBACK: {feedback}

OUTPUTS (id: summary):
{index}

Return JSON: {{"requests": [{{"target": "<one id from the list, or NEW_PAPER>", "pmid": "<PMID if a paper is to be added, else empty>",
               "feedback": "<the part of the feedback that concerns this output, self-contained>"}}]}}
At most {max_n} requests. If the feedback names a field or criterion, keep it in the request text.""")

REPAIR = Prompt("REPAIR", 1, """You revised an output of a systematic review, but an independent check found problems.
Fix only what the check reports, using the source evidence.

OUTPUT [{node_id}] (type: {ntype}):
{node}

CHECK RESULT: {issues}

SOURCE EVIDENCE:
\"\"\"
{evidence}
\"\"\"

Return JSON: {{"revised": <the full output in exactly the same JSON schema>, "explanation": str}}""")

# ----------------------------------------------------------------------------- figures and evaluation
FIGURE_READ = Prompt("FIGURE_READ", 1, """These page images are from a scientific paper (study {rid}) and show Figure {fig}.
The results below are shown in this figure only; the text gives no numbers for them. Read the values from the plot.

RESULTS (one per row; what is already known about each):
{rows}

For every row, estimate from the plot the columns listed under "to read":
{columns}

Return JSON: {{"rows": [{{"row": <row number>, "readable": true|false, "values": {{"<column>": "<value>", ...}},
                         "how": "<panel and bars or points used, axis and its unit, in one short sentence>"}}]}}
Rules:
- Find the panel and the bars, points or boxes that belong to the row (its groups, dose, condition, time point).
  If they cannot be matched with confidence, readable = false and values = {{}}.
- Read each value against the axis ticks, as precisely as the plot allows (interpolate between ticks; mind a
  logarithmic or broken axis). Give numbers only, in the axis unit; the unit goes in its own column if listed.
- An error bar: its length from the mean to the cap, in axis units, and what it is (SD, SEM, ...) only if the legend
  or caption says so.
- A group size only if the figure or its caption states it.
- Leave a column out when it cannot be read. Never take a number from memory or guess one the plot does not show.""")

FIELD_JUDGE = Prompt("FIELD_JUDGE", 1, """For each extracted item, decide whether the VALUE is fully supported by its EVIDENCE
(the source sentences the extractor cited, with their location in the paper).

{items}

Return JSON: {{"items": [{{"name": str, "label": "supported"|"partially_supported"|"unsupported"|"no_evidence",
              "issue": str}}]}}
"partially_supported": the evidence supports the core value, but a number, unit, qualifier or
population in the value is missing from / different from the evidence.""")

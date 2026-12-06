"""The one list of run-file settings.

Every setting a run file can write, except the structured sections (`budget`, `models`, `eval.models`, `include`),
is one entry of SETTINGS: its key, default, allowed values, meaning, and whether it is fixed once the review has
started. Everything else is derived from it:

- config.DEFAULTS (the defaults) and the checks of load_config (`check`, `unknown`);
- config_lock.LOCKED (the fixed settings, after the topic's);
- the Settings form of the web interface (/api/settings) and the settings of the new-review form (`new_review`);
- the settings tables of configs/README.md (`markdown`; `sragent settings --readme` rewrites them, and a test
  checks that they match).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from . import stagespec

GROUPS = (
    ("people", "People and gates"),
    ("checks", "Second readings and checks"),
    ("screening", "Screening"),
    ("fulltext", "Full texts"),
    ("stages", "Stages"),
    ("updates", "Out-of-date outputs"),
    ("feedback", "Feedback"),
    ("requests", "Model requests"),
    ("services", "Files and services"),
    ("local", "Local servers"),
    ("eval", "Evaluation"),
)
KINDS = ("bool", "int", "float", "choice", "multi", "text", "path")
SECTIONS = ("pipeline", "update_policy", "feedback", "llm_defaults", "local", "eval")   # mappings of settings
SKIPPABLE = tuple(k for k in stagespec.KEYS if k not in ("protocol", "screen", "report"))
BATCH_STAGES = ("screen", "eligibility")      # the stages whose bulk calls can go through a batch API


@dataclass(frozen=True)
class Setting:
    key: str                       # dotted: pipeline.verify_rob, or a top-level key
    default: Any
    kind: str                      # one of KINDS
    group: str                     # one of GROUPS
    label: str                     # plain words, for the forms
    help: str                      # one sentence: the form's hint, the new run file's comment, the README
    more: str = ""                 # further detail (README, and the form's "more")
    choices: tuple = ()            # choice and multi
    null_ok: bool = False          # null (blank in a form) is allowed
    fixed: bool = False            # fixed once the review has started (config_lock)
    advanced: bool = False         # under Advanced in the forms
    benchmark: bool = False        # only for benchmark topics (shown only there)
    form: bool = True              # editable in the Settings form (else only in the file)
    suggest: dict = field(default_factory=dict)   # human_mode -> the value a new review of that mode starts with

    @property
    def section(self) -> str | None:
        return self.key.split(".", 1)[0] if "." in self.key else None

    @property
    def name(self) -> str:
        return self.key.rsplit(".", 1)[-1]


S = Setting
_POLICY = ("auto = brought up to date and applied; propose = brought up to date and offered in Needs you to accept or "
           "reject; manual = only listed, a person decides")
SETTINGS: tuple[Setting, ...] = (
    # ------------------------------------------------------------ people and gates
    S("pipeline.human_mode", "human_in_the_loop", "choice", "people", "People",
      "human_in_the_loop: people approve the protocol, decide unclear records and confirm or correct the agent's work; "
      "agent_only: people only supply the full texts the agent asks for.",
      "In agent-only mode judgment actions are refused. Every human input is logged in provenance.jsonl.",
      choices=("human_in_the_loop", "agent_only"), fixed=True),
    S("pipeline.fulltext_unclear", "await", "choice", "people", "Still unclear after the full text",
      "await: a person decides; include: included and flagged; exclude: excluded.",
      "With human_mode agent_only it must be include or exclude: no person decides.",
      choices=("await", "include", "exclude"), fixed=True),
    S("pipeline.confirm_search", False, "bool", "people", "Confirm the search query first",
      "The search runs only with a query the review team confirmed on the Search page; off: the agent's query runs.",
      "The first run that reaches the search drafts the agent's query and five alternatives with their PubMed counts "
      "and stops; on the Search page changes can be asked in plain words, any query can be counted, and one is "
      "confirmed. The next run searches with it.",
      suggest={"human_in_the_loop": True}),
    S("pipeline.wait_for_pdfs", False, "bool", "people", "Wait for requested PDFs before the synthesis",
      "The first synthesis is written only once every requested full text is supplied or declared not obtainable.",
      "The run stops before the synthesis and lists what is missing (needed_pdfs.csv); `sragent run` continues when "
      "the list is settled. A synthesis that exists is never held back; later PDFs still reach it through the update "
      "engine.",
      suggest={"human_in_the_loop": True}),
    # ------------------------------------------------------------ second readings and checks
    S("pipeline.verify_screening", "off", "choice", "checks", "Second reading of screening",
      "Which screening decisions a second agent (the stage's verifier) reads: pending = records undecided after their "
      "full text; conflict = also those the screener's overall answer disagrees with; full_text = every full-text "
      "decision; all = also title/abstract exclusions.",
      "See Second readings of screening below.",
      choices=("off", "pending", "conflict", "full_text", "all"), suggest={"human_in_the_loop": "pending"}),
    S("pipeline.verify_screening_blind", True, "bool", "checks", "Blind second reading",
      "The screening verifier reads the record and the criteria without the screener's answer, and the two readings "
      "are compared afterwards; off: it is shown that answer.",
      "Shown the first answer, the verifier tends to agree with it: on the benchmark the anchored reading agreed with "
      "every answer, the blind one caught a missed study and two of three full-text errors."),
    S("pipeline.verify_rob", "off", "choice", "checks", "Second reading of risk of bias",
      "Risk-of-bias drafts with a reason for a second look: off = they go to a person; flagged = the verifier "
      "settles them first and a person sees only what it cannot settle.",
      "A reason is the agent's own doubt about a domain, a low or high judgment citing no sentence, or an overall "
      "milder than a domain. With flagged, the verifier (models.rob.verifier) reads the source, the draft and the "
      "reasons; its judgments replace the draft's and the agent's are kept beside them. Drafts without a reason are "
      "optional in both cases and marked as drafts in the report. One verifier call per flagged draft.",
      choices=("off", "flagged"), suggest={"human_in_the_loop": "flagged"}),
    S("pipeline.verify_synthesis", True, "bool", "checks", "Check synthesis statements",
      "Every synthesis statement is checked against the data it cites."),
    S("pipeline.repair_synthesis", True, "bool", "checks", "Repair statements with errors",
      "One repair round: a statement the check found an error in (not only notes) is fixed against what the data show, "
      "checked again, and retired if still unsupported; an error still found goes to Needs you."),
    S("pipeline.stage_audits", [], "multi", "checks", "Stage audits",
      "After these stages the verifier looks across their outputs for the ones that look wrong together (screen: "
      "exclusions that may be eligible; extract: values unlike the others), and reads each suspect again.",
      "screen: the agent's title/abstract exclusions in batches; each suspect gets the independent second reading of "
      "screening, and a disagreement sends the record to its full text. extract: the values of each item across the "
      "studies (rows by outcome group); each suspect is read against its paper, a value the paper reports is recorded "
      "as checked, one it does not is a flag for you. No value is changed. Records and extractions are audited again "
      "only when they changed. Off by default: measure it on a benchmark first.",
      choices=("screen", "extract")),
    S("pipeline.evidence_locator", False, "bool", "checks", "Evidence locator in extraction",
      "The extractor may look up sentences anywhere in the paper (find_sentences, read_section) before it answers, so "
      "a value is cited where the model found it.",
      "Each look-up is one more call. Only the anthropic provider calls tools; other providers extract as before. "
      "Off: on the benchmark it did not raise the share of values supported by their sentences.", advanced=True),
    S("pipeline.validate_terms", True, "bool", "checks", "Check drug and disease terms",
      "Drug and disease terms are looked up in RxNorm, PubChem, ChEMBL and MONDO; the result is a marker beside the "
      "value."),
    # ------------------------------------------------------------ screening
    S("pipeline.reassess_excluded", "all", "choice", "screening", "Excluded records after a criterion changes",
      "all: every excluded record is read again, so each has an answer on every criterion; needed: only those an "
      "answer on the changed criterion could bring back.",
      "With needed, the others stay excluded and show \"Not assessed\" on that criterion until a later change makes "
      "the answer matter. Edit criteria on the protocol card lets you choose for one change, with both costs shown. "
      "Records excluded by a screening rule are never read again.",
      choices=("all", "needed")),
    S("pipeline.batch_stages", [], "multi", "screening", "Batch calls (half price, slower)",
      "These stages' writer calls go through the provider's batch API at half price; the answers usually arrive "
      "within the hour, at most 24 hours.",
      "The anthropic and openai providers send batches, gemini with the google-genai package installed; another model "
      "makes normal calls, and the log says why. 1,000 requests per batch, written to "
      "the review before the next is sent; a job stopped while waiting collects its batch next time without paying "
      "twice. Only as many requests as the budget has room for are sent; one with no usable answer is asked "
      "normally. Verifier calls are normal calls.",
      choices=BATCH_STAGES),
    S("pipeline.max_records", None, "int", "screening", "Records to screen",
      "Screen a sample of this many records; every known answer is kept. Empty: all records.",
      null_ok=True, fixed=True, benchmark=True),
    S("pipeline.screen_sample_seed", 13, "int", "screening", "Sample seed",
      "The seed of that sample.", fixed=True, advanced=True, benchmark=True),
    S("pipeline.fulltext_screen_chars", 15000, "int", "screening", "Characters read at full-text screening",
      "How much of a paper the full-text screener reads (abstract, results, tables and methods first).",
      "A small value makes it answer \"not reported\" for data later in the text; 60000 reads most papers whole.",
      advanced=True),
    # ------------------------------------------------------------ full texts
    S("pipeline.fulltext", True, "bool", "fulltext", "Look for open-access full texts",
      "Open-access full texts are fetched from Europe PMC."),
    S("pipeline.open_access_lookup", True, "bool", "fulltext", "Look for other legal copies",
      "Unpaywall and OpenAlex are asked for legal open-access copies (Unpaywall needs the contact email)."),
    S("pipeline.keep_fetched_files", True, "bool", "fulltext", "Keep fetched files",
      "What the agent fetched is kept in fulltext/auto/ beside your PDFs: the parsed text and, for articles with a "
      "PMC id, the PDF.", "`sragent fetch-files` does it for an existing review.", advanced=True),
    S("pipeline.fulltext_dir", None, "path", "fulltext", "Folder of your PDFs",
      "Where supplied PDFs are read from, from the project root. Empty: <run folder>/fulltext.",
      null_ok=True, advanced=True),
    S("pipeline.pdf_parser", "auto", "choice", "fulltext", "PDF reader",
      "auto: Azure Content Understanding when it is configured, else pdftotext; a scan without a text layer is read "
      "by local text recognition.", choices=("auto", "azure_cu", "pdftotext"), advanced=True),
    S("pipeline.azure_cu_analyzer", "prebuilt-documentSearch", "text", "fulltext", "Azure analyzer",
      "prebuilt-documentSearch, or prebuilt-layout (cheaper, no figure descriptions).", advanced=True),
    S("pipeline.vision_pages", False, "bool", "fulltext", "Read table and figure pages as images",
      "Without Azure, table and figure pages are transcribed by a multimodal writer model; this only adds to a PDF "
      "that already has text.", advanced=True),
    S("pipeline.vision_max_pages", 6, "int", "fulltext", "Pages read as images",
      "The most pages of one paper transcribed that way.", advanced=True),
    S("pipeline.context_chars", 60000, "int", "fulltext", "Characters per extraction call",
      "How much of a paper one extraction or risk-of-bias call reads; longer papers are read in parts.",
      advanced=True),
    S("pipeline.max_stored_chars", 400000, "int", "fulltext", "Characters stored per paper",
      "How much of a full text is stored; prompts select from it.", advanced=True),
    # ------------------------------------------------------------ stages
    S("pipeline.citation_chasing", True, "bool", "stages", "Citation chasing",
      "The papers each included study cites and the papers citing it are found (OpenAlex, else NCBI) and screened "
      "like any record.",
      "Papers already in the review, published after the search end date, or not mentioning an intervention term "
      "are dropped first. No model calls of its own, but the screenings cost: about 6 new candidates per included "
      "study on the benchmark. Off: the report leaves citation searching out of its methods and flow diagram.",
      ),
    S("pipeline.citation_chasing_rounds", 1, "int", "stages", "Rounds of citation chasing",
      "How many times citation chasing is repeated on what it found.", advanced=True),
    S("pipeline.citation_chasing_max_citing", 400, "int", "stages", "Citing papers per study",
      "The most citing papers looked at for one included study.", advanced=True),
    S("pipeline.skip_stages", [], "multi", "stages", "Stages left out",
      "These stages are left out entirely; protocol, title/abstract screening and the report cannot be.",
      choices=SKIPPABLE),
    # ------------------------------------------------------------ out-of-date outputs
    S("update_policy.screen", "auto", "choice", "updates", "Screening decisions", _POLICY + ".",
      "Outputs a person decided, confirmed or edited are never overwritten, whatever the policy.",
      choices=("auto", "propose", "manual")),
    S("update_policy.extraction", "auto", "choice", "updates", "Extractions", _POLICY + ".",
      choices=("auto", "propose", "manual")),
    S("update_policy.rob", "auto", "choice", "updates", "Risk-of-bias assessments", _POLICY + ".",
      choices=("auto", "propose", "manual")),
    S("update_policy.synthesis", "auto", "choice", "updates", "Synthesis statements", _POLICY + ".",
      "propose keeps every change to the conclusions under your approval.", choices=("auto", "propose", "manual")),
    # ------------------------------------------------------------ feedback
    S("feedback.verify_feedback", True, "bool", "feedback", "Check feedback first",
      "Your feedback is checked against the evidence before it changes anything."),
    S("feedback.propagate", True, "bool", "feedback", "Revise what depends on it",
      "The outputs that depend on what the feedback changed are revised too; off: only the output it names."),
    S("feedback.auto_accept", False, "bool", "feedback", "Apply without confirmation",
      "The agent's proposals are applied without asking you to accept them."),
    S("feedback.agent", False, "bool", "feedback", "Feedback agent that reads sources",
      "Checking your feedback, the agent may read any study's paper (find_sentences, read_section), any output and "
      "what depends on it before it answers; what it read is kept with the proposal.",
      "Each read is one more call. Only the anthropic provider calls tools. Off: on the benchmark it changed no "
      "outcome of the feedback cases.", advanced=True),
    S("feedback.post_check", True, "bool", "feedback", "Check revised outputs",
      "Every revised output is checked again, with a repair round."),
    S("feedback.max_repair_rounds", 1, "int", "feedback", "Repair rounds",
      "Repair rounds after that check.", advanced=True),
    S("feedback.global_audit", True, "bool", "feedback", "Audit the whole review",
      "After revisions that reach other outputs, the whole review is audited for contradictions.", advanced=True),
    # ------------------------------------------------------------ model requests (a model cell can override any)
    S("llm_defaults.concurrency", 4, "int", "requests", "Requests at the same time",
      "Model requests this process sends in parallel."),
    S("llm_defaults.max_tokens", 8192, "int", "requests", "Longest reply",
      "The most tokens a model may write in one reply."),
    S("llm_defaults.temperature", 0.0, "float", "requests", "Temperature",
      "Sampling temperature.", advanced=True),
    S("llm_defaults.timeout", 600, "float", "requests", "Timeout",
      "Seconds before a request is given up and tried again.", advanced=True),
    S("llm_defaults.max_retries", 4, "int", "requests", "Retries",
      "Retries of a failed request.", advanced=True),
    S("llm_defaults.json_mode", True, "bool", "requests", "JSON replies",
      "Replies are asked for as JSON.",
      "On the anthropic, openai and gemini providers the prompts that run once per record or study (screening and its "
      "verifier, extraction, risk of bias and its verifier, the statement check) also ask for their exact reply shape "
      "(sragent/schemas.py; openai and gemini: a strict json_schema), so those replies are valid by construction; "
      "about 500 more input tokens a call (about 2,300 for extraction). A shape the API refuses is asked in plain JSON "
      "mode from then on. Local servers keep plain JSON mode.", advanced=True),
    S("llm_defaults.api_env", "api_env.yaml", "path", "requests", "API keys file",
      "The file with the API keys, relative to the file it is written in. Empty: the keys come from environment "
      "variables only.", null_ok=True, advanced=True),
    # ------------------------------------------------------------ files and services
    S("contact_email", "", "text", "services", "Contact email",
      "Sent to NCBI, Unpaywall and OpenAlex; Unpaywall needs it to find open-access full texts.",
      "It may be written in api_env.yaml (kept out of git) instead."),
    S("ncbi_api_key", "", "text", "services", "NCBI API key",
      "Optional: a higher PubMed rate limit.", advanced=True),
    S("cache_dir", ".cache", "path", "services", "Cache folder",
      "Model and web answers cached for all runs, from the project root.", advanced=True),
    S("models_file", "configs/models.yaml", "path", "services", "Model catalog",
      "The provider and price of each model, relative to the file it is written in.", advanced=True),
    S("run_dir", None, "path", "services", "Output folder",
      "Derived from the run file's path (runs/<its path under configs/>); write it only to override that.",
      null_ok=True, advanced=True, form=False),
    # ------------------------------------------------------------ local servers (provider: local)
    S("local.endpoints_file", "local_endpoints.yaml", "path", "local", "Endpoint list",
      "The live list of your vLLM servers and the roles each may serve, relative to the file it is written in.",
      advanced=True),
    S("local.poll_interval", 2, "float", "local", "Poll interval", "Seconds between checks of the list.", advanced=True),
    S("local.retry_interval", 5, "float", "local", "Retry interval",
      "Seconds before a failed server is tried again.", advanced=True),
    S("local.probe_timeout", 5, "float", "local", "Probe timeout", "Seconds a server has to answer a probe.",
      advanced=True),
    S("local.wait_timeout", None, "float", "local", "Wait timeout",
      "Seconds to wait for an updated or recovered server. Empty: until cancelled.", null_ok=True, advanced=True),
    # ------------------------------------------------------------ evaluation (`sragent eval`)
    S("eval.budget_usd", 8.0, "float", "eval", "Budget per evaluation",
      "US dollars one evaluation run may spend (each has its own usage.jsonl).", benchmark=True),
    S("eval.seed", 2026, "int", "eval", "Seed", "Seed of the evaluation's samples.", advanced=True, benchmark=True),
    S("eval.grounding_max_studies", 15, "int", "eval", "Studies checked for grounding",
      "Empty: every supplied study.", null_ok=True, advanced=True, benchmark=True),
    S("eval.claim1_sets", 2, "int", "eval", "Claim 1 sets", "Material sets of Claim 1.", advanced=True,
      benchmark=True),
    S("eval.claim1_repeats", 1, "int", "eval", "Claim 1 repeats", "Repeats of each set.", advanced=True,
      benchmark=True),
    S("eval.claim1_source_chars", 5000, "int", "eval", "Claim 1 source characters",
      "Characters of each study's source text.", advanced=True, benchmark=True),
    S("eval.claim1_total_chars", 450000, "int", "eval", "Claim 1 total characters",
      "Cap on the whole materials bundle (about 115k tokens); the per-study cap shrinks for both conditions until "
      "it fits.", advanced=True, benchmark=True),
    S("eval.claim1_genuine_checks", 5, "int", "eval", "Claim 1 genuine checks",
      "Flags of the simulated reviewer checked for being genuine.", advanced=True, benchmark=True),
    S("eval.claim2_cases_per_type", 1, "int", "eval", "Claim 2 cases per type", "Planted errors of each type.",
      advanced=True, benchmark=True),
    S("eval.claim2_repeats", 1, "int", "eval", "Claim 2 repeats", "Repeats of each case.", advanced=True,
      benchmark=True),
    S("eval.claim2_build_attempts", 3, "int", "eval", "Claim 2 build attempts",
      "Attempts to build each case.", advanced=True, benchmark=True),
    S("eval.judge_agreement_items", 25, "int", "eval", "Judge agreement items",
      "Items both judges grade.", advanced=True, benchmark=True),
    S("eval.human_audit_items", 15, "int", "eval", "Human audit items",
      "Items in the human audit sheet.", advanced=True, benchmark=True),
)
BY_KEY: dict[str, Setting] = {s.key: s for s in SETTINGS}
FIXED: tuple[str, ...] = tuple(s.key for s in SETTINGS if s.fixed)


# ---------------------------------------------------------------- defaults and checks

def defaults(base: dict) -> dict:
    """`base` (the structured sections) with every setting's default filled in."""
    out = copy.deepcopy(base)
    for s in SETTINGS:
        if s.section:
            out.setdefault(s.section, {})[s.name] = copy.deepcopy(s.default)
        else:
            out[s.key] = copy.deepcopy(s.default)
    return out


def get(cfg: dict, key: str):
    cur = cfg
    for part in key.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def problem(s: Setting, v) -> str | None:
    """Why `v` is not a value of `s` (None: it is)."""
    if v is None:
        return None if s.null_ok else f"{s.key}: a value is needed"
    if s.kind == "bool":
        ok, want = isinstance(v, bool), "true or false"
    elif s.kind == "int":
        ok, want = isinstance(v, int) and not isinstance(v, bool) and v >= 0, "a whole number"
    elif s.kind == "float":
        ok, want = isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0, "a number"
    elif s.kind == "choice":
        ok, want = v in s.choices, "one of " + ", ".join(s.choices)
    elif s.kind == "multi":
        if isinstance(v, list) and any(x not in s.choices for x in v):
            return f"{s.key}: {', '.join(str(x) for x in v if x not in s.choices)} is not allowed; use any of " \
                   + ", ".join(s.choices)
        ok, want = isinstance(v, list), "a list of " + ", ".join(s.choices)
    else:
        ok, want = isinstance(v, str), "text"
    return None if ok else f"{s.key}: {v!r}; use {want}" + (" or null" if s.null_ok else "")


def check(cfg: dict) -> list[str]:
    """Every setting's value against its kind and choices."""
    return [p for s in SETTINGS if (p := problem(s, get(cfg, s.key)))]


def unknown(cfg: dict) -> list[str]:
    """Keys written in a settings section that are not settings (eval.models is the evaluation's model cells)."""
    out = []
    for sec in SECTIONS:
        d = cfg.get(sec)
        if isinstance(d, dict):
            out += [f"{sec}.{k}" for k in d if f"{sec}.{k}" not in BY_KEY and not (sec == "eval" and k == "models")]
    return out


def coerce(s: Setting, v):
    """A value from a form (JSON) as the setting's kind: "" is null where allowed, numbers given as text are read."""
    if isinstance(v, str) and s.kind in ("int", "float", "text", "path") and not v.strip() and s.null_ok:
        return None
    if isinstance(v, str) and s.kind in ("int", "float"):
        try:
            v = float(v.strip())
        except ValueError:
            return v
    if s.kind == "int" and isinstance(v, float) and v == int(v):
        return int(v)
    if s.kind == "float" and isinstance(v, int) and not isinstance(v, bool):
        return float(v)
    if s.kind == "multi" and isinstance(v, list):
        return [x for x in s.choices if x in v]      # in the list's order
    return v


# ---------------------------------------------------------------- the forms

def describe(benchmark: bool | None = None) -> dict:
    """The list as the web interface uses it (benchmark=False leaves out the benchmark-only settings)."""
    items = [{"key": s.key, "label": s.label, "help": s.help, "more": s.more, "kind": s.kind, "group": s.group,
              "choices": list(s.choices), "default": s.default, "null_ok": s.null_ok, "fixed": s.fixed,
              "advanced": s.advanced, "benchmark": s.benchmark, "form": s.form, "suggest": s.suggest}
             for s in SETTINGS if benchmark is None or benchmark or not s.benchmark]
    return {"groups": [{"key": k, "label": v} for k, v in GROUPS], "items": items}


# settings the new-review form asks for in its own fields, and those that go with the model choice
NEW_FORM_OWN = ("pipeline.human_mode", "pipeline.fulltext_unclear", "pipeline.max_records", "contact_email")


def new_review(mode: str, given: dict, benchmark: bool) -> dict:
    """The settings of a new run file: what the form gave, else the value suggested for the people mode, else the
    default. Returns {key: value} for every one that differs from its default (checked)."""
    out = {}
    for s in SETTINGS:
        if s.key in NEW_FORM_OWN or (s.benchmark and not benchmark) or not s.form:
            continue
        v = coerce(s, given[s.key]) if s.key in given else s.suggest.get(mode, s.default)
        err = problem(s, v)
        if err:
            raise ValueError(err)
        if v != s.default:
            out[s.key] = v
    unknown_keys = sorted(set(given) - set(BY_KEY))
    if unknown_keys:
        raise ValueError("unknown settings: " + ", ".join(unknown_keys))
    return out


# ---------------------------------------------------------------- README

def _code(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(map(str, v)) + "]"
    return str(v) if v != "" else '""'


def _values(s: Setting) -> str:
    if s.kind == "bool":
        return "`true`, `false`"
    if s.kind in ("choice",):
        return ", ".join(f"`{c}`" for c in s.choices)
    if s.kind == "multi":
        return "a list of " + ", ".join(f"`{c}`" for c in s.choices)
    word = {"int": "a whole number", "float": "a number", "text": "text", "path": "a path"}[s.kind]
    return word + (", or `null`" if s.null_ok else "")


README_START = "<!-- settings:start (generated from sragent/settings.py by `sragent settings --readme`) -->"
README_END = "<!-- settings:end -->"


def markdown() -> str:
    """The settings tables of configs/README.md, one per group."""
    out = []
    for g, title in GROUPS:
        rows = [s for s in SETTINGS if s.group == g]
        secs = sorted({s.section or "top level" for s in rows}, key=lambda x: (x != "pipeline", x))
        out += [f"**{title}** ({', '.join(f'`{x}`' if x != 'top level' else x for x in secs)})", "",
                "| Key | Default | Values | Meaning |", "|---|---|---|---|"]
        for s in rows:
            notes = (["**Fixed once the review has started.**"] if s.fixed else []) + \
                    (["Benchmark only."] if s.benchmark else [])
            text = " ".join(notes + [s.help] + ([s.more] if s.more else []))
            out.append(f"| `{s.key}` | `{_code(s.default)}` | {_values(s)} | {text.replace('|', '/')} |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def write_readme(path) -> bool:
    """Replace the generated block of configs/README.md; True when the file changed."""
    from pathlib import Path
    p = Path(path)
    text = p.read_text()
    i, j = text.find(README_START), text.find(README_END)
    if i < 0 or j < i:
        raise ValueError(f"{p} has no generated settings block ({README_START} ... {README_END})")
    new = text[:i] + README_START + "\n\n" + markdown() + "\n" + text[j:]
    if new != text:
        p.write_text(new)
    return new != text


def readme_current(path) -> bool:
    from pathlib import Path
    text = Path(path).read_text()
    i, j = text.find(README_START), text.find(README_END)
    return i >= 0 and text[i + len(README_START):j].strip() == markdown().strip()

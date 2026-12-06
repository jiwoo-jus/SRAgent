# Configs

```
configs/
  models.yaml                 the model catalog: provider and price of each model (written once)
  benchmark/                  topics WITH a known answer: to measure the agent
    emicizumab_pk/
      topic.yaml                what to review (question, criteria, records, fields)
      gemini_agentonly.yaml     a run = topic + the models it chooses + settings
      ...
  review/                     topics WITHOUT a known answer: real systematic reviews
    _template/                  copy this folder to start one (topic.yaml + run.yaml)
```

**A run file's path is its name, and its outputs follow it.** `configs/<benchmark|review>/<topic>/<run>.yaml` writes to `runs/<benchmark|review>/<topic>/<run>/`; nothing has to be written in the file for that. Any run file can be opened in the web interface or run from the command line (`sragent run --config <file>`). `sragent ui` (with or without `--config <file>`) has a **Configs** page that lists every run file, topic and the model catalog, opens a run file with one click, edits any of these files with a check on every change (it loads the run file with its includes, as `sragent run` would), and creates a new review topic or run file from a short form.

**What exists and where it stands:** `sragent runs` lists every run file with its models, people mode, records and the state of its outputs (not started / review done / evaluated / paused).

## Benchmark or review?

| | `benchmark/` | `review/` |
|---|---|---|
| Known answer (gold labels) | yes | no |
| Purpose | measure and test the agent | a real systematic review |
| `sragent eval` | yes: scores the run against the known answer | refused (nothing to score against) |
| `pipeline.max_records` (sample) | allowed: the known answers are always kept | refused (it would drop studies at random) |
| Records | `records.source: synergy` | `pubmed` or `file` |
| Run file names | `<models>_<characteristic>.yaml` (several variants per topic) | `run.yaml` (one is usual; name a second one freely) |

Evaluation is not a separate kind of run: `sragent eval` reads a finished benchmark run and writes into its folder (`eval/runs/<id>/`). The `eval:` settings can be added to the run file at any time before that.

## Run files

| Run file | Models | Records | People |
|---|---|---|---|
| `benchmark/emicizumab_pk/gemini_agentonly.yaml` | `gemini` provider (agent `gemini-3.8-flash`, judge `gemini-3.1-pro-preview`, second judge `gemma-4-31b-it`) | all | agent only (people only supply PDFs). The main results (GUIDE 11.0); `runs/.../gemini_agentonly/eval/README.md` lists its evaluations |
| `benchmark/emicizumab_pk/recommended_v3_agentonly.yaml` | the recommended models (below) | all | agent only. GUIDE 11.7 |
| `benchmark/emicizumab_pk/haiku_anchored_agentonly.yaml`, `haiku_blind_agentonly.yaml` | one low-cost model at low effort | all | agent only. The screening verifier anchored or blind (`verify_screening_blind`), `verify_screening: all` |
| `benchmark/emicizumab_pk/check31_humanloop.yaml` | one low-cost model at low effort | all | human in the loop, the person's steps made by operations: structured replies, batches, a criteria edit partway, a stop and a resume, added PDFs, stage audits |
| `benchmark/emicizumab_pk/check24_locator.yaml`, `check25_plain.yaml`, `check25_agent.yaml` | one low-cost model at low effort | all | human in the loop: the evidence locator, and Claim 2 with and without the feedback agent (both no gain, off by default) |
| `review/_template/run.yaml` | `gemini` provider | all | human in the loop; template |

Other runs are made from these when needed, e.g. the second evaluation condition (GUIDE 10.0): copy `gemini_agentonly.yaml` as `gemini_humanloop.yaml`, set `human_mode: human_in_the_loop` and drop `fulltext_unclear`. For another model, change the cells under `models:` (and `eval.models`) to names from the catalog. For your own vLLM servers, write `{provider: local, model: auto}` as `models.default.writer` (below).

## The model catalog (`models.yaml`)

| Model | Provider | Price per 1M tokens (in / out) |
|---|---|---|
| `gemini-3.8-flash` | gemini | $0.75 / $3.75 |
| `gemini-3.1-pro-preview` | gemini | $2.00 / $12.00 |
| `gemma-4-31b-it` | gemini | $0.10 / $0.30 (placeholder) |
| `claude-haiku-5-5` | anthropic | $0.10 / $0.50 up to 100K-token prompts, $0.50 / $2.50 beyond |
| `claude-sonnet-5-5` | anthropic | $2.00 / $10.00 |

The catalog holds **facts about each model**: `provider`, `pricing` (`{input_per_m, output_per_m}`, optionally `long_context: {threshold_tokens, input_per_m, output_per_m}`), optionally `base_url` and a `note`. A run file chooses models **by name**, and their provider and price are filled in from here (a catalogued model's provider is a fact: it is taken from the catalog even if a run file writes another), so a price is written in one place only (it drives the budget guard and every cost estimate). Choices (reasoning effort, `max_tokens`, `concurrency`, `api_env`, `fallbacks`) go in the run file, not here. The web interface offers every model in the catalog. To use another model, add it here. Removing a model that a run file still uses is refused by the editor. Local vLLM models need no entry.

Roles: the **writer** produces a stage's output; the **verifier** reads again what has a reason for it (a record the screener could not decide, a flagged risk-of-bias draft, an eligibility doubt raised at extraction, a synthesis statement, your feedback and the revisions it starts). A verifier with no model of its own is `models.default.writer`, not the stage's writer, so a stage written by a stronger model is still read again by another one. **judge**, **judge2** and **reviewer** are used only by `sragent eval` (`eval.models`); set **reviewer** explicitly and keep it the same across runs you compare (Claim 1 measures the materials, not the reviewer).

## Recommended models (October 2026 prices)

The rule: a cheap model for the high-volume work whose mistakes a later step catches; a stronger model for the few calls that everything else rests on; and checks by a model of another family than the writer. `benchmark/emicizumab_pk/recommended_v3_agentonly.yaml` is set up this way. "Where" is a cell under `models:` (the writer, unless it says verifier).

| Where | Model, effort | Why |
|---|---|---|
| `protocol`, `search` | `claude-sonnet-5-5`, high | one call each; the criteria and the query decide what the review can find |
| `screen` (title/abstract), `snowball` | `claude-haiku-5-5`, medium | hundreds of calls, inclusive by design; a wrong forward is caught at full text |
| `eligibility` | `claude-haiku-5-5`, high | decides inclusion (full-text screening); high effort costs a few cents more and stays ~10x cheaper than the stronger model (that model at medium effort is the upgrade if the budget allows: about $1.5 per 130 full texts) |
| `extract` | `claude-sonnet-5-5`, medium | the values the synthesis, the risk of bias and every revision rest on; the benchmark showed the largest quality gap between the two models here |
| `rob` | `claude-haiku-5-5`, medium | drafts a person confirms |
| `synthesis` | `claude-sonnet-5-5`, high | the conclusions; a handful of calls |
| `feedback` | `claude-sonnet-5-5`, medium | revisions and propagation: few calls, high stakes |
| `default.verifier` | `gpt-6.1-sol`, medium | every second reading: a third family, independent of the writer (`anthropic`) and the judge (`gemini`) |
| `eval.models.judge` | `gemini-3.1-pro-preview`, low | evaluation; another family than the writer |
| `eval.models.judge2` | `gpt-6.1-sol`, low | second judge of a third family, so judge agreement bounds family bias |
| `eval.models.reviewer` | `gemini-3.8-flash`, low | Claim 1's simulated reviewer; keep it fixed across the runs you compare |

Costs (benchmark sizes: about 300 records, 130 full texts, 26 included): a review runs for about $2, of which extraction with the stronger model is about $1. The low-cost model everywhere was $1.36; the stronger model everywhere would be about $12. A finished review's own call sizes then replace these guesses in every estimate.

## How to write a config

### Rules

1. **Three kinds of file, one job each.** `topic.yaml` only has `topic:`. The catalog `models.yaml` only has `models:` (facts about models). A run file has `include:` (its folder's `topic.yaml`), the models it chooses (`models:`, and `eval.models` for evaluation), the request settings every model shares (`llm_defaults`) and run settings.
2. **Layering.** `include:` files are loaded first, in order; keys in the including file override them. Nested sections merge key by key, so a run file writes only what it changes. Anything not written takes its default from the one list of settings, `sragent/settings.py` (tables under Keys below).
3. **Models inherit.** The model of a stage and role is `llm_defaults`, then `models.default.<role>`, then `models.<stage>.<role>`; write in a cell only what differs (a model name alone, or `{model, reasoning_effort, ...}`). A verifier with no cell of its own is `models.default.writer`. The evaluation roles are `eval.models.<role>` over `models.default.writer`. The provider and price of a cell's model come from the catalog, unless the cell writes its own.
4. **Paths.** `include`, `api_env`, `local.endpoints_file` and `models_file` are relative to the file they are written in. `cache_dir`, `pipeline.fulltext_dir` and the topic's `records.data_dir`, `records.file` and `protocol_file` are relative to the project root (run `sragent` from there). `run_dir` is derived from the run file's path; write it only to override that.
5. **Naming.** One folder per topic. Benchmark run files are `<models>_<characteristic>.yaml` (e.g. `gemini_agentonly`, `local_agentonly`); a review's run file is `run.yaml`.
6. **Settings that define a review are fixed once it has started.** The topic (question, eligibility, screening rules, records, extraction fields, risk-of-bias tool and domains) and `pipeline.human_mode`, `max_records`, `screen_sample_seed` and `fulltext_unclear` are recorded, and so are each stage's model cells (writer and verifier, model and effort) once that stage has started, in the run's `store.json` when it first saves. If any of them is edited afterwards, by the web interface, a text editor or a changed include, the run stops before any LLM call and shows what changed. Then: set them back; make a new run file for the new design (its own `runs/` folder); or accept the change on purpose with `sragent accept-config --config <run file> --reason "..."` (or Accept in the web interface). An accepted change is written to `provenance.jsonl` and shown in the report (Appendix D) and in every evaluation of the run. Budget, contact email, the models of stages not yet started, the `feedback` cells, `feedback.*` and `eval.*` (with `eval.models`) can change at any time. A run folder made by an older version of SRAgent is not read; run the review again in a new run folder.
7. **No keys in configs.** API keys live in `api_env.yaml` (project root, git-ignored) or environment variables.

### Run file (`configs/<benchmark|review>/<topic>/<run>.yaml`)

```yaml
# <Benchmark|Review> run: <topic> · <models> · <records> · <people>.
include:
  - topic.yaml                         # what to review (same folder)
llm_defaults:                          # request settings every model uses
  api_env: ../../../api_env.yaml       # the keys file in the project root (relative to this file)
  max_tokens: 16000
  concurrency: 6
models:                                # models by name; provider and price come from configs/models.yaml
  default: {writer: {model: claude-haiku-5-5, reasoning_effort: low}, verifier: gpt-6.1-sol}
  protocol: {writer: {model: claude-sonnet-5-5, reasoning_effort: high}}
  extract: {writer: {model: claude-sonnet-5-5, reasoning_effort: medium}}
  screen: {writer: {reasoning_effort: medium}}   # the default writer's model, another effort
budget:                                # USD limits of this run folder (required)
  total_usd: 5                         # one hard ceiling for every call
  stages:                              # every stage that calls a model: a number or unlimited
    protocol: unlimited
    search: unlimited
    screen: 2                          # title/abstract screening may spend at most $2
    eligibility: unlimited
    snowball: unlimited
    extract: unlimited
    rob: unlimited
    synthesis: unlimited
    feedback: unlimited
pipeline:
  human_mode: human_in_the_loop        # or agent_only
  max_records: 60                      # benchmark only; omit for all records
eval:                                  # benchmark only, for `sragent eval`
  models: {judge: {model: claude-sonnet-5-5, reasoning_effort: medium}, judge2: gemma-4-31b-it}
  budget_usd: 8.0
```

**Your own vLLM servers** (free): `models: {default: {writer: {provider: local, model: auto}}}` and `llm_defaults: {concurrency: 32}`. The servers and the roles (`writer`, `verifier`, `judge`, ...) each may serve are listed in `local_endpoints.yaml` in the project root; `sragent local-endpoints` edits that list (GUIDE section 4). Pool settings go under `local:` (below) only when they differ from the defaults.

### Topic file (`configs/<benchmark|review>/<topic>/topic.yaml`)

See `review/_template/topic.yaml` (a real review) and `benchmark/emicizumab_pk/topic.yaml` (a benchmark).

### Keys

**Structured sections (run file)**

| Key | Meaning |
|---|---|
| `include` | files loaded first (the folder's topic.yaml) |
| `budget` (required) | what `run_dir` may spend, in USD: `total_usd`, one hard ceiling, and `stages`, a limit for every stage that calls a model (`protocol`, `search`, `screen`, `eligibility`, `snowball`, `extract`, `rob`, `synthesis`, `feedback`), each a number or `unlimited`. A missing stage is an error (`retrieve` and `report` make no model calls). A call runs only when the total and its stage both have room; a job that reaches a limit stops cleanly and keeps what it finished, and run again after the limit is raised it continues (the web interface: **Raise and resume**). Spending is cumulative (usage.jsonl); the section can change at any time (Settings → Budget). Evaluations have their own `eval.budget_usd` |
| `models`, `eval.models` | the model of each stage and role, and of each evaluation role (below) |

**`models` (run file)**: the model of each stage and role. `models.default.writer` (required; `gpt-6.1-sol` unless written) is the model of every stage and role not written otherwise; `models.default.verifier` is the model of every second reading (unset: `models.default.writer`). `models.<stage>.writer` and `models.<stage>.verifier` override them for one stage. Stages: `protocol`, `search`, `screen` (title/abstract), `eligibility` (full-text screening; its verifier also settles the eligibility doubts raised at extraction), `snowball` (citation chasing, which screens the papers it finds), `extract` (its verifier reads the values a stage audit doubts), `rob`, `synthesis` (writing, and the verifier's check of each statement), and `feedback` (your feedback: locating, checking and the revisions it starts). Only `screen`, `eligibility`, `extract`, `rob`, `synthesis` and `feedback` have a verifier; the screening verifier also makes the screening audit and the extraction verifier the extraction audit (`pipeline.stage_audits`). Full-text retrieval (`retrieve`) and the report make no model calls. A cell is a model name or a mapping:

| Key | Meaning |
|---|---|
| `model` | model name from the catalog; `auto` for a single-model local server |
| `provider`, `pricing`, `base_url` | from the catalog; write them only for a model that is not in it (`provider`: `openai`, `gemini`, `anthropic` or `local`; `pricing`: `{input_per_m, output_per_m}` in USD) |
| `reasoning_effort` | `low`, `medium`, `high` (the anthropic provider also `xhigh`, `max`) or null (model default) |
| `extra_body` | extra request parameters, e.g. Qwen `chat_template_kwargs`; not passed on to a cell of another provider |
| `fallbacks` | anthropic provider only: `default` re-runs a declined request on another model (server-side refusal fallback) |
| any `llm_defaults` key | e.g. `max_tokens` for one stage |

The web interface's Settings page edits this section (a table of stages and roles). A stage's cells are fixed once that stage has started (rule 6); stages not yet started can be changed freely. A model picked in the web interface for one re-run or one piece of feedback replaces the writers of that job only (never a verifier). Every call is booked to its stage and role (`usage.jsonl`, the Activity page and each stage page); the report lists the model each stage ran with.

**Every other setting.** One list in `sragent/settings.py` gives each setting's default, values, meaning and whether it is fixed once the review has started; the defaults, the checks when a run file loads, the fixed settings of rule 6, the web interface's Settings page and New-review form, and the tables below are all made from it (`sragent settings --readme` rewrites the tables; a test checks that they match). A run file writes only what differs from the default. On the **Settings** page (Run settings) each one is a field, the advanced ones folded; a setting marked fixed is locked there once the review has started (rule 6). The New-review form starts a human-in-the-loop review with `confirm_search`, `wait_for_pdfs`, `verify_screening: pending` and `verify_rob: flagged`. A model cell can override any `llm_defaults` key for its stage and role.

<!-- settings:start (generated from sragent/settings.py by `sragent settings --readme`) -->

**People and gates** (`pipeline`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `pipeline.human_mode` | `human_in_the_loop` | `human_in_the_loop`, `agent_only` | **Fixed once the review has started.** human_in_the_loop: people approve the protocol, decide unclear records and confirm or correct the agent's work; agent_only: people only supply the full texts the agent asks for. In agent-only mode judgment actions are refused. Every human input is logged in provenance.jsonl. |
| `pipeline.fulltext_unclear` | `await` | `await`, `include`, `exclude` | **Fixed once the review has started.** await: a person decides; include: included and flagged; exclude: excluded. With human_mode agent_only it must be include or exclude: no person decides. |
| `pipeline.confirm_search` | `false` | `true`, `false` | The search runs only with a query the review team confirmed on the Search page; off: the agent's query runs. The first run that reaches the search drafts the agent's query and five alternatives with their PubMed counts and stops; on the Search page changes can be asked in plain words, any query can be counted, and one is confirmed. The next run searches with it. |
| `pipeline.wait_for_pdfs` | `false` | `true`, `false` | The first synthesis is written only once every requested full text is supplied or declared not obtainable. The run stops before the synthesis and lists what is missing (needed_pdfs.csv); `sragent run` continues when the list is settled. A synthesis that exists is never held back; later PDFs still reach it through the update engine. |

**Second readings and checks** (`pipeline`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `pipeline.verify_screening` | `off` | `off`, `pending`, `conflict`, `full_text`, `all` | Which screening decisions a second agent (the stage's verifier) reads: pending = records undecided after their full text; conflict = also those the screener's overall answer disagrees with; full_text = every full-text decision; all = also title/abstract exclusions. See Second readings of screening below. |
| `pipeline.verify_screening_blind` | `true` | `true`, `false` | The screening verifier reads the record and the criteria without the screener's answer, and the two readings are compared afterwards; off: it is shown that answer. Shown the first answer, the verifier tends to agree with it: on the benchmark the anchored reading agreed with every answer, the blind one caught a missed study and two of three full-text errors. |
| `pipeline.verify_rob` | `off` | `off`, `flagged` | Risk-of-bias drafts with a reason for a second look: off = they go to a person; flagged = the verifier settles them first and a person sees only what it cannot settle. A reason is the agent's own doubt about a domain, a low or high judgment citing no sentence, or an overall milder than a domain. With flagged, the verifier (models.rob.verifier) reads the source, the draft and the reasons; its judgments replace the draft's and the agent's are kept beside them. Drafts without a reason are optional in both cases and marked as drafts in the report. One verifier call per flagged draft. |
| `pipeline.verify_synthesis` | `true` | `true`, `false` | Every synthesis statement is checked against the data it cites. |
| `pipeline.repair_synthesis` | `true` | `true`, `false` | One repair round: a statement the check found an error in (not only notes) is fixed against what the data show, checked again, and retired if still unsupported; an error still found goes to Needs you. |
| `pipeline.stage_audits` | `[]` | a list of `screen`, `extract` | After these stages the verifier looks across their outputs for the ones that look wrong together (screen: exclusions that may be eligible; extract: values unlike the others), and reads each suspect again. screen: the agent's title/abstract exclusions in batches; each suspect gets the independent second reading of screening, and a disagreement sends the record to its full text. extract: the values of each item across the studies (rows by outcome group); each suspect is read against its paper, a value the paper reports is recorded as checked, one it does not is a flag for you. No value is changed. Records and extractions are audited again only when they changed. Off by default: measure it on a benchmark first. |
| `pipeline.evidence_locator` | `false` | `true`, `false` | The extractor may look up sentences anywhere in the paper (find_sentences, read_section) before it answers, so a value is cited where the model found it. Each look-up is one more call. Only the anthropic provider calls tools; other providers extract as before. Off: on the benchmark it did not raise the share of values supported by their sentences. |
| `pipeline.validate_terms` | `true` | `true`, `false` | Drug and disease terms are looked up in RxNorm, PubChem, ChEMBL and MONDO; the result is a marker beside the value. |

**Screening** (`pipeline`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `pipeline.reassess_excluded` | `all` | `all`, `needed` | all: every excluded record is read again, so each has an answer on every criterion; needed: only those an answer on the changed criterion could bring back. With needed, the others stay excluded and show "Not assessed" on that criterion until a later change makes the answer matter. Edit criteria on the protocol card lets you choose for one change, with both costs shown. Records excluded by a screening rule are never read again. |
| `pipeline.batch_stages` | `[]` | a list of `screen`, `eligibility` | These stages' writer calls go through the provider's batch API at half price; the answers usually arrive within the hour, at most 24 hours. The anthropic and openai providers send batches, gemini with the google-genai package installed; another model makes normal calls, and the log says why. 1,000 requests per batch, written to the review before the next is sent; a job stopped while waiting collects its batch next time without paying twice. Only as many requests as the budget has room for are sent; one with no usable answer is asked normally. Verifier calls are normal calls. |
| `pipeline.max_records` | `null` | a whole number, or `null` | **Fixed once the review has started.** Benchmark only. Screen a sample of this many records; every known answer is kept. Empty: all records. |
| `pipeline.screen_sample_seed` | `13` | a whole number | **Fixed once the review has started.** Benchmark only. The seed of that sample. |
| `pipeline.fulltext_screen_chars` | `15000` | a whole number | How much of a paper the full-text screener reads (abstract, results, tables and methods first). A small value makes it answer "not reported" for data later in the text; 60000 reads most papers whole. |

**Full texts** (`pipeline`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `pipeline.fulltext` | `true` | `true`, `false` | Open-access full texts are fetched from Europe PMC. |
| `pipeline.open_access_lookup` | `true` | `true`, `false` | Unpaywall and OpenAlex are asked for legal open-access copies (Unpaywall needs the contact email). |
| `pipeline.keep_fetched_files` | `true` | `true`, `false` | What the agent fetched is kept in fulltext/auto/ beside your PDFs: the parsed text and, for articles with a PMC id, the PDF. `sragent fetch-files` does it for an existing review. |
| `pipeline.fulltext_dir` | `null` | a path, or `null` | Where supplied PDFs are read from, from the project root. Empty: <run folder>/fulltext. |
| `pipeline.pdf_parser` | `auto` | `auto`, `azure_cu`, `pdftotext` | auto: Azure Content Understanding when it is configured, else pdftotext; a scan without a text layer is read by local text recognition. |
| `pipeline.azure_cu_analyzer` | `prebuilt-documentSearch` | text | prebuilt-documentSearch, or prebuilt-layout (cheaper, no figure descriptions). |
| `pipeline.vision_pages` | `false` | `true`, `false` | Without Azure, table and figure pages are transcribed by a multimodal writer model; this only adds to a PDF that already has text. |
| `pipeline.vision_max_pages` | `6` | a whole number | The most pages of one paper transcribed that way. |
| `pipeline.context_chars` | `60000` | a whole number | How much of a paper one extraction or risk-of-bias call reads; longer papers are read in parts. |
| `pipeline.max_stored_chars` | `400000` | a whole number | How much of a full text is stored; prompts select from it. |

**Stages** (`pipeline`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `pipeline.citation_chasing` | `true` | `true`, `false` | The papers each included study cites and the papers citing it are found (OpenAlex, else NCBI) and screened like any record. Papers already in the review, published after the search end date, or not mentioning an intervention term are dropped first. No model calls of its own, but the screenings cost: about 6 new candidates per included study on the benchmark. Off: the report leaves citation searching out of its methods and flow diagram. |
| `pipeline.citation_chasing_rounds` | `1` | a whole number | How many times citation chasing is repeated on what it found. |
| `pipeline.citation_chasing_max_citing` | `400` | a whole number | The most citing papers looked at for one included study. |
| `pipeline.skip_stages` | `[]` | a list of `search`, `retrieve`, `eligibility`, `snowball`, `extract`, `rob`, `synthesis` | These stages are left out entirely; protocol, title/abstract screening and the report cannot be. |

**Out-of-date outputs** (`update_policy`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `update_policy.screen` | `auto` | `auto`, `propose`, `manual` | auto = brought up to date and applied; propose = brought up to date and offered in Needs you to accept or reject; manual = only listed, a person decides. Outputs a person decided, confirmed or edited are never overwritten, whatever the policy. |
| `update_policy.extraction` | `auto` | `auto`, `propose`, `manual` | auto = brought up to date and applied; propose = brought up to date and offered in Needs you to accept or reject; manual = only listed, a person decides. |
| `update_policy.rob` | `auto` | `auto`, `propose`, `manual` | auto = brought up to date and applied; propose = brought up to date and offered in Needs you to accept or reject; manual = only listed, a person decides. |
| `update_policy.synthesis` | `auto` | `auto`, `propose`, `manual` | auto = brought up to date and applied; propose = brought up to date and offered in Needs you to accept or reject; manual = only listed, a person decides. propose keeps every change to the conclusions under your approval. |

**Feedback** (`feedback`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `feedback.verify_feedback` | `true` | `true`, `false` | Your feedback is checked against the evidence before it changes anything. |
| `feedback.propagate` | `true` | `true`, `false` | The outputs that depend on what the feedback changed are revised too; off: only the output it names. |
| `feedback.auto_accept` | `false` | `true`, `false` | The agent's proposals are applied without asking you to accept them. |
| `feedback.agent` | `false` | `true`, `false` | Checking your feedback, the agent may read any study's paper (find_sentences, read_section), any output and what depends on it before it answers; what it read is kept with the proposal. Each read is one more call. Only the anthropic provider calls tools. Off: on the benchmark it changed no outcome of the feedback cases. |
| `feedback.post_check` | `true` | `true`, `false` | Every revised output is checked again, with a repair round. |
| `feedback.max_repair_rounds` | `1` | a whole number | Repair rounds after that check. |
| `feedback.global_audit` | `true` | `true`, `false` | After revisions that reach other outputs, the whole review is audited for contradictions. |

**Model requests** (`llm_defaults`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `llm_defaults.concurrency` | `4` | a whole number | Model requests this process sends in parallel. |
| `llm_defaults.max_tokens` | `8192` | a whole number | The most tokens a model may write in one reply. |
| `llm_defaults.temperature` | `0.0` | a number | Sampling temperature. |
| `llm_defaults.timeout` | `600` | a number | Seconds before a request is given up and tried again. |
| `llm_defaults.max_retries` | `4` | a whole number | Retries of a failed request. |
| `llm_defaults.json_mode` | `true` | `true`, `false` | Replies are asked for as JSON. On the anthropic, openai and gemini providers the prompts that run once per record or study (screening and its verifier, extraction, risk of bias and its verifier, the statement check) also ask for their exact reply shape (sragent/schemas.py; openai and gemini: a strict json_schema), so those replies are valid by construction; about 500 more input tokens a call (about 2,300 for extraction). A shape the API refuses is asked in plain JSON mode from then on. Local servers keep plain JSON mode. |
| `llm_defaults.api_env` | `api_env.yaml` | a path, or `null` | The file with the API keys, relative to the file it is written in. Empty: the keys come from environment variables only. |

**Files and services** (top level)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `contact_email` | `""` | text | Sent to NCBI, Unpaywall and OpenAlex; Unpaywall needs it to find open-access full texts. It may be written in api_env.yaml (kept out of git) instead. |
| `ncbi_api_key` | `""` | text | Optional: a higher PubMed rate limit. |
| `cache_dir` | `.cache` | a path | Model and web answers cached for all runs, from the project root. |
| `models_file` | `configs/models.yaml` | a path | The provider and price of each model, relative to the file it is written in. |
| `run_dir` | `null` | a path, or `null` | Derived from the run file's path (runs/<its path under configs/>); write it only to override that. |

**Local servers** (`local`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `local.endpoints_file` | `local_endpoints.yaml` | a path | The live list of your vLLM servers and the roles each may serve, relative to the file it is written in. |
| `local.poll_interval` | `2` | a number | Seconds between checks of the list. |
| `local.retry_interval` | `5` | a number | Seconds before a failed server is tried again. |
| `local.probe_timeout` | `5` | a number | Seconds a server has to answer a probe. |
| `local.wait_timeout` | `null` | a number, or `null` | Seconds to wait for an updated or recovered server. Empty: until cancelled. |

**Evaluation** (`eval`)

| Key | Default | Values | Meaning |
|---|---|---|---|
| `eval.budget_usd` | `8.0` | a number | Benchmark only. US dollars one evaluation run may spend (each has its own usage.jsonl). |
| `eval.seed` | `2026` | a whole number | Benchmark only. Seed of the evaluation's samples. |
| `eval.grounding_max_studies` | `15` | a whole number, or `null` | Benchmark only. Empty: every supplied study. |
| `eval.claim1_sets` | `2` | a whole number | Benchmark only. Material sets of Claim 1. |
| `eval.claim1_repeats` | `1` | a whole number | Benchmark only. Repeats of each set. |
| `eval.claim1_source_chars` | `5000` | a whole number | Benchmark only. Characters of each study's source text. |
| `eval.claim1_total_chars` | `450000` | a whole number | Benchmark only. Cap on the whole materials bundle (about 115k tokens); the per-study cap shrinks for both conditions until it fits. |
| `eval.claim1_genuine_checks` | `5` | a whole number | Benchmark only. Flags of the simulated reviewer checked for being genuine. |
| `eval.claim2_cases_per_type` | `1` | a whole number | Benchmark only. Planted errors of each type. |
| `eval.claim2_repeats` | `1` | a whole number | Benchmark only. Repeats of each case. |
| `eval.claim2_build_attempts` | `3` | a whole number | Benchmark only. Attempts to build each case. |
| `eval.judge_agreement_items` | `25` | a whole number | Benchmark only. Items both judges grade. |
| `eval.human_audit_items` | `15` | a whole number | Benchmark only. Items in the human audit sheet. |

<!-- settings:end -->

**Second readings of screening (`verify_screening`).** Each level reads what the one before it reads, and more. One verifier call per record read; the Verify button on the Full-text screening page follows the level and shows the count and cost first.

| Level | The verifier reads | Typical share of full-text decisions |
|---|---|---|
| `off` | nothing | 0 |
| `pending` | full-text decisions the screener could not make (undecided) | the undecided ones |
| `conflict` | also full-text decisions the screener's overall answer disagrees with: its criterion answers give include and it answered exclude or uncertain, or the reverse | about 1 in 6 (aspirin review: 91 of 527) |
| `full_text` | also every other full-text include and exclude | all |
| `all` | also every title/abstract exclusion by the agent | all, plus title/abstract exclusions |

When the two agents agree, the decision stands. When the verifier decides a record the screener left undecided, its decision stands ("included (verifier)"). When they disagree on a decision, the record becomes undecided and goes to you with both readings (agent-only: `fulltext_unclear` applies, flagged); a disputed title/abstract exclusion is forwarded to the full text. A decision you made is never read again.

**`topic` (topic file)**

| Key | Meaning |
|---|---|
| `key` | short id |
| `question` | the review question |
| `seed_eligibility` | eligibility text; the planner turns it into atomic criteria (editable in `runs/<name>/protocol.yaml`) |
| `screening_rules` | deterministic exclusions before any LLM call: `empty_record`, `conference_abstract`, `erratum`, `editorial`, `review`, `off_topic_no_abstract` (default: all except `review`) |
| `records.source` | `synergy` = benchmark with known answers (with `synergy_key`, `data_dir`); `pubmed` (with `pubmed_retmax`, `maxdate`) or `file` (with `file`, a JSONL path) = real review |
| `records.maxdate` | search end date, also used for citation chasing |
| `extraction_fields` | `{name, description, kind}`; `kind: drug` or `disease` turns on database term checks. `kind: rows` with `columns` extracts one row per result for a quantitative synthesis (below) |
| `rob_tool_name`, `rob_domains` | optional: the risk-of-bias tool and its domains `{name, description}` (each description the question the assessor answers). Without `rob_domains` the agent drafts them with the protocol, the tool named in `rob_tool_name` if any, and the team approves or changes them on the Protocol page; written here, they are the review's and fixed like the rest of the topic. The tool name is a label for the report; the agent judges the domains |
| `protocol_file` | optional fixed protocol YAML instead of LLM planning |

**Rows items (`kind: rows`), for a meta-analysis.** An ordinary item is one short text per study. A rows item is a table: one row per result (outcome × comparison × dose × time point), each row with its own cited sentences.

```yaml
- name: outcome_data
  kind: rows
  description: "One row per result that compares aspirin with a control."
  columns:
    outcome_family: [sFlt-1, PlGF, invasion, other]     # a list: one of these values
    n_aspirin: number                                   # a number, copied as the paper writes it
    mean_aspirin: number
    dispersion_type: [SD, SEM, 95% CI, not stated]
    challenge: {type: text, description: "none, hypoxia, H2O2 ... as written"}
    source: [text, table, figure]
```

The model copies numbers exactly as written and computes nothing (no SEM to SD, no values read off a figure: a result shown only in a figure is a row with source `figure` and no numbers). Every number is checked against the row's cited sentences; one found nowhere in the paper is shown beside the row, and a value that is not on a column's list is kept and marked. The item's value is a short summary ("8 rows: sFlt-1 ×3, invasion ×5"). The study page shows the rows as a table, and **Edit values** edits them as one JSON object per line. Every row of every included study goes to `meta_rows.csv` (Data extraction page → *Rows for the meta-analysis (CSV)*, `sragent op extract.export_rows --config C`, and with every report) for the analysis, for example in R with metafor. Columns are written in the topic file; the data-items card keeps them as they are.

**Pooling (`topic.meta_analysis`).** The statistics are general code (`sragent/meta.py`); a review only says, in its topic file, which rows item to pool, which rows count, how to group them and which columns hold what:

```yaml
meta_analysis:
  field: outcome_data
  include: {comparison_type: [aspirin vs control]}     # rows used
  group_by: [outcome_family, model_tier, readout]      # one pooled estimate per combination
  min_studies: 3
  classify:                             # a group_by dimension the rows do not hold, derived by rules
    - set: readout                      # "what was measured": blood and expression are not one quantity
      column: analyte_name              # the text the patterns are matched against (any case)
      also: [measure_level, model]      # more columns added to that text (the sample counts)
      rules: [{label: release / circulating level, pattern: 'serum|plasma|medium|secret'}, ...]
      otherwise: {column: measure_level, map: {protein: protein level}}
  columns:
    treated: {n: n_aspirin, value: value_aspirin, spread: dispersion_aspirin, upper: dispersion_aspirin_upper}
    control: {n: n_control, value: value_control, spread: dispersion_control, upper: dispersion_control_upper}
    value_type: value_type          # mean, geometric mean -> ratio of means; number of events, percent -> risk ratio
    spread_type: dispersion_type    # SD, SEM, 95% CI
    normalised: {column: measure_basis, value: normalised to control}
    change: {column: measure_basis, value: change from baseline}   # change scores are left out: a ratio of two changes means nothing
    binary_only_if: {column: unit_of_n, values: [participants]}   # elsewhere a percentage is a mean (% apoptotic cells)
    risk_of_bias_high: high         # the overall rating left out in a sensitivity analysis
```

`sragent op synthesis.meta_analysis --config C` (no model calls) writes `<run folder>/meta/`: `summary.md` (the pooled table), `effects.csv` (one line per study and group), `results.json` and a forest plot per pooled group. Effects are log ratios, treated over control; several rows of one study in a group are averaged into one effect; pooling is random effects with the Hartung-Knapp interval, I² and a prediction interval; the sensitivity columns leave out values estimated from figures and studies at high risk of bias (by `columns.risk_of_bias_high`, which summary.md, the statements and their check state in words); rows that cannot be used are counted by reason. The section is not a fixed setting: it can change without an accept. Grouping is what keeps unlike things apart: a concentration in maternal serum, the same protein inside a trophoblast and its transcript are three quantities, and nothing is pooled across a `group_by` dimension. `classify` adds a dimension the extracted rows do not hold, read from the wording of a measurement (and of the sample, through `also`), so "what was measured" can group the analysis without the extraction model having to label it. Optional keys: `refine` (finer groups from a text column by rules, first match wins: `{when: {outcome_family: clinical outcome}, column: analyte_name, set: outcome_family, rules: [{label: preeclampsia, pattern: 'pre-?eclampsia'}], otherwise: other}` gives groups like `clinical outcome: preeclampsia`), `refine` with `replace: true` (and usually no `when`) gives the label itself as the value: a row moves to a group of its own, whatever it was extracted under (a ratio of two analytes, `sFlt-1/PlGF ratio`, is not the level of either). `same_study` (lists of papers that report one trial: in a group only one counts; two studies with the same effect are listed as possible duplicates), `columns.direction` (the column counted for groups that are not pooled). `exclude` (rows left out by a rule on a text column, counted by its label: `[{column: model, pattern: '\\b(mouse|mice|rats?)\\b', label: animal model}]`). `columns.risk_of_bias_high` is an overall rating, or `{judgment: high, domains: [...]}` when only some domains are about bias (others, such as dose or model relevance, say how well a study applies). A median with its quartiles or range is converted to a mean and SD (Wan et al. 2014) and marked. In the web interface, the Synthesis page shows the pooled table (click a row for its forest plot; **Compute again** needs no model) and the Data extraction page has **Read figures** (with the cost first) and a selectable **Extract** for studies not extracted yet. With a plan, the synthesis is written per pooled group from its pooled result and that group's rows, plus one call for what was not pooled, and the report carries the pooled table and the forest plots. `columns.change` names the rows that report a change from baseline: they are left out of a ratio of means (a ratio of two changes means nothing) and counted by that reason. When an extracted value, a risk-of-bias rating or the included studies change, the statements of a pooled group follow the analysis by rule, without a model call: one that quotes the pooled estimate is rewritten from the new result, one that does not keeps its words and rests on the new result (both are checked again, and one the check finds an error in is repaired), and one whose group is no longer pooled is flagged for you. After a change of the plan, `sragent op synthesis.refresh_pooled --config C` does the same for every statement whose group still exists (free); statements of groups no longer pooled are flagged, and a pooled group without a statement gets one written by rule from its pooled result (none of these is checked yet).

**The report for readers (`report_plan.yaml`).** The standard report (`report_evidence.html`) lists everything for verification. A report for readers is planned: a file `report_plan.yaml` beside the run file gives the title, the key messages, the concept map (how extracted results are grouped for figures), the settings, the dose scales and the sections, each made of paragraphs, lists, figures and tables. `sragent op report.manuscript --config C` renders it as `<run folder>/manuscript.html` with each figure also in `manuscript_figures/`; `sragent op report.inventory --config C` lists what the data can show (studies per model and concept, the pooled groups, the figure types). Neither makes a model call.

Figure types: `prisma`, `forest`, `direction_plot`, `evidence_map`, `dose_plot`, `rob_summary`, `mechanism_map`, `pathway` (a signalling cascade whose nodes the plan declares and whose evidence the system fills in; `flow: down` for a deep chain, `settings: [a, b]` for one evidence line per setting). Table types: `pooled` (one column per grouping dimension, so what was pooled with what is readable), `concepts` (one line per molecule **and setting**, with the doses used, one summarising direction and the per-study counts), `modulation` (what kind of change each molecule shows in each setting: expression, activation, activity, release or function), `dose_check` (whether each study's dose is the dose a patient receives), or columns and rows written in the plan.

Keeping unlike evidence apart is the plan's job too:

```yaml
settings:                                 # nothing is counted or pooled across these
  # `given` is where the drug was given: a dose written per day was given to the patient, a concentration was added
  # in vitro. Tissue from a treated patient is in-vivo evidence; her serum dosed in a tube is in-vitro evidence.
  - {key: cells, label: Aspirin added in vitro, short: cells, given: in vitro, tiers: [cell line, primary cells, explant or tissue, pregnant women]}
  - {key: exvivo, label: Tissue from treated women, short: ex vivo, given: in vivo, tiers: [cell line, primary cells, explant or tissue]}
  - {key: women, label: Pregnant women, short: women, given: in vivo, tiers: [pregnant women]}
group_labels: {outcome_family: Outcome, model_tier: Model, readout: What was measured}
concepts:                                 # every row of a figure or table reads at one level
  column: analyte_name
  tier_column: model_tier
  domains: [{key: angio, label: Angiogenic balance}, {key: function, label: Cellular function}]
  items:
    - {name: sFlt-1, domain: angio, pattern: 'sflt|flt-?1', leads_to: [tube formation]}   # the function it ends in
    - {name: tube formation, domain: function, pattern: 'tube|angiogen', short: tube formation}
dose:                                     # the concentration the cells were given
  value: aspirin_dose
  unit: aspirin_dose_unit
  unit_label: µM
  factors: {uM: 1, mM: 1000, "ug/mL": 5.55}
  band: [10, 100]                         # what the patient reaches, for the figure and the dose check
  clinical: {unit_label: mg/day, factors: {mg/day: 1}, band: [75, 150]}    # the dose the patient took
```

A figure or table covers one setting with `setting: <key>` (or its own `tiers:`). Rows are grouped by domain in the order the domains are declared, so a domain is never split into two blocks; a molecule with `leads_to` is labelled "name → function", which is the plan's reading of its own cascades, and a `leads_to` naming nothing is an error. The readout classes are the ones the pooling groups by (`topic.meta_analysis.classify`): one definition, so a table line and a pooled estimate always mean the same quantity.

Numbers the system can compute are written as tokens: `{{pool:<group>|<measure>}}` (a group name may leave out dimensions where what is left names one group, and is an error where it names two), `{{n:included}}` (also `{{n:search_date}}`, `{{n:screened}}`, `{{n:assessed}}`, `{{n:human_decisions}}`, `{{n:high_risk}}`, `{{n:studies:<setting>}}`, `{{n:rows_left_out:<reason>}}`), `{{dir:<item>|<direction>|<setting>}}` (how many studies of that setting report it), `{{dose:<setting>|<scale>|<verdict>}}` (how many studies used the dose a patient receives). Citations are `[@<study id>]`, references to figures and tables `{fig:<id>}` and `{tab:<id>}`. The renderer refuses a plan whose citations are not included studies, whose pooled groups do not exist or are ambiguous, or whose settings and concepts are not declared. What the report states and how it is rendered: `docs/pipeline.md` (3.10); the planning stage still to build: `docs/roadmap.md`.

**Results shown only in a figure.** `sragent op extract.read_figures --config C` (optionally `--args '{"rids": [...]}'`) shows the PDF page of each such figure to the extraction model and fills the row's empty columns with what it reads from the plot. These are estimates, not reported numbers: each column filled this way is marked (≈ on the study page, `estimated_from_figure` in the CSV), so an analysis can leave them out. A reported number or a value you entered is never replaced. A study whose text came without a PDF is skipped; add `<id>.pdf` to the full-text folder to read its figures. `sragent op extract.studies --config C --args '{"rids": [...]}'` extracts chosen included studies only (a pilot).

# SRAgent

SRAgent is a human-in-the-loop agent for systematic reviews. Given a review question and a set of literature records, it screens studies, extracts data, assesses study quality, pools the extracted results by code where they can be pooled, and writes a cited synthesis. Every claim links back to the sentences in the source paper that support it, and every output is a versioned node in a dependency graph, so feedback on one output is checked against the evidence and carried to every output that depends on it.

This is a research prototype. Decisions, quality assessments and synthesis statements are drafts for a human reviewer.

The full documentation (data, workflow, inputs and outputs, evaluation design and results) is in **[GUIDE.md](GUIDE.md)**; how the pipeline works, stage by stage, is in **[docs/pipeline.md](docs/pipeline.md)**.

## Pipeline

| Step         | What it does                                                                                                                  | Output                              |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------- | ----------------------------------- |
| `protocol`   | Turns the question and seed eligibility text into an editable protocol (PICO and atomic criteria)                             | `protocol.yaml`                     |
| `search`     | Loads records from SYNERGY, PubMed (the agent's query, or the one the team confirmed in the interface), or a JSONL file; removes duplicates | `rec:<rid>` nodes                   |
| `screen`     | Judges each criterion with cited sentences, derives a decision by rule; final inclusion only after a full-text review         | `screen:<rid>`                      |
| `retrieve`   | Gets full text from your files, Europe PMC, or a legal open-access copy; scanned PDFs are read by local text recognition (no model calls) | `ft:<rid>`                          |
| `eligibility`| Screens each retrieved record on its full text, and reads PDFs you add for forwarded studies; undecided ones wait for a person | `elig:<rid>`                        |
| `snowball`   | Follows references and citations of the included studies                                                                      | new `rec:<rid>` nodes               |
| `extract`    | Extracts configured fields with source sentences (a rows item gives one row per result, for pooling); checks drug and disease terms against RxNorm, PubChem, ChEMBL, and MONDO | `ext:<rid>`, `meta_rows.csv`        |
| `rob`        | Drafts quality judgments per domain with evidence                                                                             | `rob:<rid>`                         |
| `synthesis`  | Pools the rows by code under the topic's pooling plan (random effects, forest plots), then writes cited statements (one per pooled group, plus what was not pooled) and checks each against the data it was written from | `meta/`, `syn:<id>`                 |
| `report`     | Builds the final report and an evidence view; with a `report_plan.yaml`, also a report for readers | `report.md`, `report_evidence.html`, `manuscript.html` |

The list of stages is `sragent/stagespec.py`. Code for each step is in `sragent/stages/`. `sragent/pipeline.py` runs them in order, and each step resumes where it stopped. Results are stored in `store.json` (`sragent/store.py`). Optional checks: stage audits after screening and extraction (`pipeline.stage_audits`, off by default) look across a stage's outputs and send each suspect to a second reading.

## Configs: benchmark or real review

```
configs/models.yaml   the model catalog: provider and price of each model (the gemini, anthropic and openai providers), written once
configs/benchmark/    topics WITH a known answer: measure the agent (sragent eval works)
configs/review/       topics WITHOUT a known answer: real reviews (copy review/_template/)
```

A run file's path is its name: `configs/<kind>/<topic>/<run>.yaml` writes to `runs/<kind>/<topic>/<run>/`. It chooses its models by name (the agent, the evaluation judges, and optionally a model per stage); their provider and price come from the catalog. `sragent runs` lists every run file and the state of its outputs.

The benchmark topic is the pharmacokinetics of emicizumab in humans, with the known answer of the SYNERGY review `Donners_2021` (15 included studies). Known answers are kept out of the agent's store.

| Run file | Models · records · people |
|---|---|
| `benchmark/emicizumab_pk/gemini_agentonly.yaml` | `gemini` provider · all · agent only (the main results) |
| `benchmark/emicizumab_pk/check31_humanloop.yaml` | one low-cost model · all · human in the loop (the end-to-end check of the latest changes) |
| `review/_template/run.yaml` | `gemini` provider · all · human in the loop (template) |

Details and how to write a config: `configs/README.md`; every setting with its default and meaning is in its **Keys** tables, generated from one list (`sragent/settings.py`). The settings that shape a review most: `budget` (a total and a limit per stage), `human_mode`, `fulltext_unclear`, `verify_screening` (`off` < `pending` < `conflict` < `full_text` < `all`: which screening decisions a second agent reads), `verify_rob`, `reassess_excluded`, `confirm_search`, `wait_for_pdfs`, `citation_chasing`, `stage_audits`, `batch_stages` and `skip_stages`. Each can be changed in the web interface (Settings → Run settings; a setting fixed once the review has started is locked there).

## Setup

```
conda env create --prefix "$PWD/.conda" --file environment.yml
conda activate "$PWD/.conda"
python -m pip install -e ".[dev]"
cp api_env.example.yaml api_env.yaml
```

Fill in `api_env.yaml` (or set `OPENAI_API_KEY`, `GEMINI_API_KEY` or `ANTHROPIC_API_KEY`) and choose models by name in the run file (`configs/models.yaml` lists them with their prices). Requires Python 3.10 or newer. Optional: `pip install -e ".[gemini-batch]"` (the google-genai package) for batches with the gemini provider, and poppler (`pdftoppm`, `pdftotext`) with `tesseract` for reading scanned PDFs. Run commands from the project root so relative paths resolve.

## Run

The web interface has an **Overview** (the one next step, the counts and every stage with its status), one **page per stage** (the same layout on each: status, models and spend, a toolbar to run, re-run, clear, verify or audit the stage, what waits for you, its inputs, and every output with what you can do to it; anything that reaches other outputs is previewed first, with its cost), **Needs you** (everything waiting for a person, by stage), **Settings** (the model and effort per stage and role, the budget, and every run setting), **Studies**, **Activity** and the **Report** (with *For readers* when the review has a report plan). In a human-in-the-loop review the stage pages are where the review is decided with the agent: the protocol (ask the agent for a change in plain words, or edit criteria and name their groups in place; the risk-of-bias tool and domains the agent drafted with it, approved and changed on the same card), the search strategy (the agent's query and five alternatives with their PubMed hit counts, changes asked in plain words, one confirmed), eligibility decisions, risk-of-bias drafts, the agent's answers to your feedback, the full texts to supply (the synthesis can wait for them), and the data items and quality domains, changeable at any stage (new items are extracted for every included study). A job that reaches a budget limit stops cleanly and offers **Raise and resume**. Its **Configs** page lists every run file (click one to open it), edits any config with a check on every change, and sets up a new review from a short form (question, eligibility, records, extraction items, people, model, budget; risk of bias and the run settings are optional, under Advanced):

```
sragent ui                                                     # Configs page: open a run file or create one
sragent ui --config configs/review/<your_topic>/run.yaml       # or open one run file directly
```

On a remote machine add `--no-browser --port <free port>` and forward that port (GUIDE.md section 7.1). Settings that define a review (topic, people mode, sampling, and each stage's model once that stage has started) are fixed after the start; an edit pauses the run until it is set back or accepted with `sragent accept-config` (configs/README.md, rule 6).

From the command line (the benchmark):

```
sragent run --config configs/benchmark/emicizumab_pk/gemini_agentonly.yaml --plan-only
# edit runs/benchmark/emicizumab_pk/gemini_agentonly/protocol.yaml if needed
sragent run --config configs/benchmark/emicizumab_pk/gemini_agentonly.yaml
sragent status --config configs/benchmark/emicizumab_pk/gemini_agentonly.yaml
sragent eval --config configs/benchmark/emicizumab_pk/gemini_agentonly.yaml --suite all     # benchmark topics only
```

Use `--until STAGE` to stop early. Every change to a review is an operation: `sragent op --list` shows them, `sragent op NAME --config C --args JSON` runs one. Other commands: `runs` (every run file and its state), `accept-config` (continue a review whose fixed settings were edited; recorded), `rescreen` (re-derive decisions after editing the protocol, no LLM calls), `pdfs` (list the PDFs wanted and the files added; added files are read at full-text screening), `sync`, `feedback`, `rerun`, `propagate`, `accept`, `reject`, `revalidate-terms`, `verify-screening`, `verify-rob`, `reassess-rob` (second readings and redrafts for a review made before a setting changed), `settings --readme` (rewrite the key tables of configs/README.md), `fetch-files` (keep the agent-fetched full texts as files), `eval-audit`, `eval-summary` (one comparable results row per evaluation run, `docs/RESULTS.md`), `local-endpoints`, and `data --synergy KEY`. See GUIDE.md section 7.

Outputs go to the run's folder under `runs/`: `protocol.yaml`, `store.json` and `store_changelog.jsonl` (decisions, evidence, history), `report.md` and `report_evidence.html` (a large report keeps the main text in that file and puts Appendix A and C on pages in `report_parts/`), `meta/` (the pooled analysis: `summary.md`, `effects.csv`, `results.json`, a forest plot per pooled group) and `meta_rows.csv` (every extracted result row, for R), `manuscript.html` (the report for readers, when there is a report plan), `usage.jsonl` and `cost.json` (API usage and cost; every call names its stage, role and prompt template), `budget_stop.json` (the limit a stopped job reached), `fulltext/needed_pdfs.csv` (papers whose full-text review is blocked; put `<rid>.pdf` in `fulltext/`), and `fulltext/auto/` (the texts, and PDFs where the source allows, that the agent fetched itself). Caches are in `.cache/`. Outputs, caches, and credentials are ignored by Git.

## Local models

The same pipeline runs on your own vLLM servers.

```
sragent local-endpoints --config configs/benchmark/emicizumab_pk/gemini_agentonly.yaml --probe
```

`local-endpoints` takes any run file. To run on local servers, copy a run file and write `models: {default: {writer: {provider: local, model: auto}}}` and `llm_defaults: {concurrency: <servers x slots>}` in it; for Qwen3 add `extra_body: {chat_template_kwargs: {enable_thinking: false}}` to that cell. A cell on an API model (`models.<stage>.<role>`) does not inherit these local-only options.

`local-endpoints` only registers servers that are already running and does not start vLLM. Use `--urls` instead of `--nodes` for a server you reach through your own tunnel. Rerun it with the full new list at any time and active runs pick it up. `local_endpoints.yaml` in the project root is the server list; it also shows how to give nodes to roles (`--roles`, `--add`). See GUIDE.md section 4 for the settings.

## Tests

```
python -m pytest -q tests/
```

Tests run offline (network access is blocked) and use no API credits. `tests/test_golden.py` freezes what the review looks like after each of 13 scenarios (the whole pipeline, feedback with and without propagation, a person's decisions, protocol edits, re-runs, an added PDF, agent-only) in `tests/golden/*.json`, as decisions, outputs and change sets rather than store internals; `tests/test_operations.py` does the same for every operation (`tests/golden/ops/`), and `tests/golden/prompts.json` holds a fingerprint of each prompt version (a changed prompt needs a new version). After an intended change of behaviour, rewrite them with `SRAGENT_UPDATE_GOLDEN=1 python -m pytest -q tests/test_golden.py` and review the diff of `tests/golden/` before committing it.

## Repository layout

```
sragent/    pipeline, stages, sources, feedback, evaluation, web interface, LLM and local-model clients
configs/    the model catalog, benchmark and review topics with their run files (see configs/README.md)
data/       bundled SYNERGY records for the example
docs/       how the pipeline works (pipeline.md), screenshots of the web interface, the results log (RESULTS.md) and what is left to do (roadmap.md)
tests/      offline tests
```

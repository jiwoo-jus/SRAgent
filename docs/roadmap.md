# What is left

The work not done yet, in the order planned (2026-12-06). How the pipeline works now is in
[pipeline.md](pipeline.md). Paid steps show their cost before they run.

## 1. Code structure (no model calls)

- Split the long functions: `stages/report.py: report_html` into one function per section, and
  `todos.py: build` into one function per kind of item. Replace the if-chain routing of `ui/server.py`
  (`make_handler`) with a table of paths and handlers.
- Split `ui/static/js/app.js` by page (protocol and search cards, eligibility and risk-of-bias tables, study page,
  configs). Split `tests/test_offline.py` by area.
- Let the Needs-you and stage-page cards send operations directly, so the to-do answer layer
  (`/api/resolve`, `todos.to_operation`) goes.
- Let feedback that flips an eligibility decision hand the consequences to the update engine (retire, reactivate,
  take into the synthesis) instead of doing them itself (`feedback._propagate`, `_include_study`). This can change
  Claim 2, so it is followed by the evaluation in section 2.

## 2. Evaluation on the current code (paid)

- Run `sragent eval --suite all` on the benchmark at development sizes (about $10 at the October prices), then at
  paper sizes: more Claim 1 sets and repeats, more Claim 2 cases per type, a final seed apart from the development
  one.
- Evaluate the human-in-the-loop condition as well as agent-only.
- Have a person fill in the judge audit sheet.
- Add a scope check for statements that drop a population or regimen qualifier (overgeneralisation was found in
  neither Claim 1 condition).
- Then replace GUIDE section 11, `docs/RESULTS.md` and the README's benchmark rows with the new results, and remove
  the run files and results of the earlier code (`recommended_v3_agentonly`, `gemini_agentonly`).

## 3. Providers not yet run on their services (cents)

One screening batch of a few records and one live call with a reply shape on each of the openai and gemini providers
(`pipeline.batch_stages`; gemini needs `pip install google-genai`).

## 4. Results shown only in figures

- Read figures by a setting after extraction, not only when asked (Data extraction → Read figures). An extraction
  made again drops the figure estimates of its earlier rows (`figure_readings_dropped`).
- Fetch the PMC PDF of a study whose text came without one, so its figures can be read.

## 5. The report for readers: a planning stage

Today the team writes `report_plan.yaml` by hand. The stage to build, between Synthesis and Report, with the agent
proposing and the team deciding:

1. **Inventory** (free): `report.inventory`, the synthesis statements and the pooled table.
2. **Proposal** (one call, `report.plan`): from the question, the inventory and any material the team gives (an
   outline, a draft, a target journal), the message, the sections, the figures and tables of each with the reason for
   each, and the concept map; also what the data cannot support and what the team's material names that the review
   did not include.
3. **Conversation** (a Needs-you card, like the protocol card): the team accepts, reorders, drops or adds sections and
   figures in plain words; each change is one call returning the revised plan and what changed; `reportplan.check`
   runs on every version; the plan is a node, so its history is kept.
4. **Writing** (one call per section, `report.write_section`): the writer gets that section's brief, its figures'
   data and the extracted fields of the studies its concepts match, and returns paragraphs with citations and
   computed tokens. Each paragraph is checked like a synthesis statement, against what the writer was given.
5. **Render and update**: sections depend on the outputs they cite, so a changed extraction marks a section out of
   date; figures and tokens follow on render without a call.

Figure and table types to add when a review needs them: funnel plot (10 or more studies in a group), per-study
traffic-light risk of bias, summary of findings with certainty (GRADE), subgroup forest plot, harvest plot,
leave-one-out plot, dose-response meta-regression, images supplied by the team.

## 6. The aspirin review (`configs/review/aspirin_placental_mechanisms`)

Its state on 2026-12-03:

- 63 open flags wait for the team (57 from the statements' self-check, 6 from the pooled refresh).
- S41-S46 rest on groups no longer pooled: a person keeps, edits or retires each.
- S47-S52 rest on the earlier pooling plan: writing the synthesis again settles them (estimate on 2026-11-18: $3.56).
- 66 figure rows in 23 studies have no estimates; 11 of those studies lost them when they were extracted again on
  the PDFs added on 2026-11-18. Read figures covers 64 rows in 30 figures (about $0.60).
- 175 risk-of-bias drafts are not confirmed; 172 full texts could not be obtained.

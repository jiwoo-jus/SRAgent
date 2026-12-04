# 06 · Update plan after the refactor (2026-11-10)

Written against commit `a349ea3`. This puts together, in one plan:

- the agreed budget proposal and the open work after phase 5 (items 1-31);
- what we found while reviewing the `aspirin_placental_mechanisms` run (items N1-N8);
- two reports from another session (criterion groups, the "Process the added files" button) and two
  requests (progress, saving during long jobs).

Items keep their numbers; new items are `N1`-`N8`. The chunks below are in the order to build them.

## Coverage: where each issue and request went

| Source | Issue or request | Where |
|---|---|---|
| Budget proposal | `budget:` section with `total_usd` and per-stage limits, `unlimited` | Chunk B (1-5) |
| Plan | All settings visible (6-8) | Chunk D |
| Plan | Small page fixes (9-12) | Chunk C |
| Plan | Remaining phase 5 (13-17) | Chunk E |
| Plan | OpenAI and Google parity (18-20) | Chunk I |
| Plan | Phase 6 (21-26) | Chunks F and H |
| Plan | Checks (27-31) | Chunk G |
| This review | "1 output is out of date (1 search)" after a criterion stage edit: a false alarm | N3 |
| This review | The same false alarm for the search strategy, and for synthesis statements when a risk-of-bias draft is confirmed (this one would cost money) | N3 |
| This review | Full texts row says "2293 forwarded studies"; 825 are forwarded | N4 |
| Report 1 | 14989141 forwarded although I2 was not met | No decision bug: group A (I2-I5, any one is enough) is met through I4. Display: N5. Related bug: N6 |
| Report 1 | "Protocol stage, Items table shows no group" | Already shown there ("[any one of group A suffices]", `ui/static/js/app.js:327`); the missing group name is N5 |
| Report 2 | "Process the added files": unclear label, reaches far beyond its stage | N7 (decided: remove the button) |
| Request | Progress and counts while a job runs | N2 |
| Request | A 2-3 hour re-screen that saves nothing until the end | N1 |

## Decisions

1. The word `unlimited` for a stage with no limit: confirmed 2026-11-18.
2. When to start chunk B: done (chunk B is built).
3. Item 17 (blind verifier as the default): decided 2026-11-18 after check 29 (results under chunk G):
   `pipeline.verify_screening_blind` defaults to true. The aspirin review keeps the anchored reading it started with
   (`verify_screening_blind: false` in its run file). Tests whose mock answers script the anchored prompt set it to
   false.
4. Items 24 and 25: only if a benchmark shows they help (confirmed 2026-11-18).

## The current run (`aspirin_placental_mechanisms`)

Checked against the run's store on 2026-11-17.

- 6,860 records screened at title/abstract: 825 forwarded. Of those, 635 screened on the full text (172 included,
  463 excluded); none waits for full-text screening. The other 190 have no usable full text: 171 not retrieved (PDF
  requested) and 19 unreadable scans (checked 2026-11-18; the earlier note here counted them as waiting).
- Full-text screening ran on 2026-11-18 ($0.84): 39 studies screened (19 scans read by text recognition, 17 added
  PDFs, 3 replaced ones). Included 172 → 175: 6 new (five scans, and 7892894 on its right PDF), 3 out (42483284
  excluded on E4; 35003098 and 42028059 undecided: screener and verifier disagree). 4 studies wait for a person
  (also 8272297, 8628773). 42483284's E4 answer contradicts its own reason ("none is used, so the exclusion does not
  apply") and the anchored verifier agreed: the pattern check 29 found.
- What follows is out of date: 20 extractions (6 new studies, 14 read again on your PDFs), 14 risk-of-bias drafts, 3
  of each retired, 6 synthesis statements. The update's estimate was $1.01. It left out the risk-of-bias verifier
  ($0.045 a draft in this review), the screening verifier of a full-text decision made again, and a long paper's
  parts. `engine._cost` now counts them as the run file asks (`verify_rob`, `verify_screening`, `context_chars`).
  After the person's decisions (35003098 and 8272297 excluded; 42028059 and 8628773 included) the estimate was
  $2.11 (range $1.27-3.38).
- Update outputs ran on 2026-11-18 and cost $5.15, over the $2.11 estimate. Two causes, both now in the estimate:
  taking a new study into the synthesis (`feedback._include_study`) sends every included study's extraction table
  (438,000 tokens a call, priced at the model's long-context rate: $0.22 a call, $1.58 for 7 studies); and a newly
  extracted study's risk of bias and its verifier appear only in the engine's next round. `estimate.sizes` now
  prefers this review's own measured call sizes (input and output, from three calls of a kind), measures the
  integrate prompt, and `estimate` uses a model's `long_context` price for a prompt over its threshold. Priced again,
  the update that ran comes to $4.92 against $5.26 spent. After extraction, two studies were excluded on an
  eligibility doubt the verifier agreed with (26551971 on I2, 8437779 on I6). Included: 175. 60 statements, 14
  flagged by the self-check (Needs you).
- 3618681: a decision made on a full text that is no longer used is set aside (`screening.retrieve_one`), so the
  study waits for its PDF (`fulltext_unavailable`) instead of staying out of date.
- The integrate prompt now sends, with a pooling plan, only the studies with rows in the same outcome groups as the
  new study (`synthesis.related_studies`): 20,000-80,000 characters instead of 931,000 on the aspirin review.
- Term checks (RxNorm/PubChem/ChEMBL/MONDO) are markers beside the value, no longer Needs-you flags; the 60 open
  ones were closed (most were valid terms the lookup missed, such as "preterm birth").
- The pooling plan is a setting (`cfg:meta_analysis`) the statements depend on. A change of the plan makes them out
  of date "write the synthesis again" (the engine keeps them, it does not revise them one by one);
  `synthesis.write` with `rewrite` writes every statement again from the current analysis. Found because the plan
  gained `readout` on 2026-11-16 (blood levels apart from expression), and the statements, written before, still
  reported the earlier groups: numbers off in most groups, statements for groups no longer pooled, none for new
  ones (PlGF in pregnant women, 8 studies).
- 2026-11-18: the placeholder statement was retired and the synthesis written again from the current analysis
  (repair off for that run; estimate $3.56).
- 4 PDFs in use looked like other papers (none of the four studies is included). 15636901 and 7892894 were
  replaced with the right PDFs. 16305714 is right: its page range begins with the end of the article before it
  (the check now reads the PDF's own title). The right PDF of 3618681 could not be found: the other paper is no
  longer used.
- Every full-text decision has had a second reading (635 verifier calls).
- 172 included studies extracted and assessed for risk of bias; 56 synthesis statements.
- The earlier notes here (the false out-of-date search, the forwarded count, not confirming risk-of-bias drafts
  after a synthesis exists) are settled: N3 is done, and N4 is a display fix only.

**To do in this review at the next update (kept open on 2026-11-25; the first and third are paid, cost first; on 2026-12-03 the run still shows 12 statements out of date and 63 open flags):**

1. Done 2026-11-25 (`synthesis.verify`, a new operation: the statements not checked yet; $0.01): of the 11, the
   self-check found S22 unsupported and S40 partly supported for a reason that matters: they kept their own words
   after the groups changed and still name data that left the group (S22 the sFlt-1/PlGF ratio study now in its own
   group; S40 Moore 2015 at its earlier ratio). They need a repair or a person (Needs you). The six written by rule
   now follow a clearer sentence (`pooled_sentence`: "the point estimate is ... but the interval includes no
   effect"; how many studies count as high risk of bias in the sensitivity analysis); the checker's verdicts on them
   (a low-cost model at low effort) move between rounds on wording, so they were left at that.
2. S41-S46, flagged by the refresh: their groups are no longer pooled (`other` in explant or tissue, two readouts)
   or no longer in the analysis (`other` metabolite level in pregnant women, after the ratios moved out). A person
   decides: keep, edit or retire.
3. S47-S52, the statements of the groups not pooled, still rest on the pooling plan before 2026-11-25 (the engine
   lists them as "kept: write the synthesis again"). Writing the synthesis again settles them (estimate on
   2026-11-18: $3.56).

---

## Chunk A · Engine fixes (new, free, start now)

No run-file change. This goes first because chunk B's Resume needs jobs that can resume, and the
current run is about to enter extraction, risk of bias and synthesis.

| # | Item | Details |
|---|---|---|
| N1 | Long update jobs run in parallel and save as they go | The update engine handles each study one at a time and saves only at the end (`engine.py:274-290`: re-screening, extraction and risk of bias). Your `concurrency: 12` isn't used, and a stop loses everything. Use the same chunked map as stage runs (`context.py:90`: parallel, saved after each chunk), so a stopped job continues where it stopped. Expected effect: the 2-3 hour re-screen becomes much shorter (roughly 10×) and can be left alone. First check that per-study screening is safe to run in parallel (`_because`, store writes). |
| N2 | Progress for every job | "Screening 340 / 825 · about 12 min left" in the job box, on the stage page and on Overview. Stage runs and N1 already work in chunks, so this is one counter per chunk, not extra load. |
| N3 | Out of date only when the part that is read changes | Today an output records its dependency's version number, so any change counts. Instead, record a fingerprint of the part it reads: protocol → question, PICO, key concepts (search, search strategy); risk of bias → domain judgments and overall (synthesis statements). This removes the three false alarms. It also replaces the engine's own comparison of protocol versions (`engine.py:32-52`) with one general rule. The current run's search warning clears; no conversion code for older stores is needed. |
| N8 | Offline tests for N1-N3 | A criterion stage edit leaves the search current; confirming a risk-of-bias draft leaves the synthesis current; a re-screen stopped halfway resumes without redoing finished studies and gives the same result as one that wasn't stopped. |

**Status (2026-11-10): done.**

- N1: the update engine's re-screening, extraction and risk-of-bias steps run through `Ctx.map` (`engine._each`).
  - Saves are time-based (`Ctx.SAVE_SECONDS = 90`), because a save of a 250 MB review takes ~10 s; a stop loses at most ~1.5 min of work.
  - A model reply that can't be used now skips that study (run again to retry) instead of stopping the update.
  - Made safe for parallel workers: per-worker causes (`because(local=True)`), one change-log seq per entry, one cohort refresh at a time.
  - Found while building it: a sandbox copy that shares the review's folder (proposals, re-runs) could save over the live `store.json` through `Ctx.map`. `Ctx.save` now refuses that (`ReviewStore.copied_from`); copies with a folder of their own (evaluations, previews) still save there.
- N2: `progress.json` (step, done, total), shown in the sidebar job box with a bar and time left, and as "done/total" on the top Running button.
  - Every page shows the sidebar, so there's no separate display on stage pages or Overview.
- N3: `graph.READS` names the part each output reads, and `stale_reasons` compares that part between the version the output saw and now (from the input's history).
  - The pairs: search and strategy ← protocol (question, PICO, key concepts); risk of bias ← extraction (values); synthesis ← extraction (values and quotes); synthesis ← risk of bias (domain judgments, overall).
  - `attention.edit_state` uses the same rule.
  - Nothing is stored differently, so there's no conversion. On the aspirin review the search warning is gone and nothing else changed status.
- N8: four tests in `tests/test_offline.py`.
  - Eight operation snapshots changed, all for the intended reason: "search kept" is gone after protocol edits, and synthesis statements aren't marked for revision after `rob.confirm` / `rob.verify` when no rating changed.

## Chunk B · Budgets (free to build; after the current job)

```yaml
budget:
  total_usd: 30          # always a number, so there is one hard ceiling
  stages:
    protocol: unlimited
    search: unlimited
    screen: 5
    eligibility: 3
    snowball: unlimited
    extract: 4
    rob: unlimited
    synthesis: unlimited
    feedback: unlimited
```

Every stage that makes model calls must be listed; a missing one is an error. `retrieve` and `report`
make no model calls and aren't listed. `eval.budget_usd` stays separate (evaluations only). The per-job
cap goes; no limits per role.

| # | Item | Note |
|---|---|---|
| 1 | Add `budget:`; remove `budget_usd` and the per-job cap; rewrite the run files | |
| 2 | One rule everywhere: a call runs only if the total and its stage both have room; batches too | |
| 3 | Reaching a limit is a clean stop, with a box to raise the limit and a **Resume** button | Needs N1 |
| 4 | Budget card in Settings; "spent X of Y · Edit" on each stage page; "Spent X of Y" on Overview | |
| 5 | Estimated cost before Run, with a warning if it won't fit | Also used by N7 for newly included studies. Replaces today's fixed "runs as a job with model calls" question (`ui/static/js/ops.js:80`), which comes from the operation's kind, not from the work: Full texts → Run is marked `llm` (`ops/selection.py:90`) only because "run up to here" may include earlier stages, so it asks even when nothing will call a model. The question should say what will run and its cost, or "no model calls" |

**Status (2026-11-10): done.**

- 1: `budget:` is required in every run file; a missing or unknown stage, or a value that isn't a number or `unlimited`, is an error.
  - `config.budget_limits` checks it whenever it's written. `LLMHub`, the cost tracker behind every model call, requires it, and so do the Configs page's Check and Save for run files.
  - An old `budget_usd` line gets a message naming its replacement.
  - The 13 run files under `configs/` were rewritten: each keeps its total, and every stage is `unlimited`. The new-review form writes the same section.
  - Removed: the page's per-job cap. Every job started from the page ran with a limit of "spent so far + $2" (`extra_budget`, default 2), whatever the run file said. Also removed: `ui_settings.extra_budget`, `/api/settings`, and the "Spending cap" card.
  - Evaluations get `eval.budget_usd` as a total with no stage limits.
- 2: `CostTracker` keeps spending per stage (from usage.jsonl), and `check(stage)` runs before every paid call, retries included.
  - Batches send only what `room(stage)` allows (the smaller of the total's room and the stage's).
  - Cached answers are free and never checked.
  - PDF reading by a model (`vision_pages`) now lets a budget stop through instead of marking the paper unreadable.
- 3: a limit raises `BudgetExceeded`, which knows its stage and limit and writes `budget_stop.json`. The CLI exits with code 3 (`BUDGET_STOP`) and a plain message, and the page marks the job `budget`.
  - The sidebar job box then says which limit was reached and offers a new limit with **Raise and resume** (`/api/budget`, then `/api/job_resume`, which queues the same job again).
  - Finished work is kept (chunk A), so the job continues where it stopped.
- 4: Settings → Budget: the total and each stage's spent and limit (empty means unlimited), with bars; it writes `budget:` one stage per line.
  - Stage pages show "spent $X of $Y · Edit" (or "no stage limit"); Overview and the sidebar show "Spent $X of $Y".
- 5: before a model job, the question comes from `/api/run_estimate`.
  - A stage's Run (`<stage>.run`, `protocol.draft`, `synthesis.write`) is estimated from the work left up to that stage, by budget stage, with the room left and a warning when it may not fit. "No model calls are expected" when nothing is left (Full texts → Run on the aspirin review).
  - Other model jobs show the room left.
- Also fixed: Settings → "Test the agent model" built a tracker with a $0.05 limit that also counted the folder's past spending, so the test was refused in any review that had spent more than 5 cents. It now runs within the run's own total.
- Tests: four in `tests/test_offline.py` (the section's checks, a stage limit versus the total, a review stopped by a stage limit that continues once raised, and the page's view, save, estimate and resume). Checked by hand: a zero-budget command stops with exit code 3 and `budget_stop.json` before any call is sent.

## Chunk C · Page fixes and the full-text flow (free)

| # | Item | Details |
|---|---|---|
| 9 | Hide Approve in agent-only mode | |
| 10 | Plain words on the Inputs card | |
| 11 | Fix the misleading Report row label | |
| 12 | Replace old wording such as "To-do list" | |
| N4 | The Full texts row counts forwarded studies only | `ui/steps.py:53` counts every stored full text, including 1,468 of studies excluded at title/abstract after the criteria change. Count only studies whose current decision isn't a title/abstract exclusion: "825 forwarded · 266 with full text (68 from your PDFs) · 557 not retrieved · 2 unreadable". The stored texts stay (needed if a decision is reversed). |
| N5 | Criterion groups shown on the study page, with a name | Show the members together: "Group A (any one is enough): met via I4", members I2-I5 under it. Add an optional name per group to the protocol (for example A = "human model studied: cells, tissue, pregnant women or endothelial models"), shown on the study page and on the protocol page, and drafted by the planner. Naming a group changes no criterion, so it re-screens nothing (and with N3 it doesn't touch the search). |
| N6 | The Needs-you suggestion follows the group rule | `todos.py:116-136` ignores `any_of`, so a study kept because group A is met can be pre-filled with "exclude: I2 fails". Use the same rule as the decision (`screening.rule_decision`). Open in 03 as well. |
| N7 | Remove "Process the added files" | See below. |
| N10 | The Overview's Next step names full-text screening when forwarded studies wait for it | Today it says "extraction, risk of bias and synthesis" while 261 studies wait for full-text screening |
| N11 | Read scanned PDFs with local text recognition | All 19 "unreadable file" studies in the current run are scans with no text layer (pdftotext gives 1-588 characters). `vision_pages` only adds to a PDF that already has text, and Azure isn't configured. Add a free fallback in `docparse.parse_file`: when pdftotext gives under 1,500 characters, render the pages (`pdftoppm -r 300`) and read them with `tesseract` (installed here). Tested on 1407882.pdf: 7 pages, 34,600 characters of clean text in 46 s. Parser shown as "pdftotext + OCR". Parse in parallel; 19 files take about 10 minutes. |
| N12 | Stage pages: bulk selection and clearer labels (done 2026-11-10) | Checkboxes with select-all on rows whose operation takes a list of studies (Not obtainable, Restore, Confirm). Removed the "Decided by you" tab; a person's decision shows a "by you" badge. Full texts page: "no full text" / "unreadable file", and the By column says where the text came from ("your file", "agent: …", "abstract only"). Full-text screening page: those studies show "not screened: no full text". "Decide without" now shows only for a study a reviewer asked a PDF for; on a study with no full text it recorded nothing. Full-text screening's Verify button follows `pipeline.verify_screening`: with `full_text` it reads every full-text decision not yet read twice ("Verify unread (436)"), with a cost estimate from this review's own verifier calls. |

**Status (2026-11-18): done.**

- 9: the Protocol page's approval row offers no Approve in agent-only mode ("used as drafted (agent-only)").
- 10: the Inputs card names each input in words ("The eligibility criteria · read by 13 of this stage's outputs"),
  settings one by one ("The setting fulltext unclear"); the node id stays as the tooltip.
- 11: the Report row names the files written (report.md, report_evidence.html, report_parts/, manuscript.html when
  present) and says "current" or "out of date" with the time it was written, instead of the node's version number.
- 12: "To-do list" replaced by the page it means (Needs you, the Search page, the Synthesis page) in the interface,
  the log messages, the run-file comments, the guide and the configs README.
- N4: the Full texts row counts the studies passing title/abstract (`selection.forwarded`) and only their full
  texts. Aspirin review: "825 forwarded studies · 635 with full text (437 from your PDFs) · 171 not retrieved · 19
  unreadable".
- N5: `protocol.groups` names an any_of group (`planning.group_names` keeps only labels in use). The planner drafts
  the names. The Protocol card shows them and edits them (Edit criteria → Group names). Naming a group is a label:
  the screening prompts do not read it, it makes nothing out of date (a protocol input is compared without
  `groups`, `graph._protocol_content`) and an approval stays. The study page shows a group's members together under
  "Group A · name (any one is enough): met via I4".
- N6: the Needs-you suggestion uses `screening.rule_decision`; an alternative of a group met elsewhere neither fails
  the study nor is listed as unclear.
- N7: removed `retrieve.process_added_files`, `sync.process_pdfs`, its Needs-you answer and the `pdfs` job.
  `fulltext.added_files` gives the notice (Overview row, Next step, Full texts page): new files of forwarded studies,
  ignored files, and files that are another paper. Full-text screening (`screening.retrieve_all`) reads a new file
  and a replaced one (`fulltext.is_new_file`, by content). A decision made on a text read again is made again
  (`_text_changed`), and a person's decision is kept. Later stages follow as usual. The wrong-paper check
  (`fulltext.title_on_page`, PDFs only) uses the share of the title's word triples on the first pages (below 0.25:
  another paper). On the 610 user PDFs of the aspirin review the own title scored 1.0 (median); the six lowest
  (0.00-0.11) were PDFs of other papers, or one whose first page starts in the middle of another article; a
  translated title (0.29, in brackets) is now skipped. The run's estimate counts the added files. `sragent pdfs` now
  lists instead of processing.
- N10: the Next step names full-text screening when forwarded studies wait for it or files were added for them
  ("Run full-text screening: 17 added full-text files are read and screened there.").
- The wrong-paper check also reads the PDF's own title (`pdf.pdf_title`): a journal's page range can begin with the
  end of the article before it (16305714: the title is on page 4 and in the PDF's information). A file in use that
  fails the check is read again at the next full-text screening, so the other paper stops being used (3618681).
- N11: `pdf.ocr_to_text` (pdftoppm at 300 dpi, tesseract) when a PDF's text layer is under 1,500 characters; the
  result is kept in `.parsed/` next to the file. Parser "pdftotext + OCR". A file read as unreadable before is read
  again once (`fulltext.ocr_untried`). 1407882.pdf: 34,368 characters in 51 s, title found.
- Tests: six in `tests/test_offline.py` (the title check; added files read at full-text screening, a wrong PDF not
  used and listed, files ignored; a scan read by text recognition; a group name is a label; the suggestion follows
  the group rule; the Full texts row). The added-PDF tests now run full-text screening and the update engine. New
  operation snapshot `eligibility.run@added_pdf`. Three snapshots changed as intended. `pdf_supplied_then_sync`: G04,
  excluded at title/abstract, is no longer read, and the new study's extraction shows as to do. The two protocol
  snapshots record `changed.groups`.

**N7 in detail.** Today the button reads the new PDFs, screens those studies, and then runs the whole
update (`sync.py:66`). That includes extraction and risk of bias for every included study, not only the
new ones. Texts the agent fetched itself aren't screened by it. Replacement:

1. **Notice only.** New files are found free of charge (by content, `fulltext.py:292`). Overview and the
   Full texts page show "3 new PDFs for forwarded studies · read and screened at Full-text screening".
2. **Full-text screening reads them.** Its Run already reads a supplied file for a study with no full
   text (`screening.py:521`). Add: a **replaced** file for a study that already has a full text is read
   again, which makes that study's full-text decision out of date in the usual way.
3. **Later stages follow from what's missing or out of date.** A newly included study shows as
   "extraction and risk of bias to do" in those stages, with the cost first (item 5).
4. **Unrelated files are ignored and listed.** A file counts only if its name matches a currently
   forwarded study. Other files ("no forwarded study with that name", or a study excluded at
   title/abstract) are listed as ignored, so a wrong name is easy to spot.
5. **Wrong paper under a right name.** A free check compares the record's title with the first page of
   the PDF. On a mismatch the file isn't used: "123.pdf doesn't look like this study".
6. Remove the operation (`retrieve.process_added_files`), its Needs-you answer (`todos.py:448`, `500`)
   and `sync.process_pdfs`. A person's existing decision is still kept when its file arrives.

## Chunk D · All settings visible (free)

| # | Item |
|---|---|
| 6 | One list of settings (name, default, allowed values, meaning, fixed or not) that generates everything else |
| 7 | A Settings form built from it, including concurrency and batch stages, with an Advanced section and locks on fixed settings; Edit as file stays |
| 8 | The new-review form and the README use the same list |

**Status (2026-11-25): done.**

- 6: `sragent/settings.py` holds every run-file setting except the structured sections (`budget`, `models`,
  `eval.models`, `include`): key, default, kind (bool, int, float, choice, multi, text, path), allowed values, a
  label, a one-sentence meaning with optional detail, group, fixed or not, advanced or not, benchmark only, and the
  value a new review of each people mode starts with. `config.DEFAULTS` is built from it; `load_config` checks every
  value against its kind and choices and refuses unknown keys in every settings section (`settings.check`,
  `settings.unknown`), which replaces the checks written one by one (verify_screening, reassess_excluded,
  update_policy, batch_stages, skip_stages). `config_lock.LOCKED` takes the run-file settings marked fixed from it.
  Seconds (`llm_defaults.timeout`, `local.*`) are numbers; `llm_defaults.api_env` may be null (keys from the
  environment). Every run file in configs/ still loads.
- 7: Settings → **Run settings**: each group's settings as fields (on/off, choices, boxes for lists, numbers, text),
  the advanced ones folded, the meaning, key and default under each; a fixed setting shows "fixed after start" and is
  locked once the review has started (recorded in `config_lock`); a setting written in an included file says so.
  Save writes only the changed settings into the run file, each on its own line, keeping the file's comments
  (`Library.set_key`); a locked or invalid one is refused (`/api/settings`). Concurrency, request settings and batch
  stages are there. Edit as file stays.
- 8: The New review and New run file forms show the main settings with the values suggested for the people mode
  (human in the loop: confirm the search, wait for PDFs, `verify_screening: pending`, `verify_rob: flagged`); the run
  file gets every value that differs from its default, with its label as a comment. This also fixed a benchmark run
  file written with two `eval:` sections (the judge was lost). The run file's help in the editor lists the main
  settings from the same list. configs/README.md: the key tables are one generated block (`sragent settings
  --readme`); a test checks that it is current.
- Tests: three in `tests/test_offline.py` (the list gives the defaults, checks, fixed settings and the README; a
  setting written on its own line keeping the rest; the form saves, refuses a fixed setting after the start, and new
  run files write only what differs). Two expected error messages changed (skip_stages, an unknown llm_defaults key).

## Chunk E · Remaining phase 5 (free to build; these prompts won't reuse cached answers)

| # | Item |
|---|---|
| 13 | The eligibility check after extraction reads as much of the paper as the extractor did |
| 14 | A re-run note goes only to the call it targets |
| 15 | The synthesis writer and checker see whether each study was read from an abstract or a full text |
| 16 | The search refinement prompt gets the validated synonyms |
| 17 | Decide whether the blind verifier becomes the default (after check 29) |
| N9 | **Done 2026-11-10 as a level of `verify_screening`:** `conflict` reads the undecided full-text decisions and those the screener's overall answer disagrees with (`screening.self_conflict`); the levels are off < pending < conflict < full_text < all, the Verify button follows the level, and the estimate has a verifier entry. Original note: a screening decision that the screener's own overall answer disagrees with is a flag with a reason, so the verifier reads it, even when `verify_screening` is `off`. Found on the aspirin review: the stored decision comes from the per-criterion answers (`rule_decision`), while the model's overall answer is kept only as `llm_decision`. 91 of 527 full-text decisions disagree (37 exclude → include, 35 uncertain → include, 19 uncertain → exclude), and nothing shows it. Some disagreements are the screener misreading an any-of group, where the rule is right, so these need a second reading, not a reversal. Also: `estimate` has no entry for verifier calls (`screen_verify_full_text`). |
**Status (2026-11-25): 13-16 done** (17 and N9 were done before).

- 13: the verifier of an eligibility doubt raised at extraction reads what the extraction read: the paper within
  `context_chars`, or the part that raised the doubt when the paper was read in parts (`doubt["part"]`); before, it
  read the full-text screening window (`fulltext_screen_chars`, 15,000 characters). The estimate prices it as its own
  row, `eligibility_verify` (the eligibility verifier reading a paper).
- 14: a reviewer's note goes only to the prompt of the call it targets (`Ctx.note_for`): a re-run's to that step's
  writer (screening, extraction or risk of bias), the note of an update after an edit to the revisions of what depends
  on it. Before, it went to every call of the job: the verifiers, the eligibility re-check and the revisions.
- 15: in what the synthesis writer and its check read, a study read from its abstract is marked "(abstract only)"
  (the extraction table, a pooled group's studies, the ids of groups not pooled); the writer prompts say to say so
  when a statement rests on such studies, the check counts a statement that hides it as partly supported. All 175
  included studies of the aspirin review were read from the full text, so nothing changes there.
- 16: the query refinement prompt gets the validated synonyms, as the query and the alternatives already did.
- Tests: four in `tests/test_offline.py` and assertions added to two.

## Chunk F · Phase 6a-b

| # | Item | Recommendation |
|---|---|---|
| 21 | Stage audits after screening and extraction | Do |
| 22 | Plan narrator in the preview | Do |

**Status (2026-11-25): done.**

- 21: `sragent/audit.py`, setting `pipeline.stage_audits` (`screen`, `extract`; off by default, to be measured on a
  benchmark before it is switched on). Screening: the agent's title/abstract exclusions without a second reading, in
  batches (`AUDIT_SCREEN`), for records that may be eligible; each suspect gets the independent second reading
  (`screening.verify_existing`, so a disagreement sends it to its full text). Extraction: the values of each item
  across the included studies, a rows item's rows within each outcome group of the pooling plan (`AUDIT_EXTRACT`);
  each suspect is read against its paper (`AUDIT_EXTRACT_VERIFY`): a value the paper reports is recorded as checked
  (a resolved flag), one it does not report or does not settle is an open flag for a person with the verifier's
  reading; no value is changed. Both calls are the stage's verifier, so data extraction now has a verifier role
  (`models.extract.verifier`). What was read is kept in `audit:screen` and `audit:extract` (id -> version): nothing
  is audited twice unless it changed. Run after the stage when the setting asks for it, or from the stage page
  (Audit exclusions, Audit values: a sixth toolbar button, on every page, disabled where a stage has none); the
  estimate counts the calls (rates `AUDIT_SCREEN_SUSPECTS`, `AUDIT_EXTRACT_SUSPECTS` are guesses until measured).
- 22: the preview says in two sentences what an operation does and what it leaves (`impact.narrate`): what it
  changes and what then follows (brought up to date, set aside, taken into the synthesis) with the model calls and
  their cost, then what it keeps and why (a person decided, confirmed or edited it; the update policy; a changed
  pooling plan). Built by rule from the engine's plan, not by a model call as 04 §7 proposed: a preview runs in the
  page's request (no model calls there), and its numbers are the plan's own. Shown at the top of the preview dialog.
- Tests: `test_stage_audits_look_across_a_stage_and_escalate` (offline) and
  `test_the_preview_says_in_two_sentences_what_it_does_and_leaves` (operations); the toolbar test has six buttons.

## Chunk G · Checks

| # | Check | Cost |
|---|---|---|
| 27 | First real run of structured outputs (your next Run) | Part of that run |
| 28 | First real run of message batches | Cents, if you turn it on |
| 29 | Blind vs anchored verifier on all benchmark records | Done 2026-11-18: $0.058 (see below) |
| 30 | Add `contact_email` to the benchmark, to recover the 8 missing full texts | Not the cause (2026-11-18): see below |
| 31 | Final end-to-end run after the changes; include a criteria edit partway through, a stop and a Resume, and an added PDF | About $1 with a low-cost model on the benchmark sample |

**Status (2026-11-25): 27, 28 and 31 done in one run** (`configs/benchmark/emicizumab_pk/check31_humanloop.yaml`,
`runs/benchmark/emicizumab_pk/check31_humanloop`): one low-cost model at low effort for every stage and role, every
record, human in the loop with the person's steps made by operations, `batch_stages: [screen, eligibility]`,
`stage_audits: [screen, extract]`. Cost $0.28 (estimate before the run $0.16, range $0.10-0.26, sized from defaults:
the papers and the long-paper parts and merges were larger than the defaults).

- Stop and resume: title/abstract screening with a limit of $0.005 sent a batch of the 11 requests it had room for
  and stopped at the limit (exit 3, `budget_stop.json`); raised, the run sent the 35 still waiting in the next batch
  and went on. **Found and fixed:** after a batch the budget had cut short, the held-back requests were asked live at
  full price until the limit stopped them (16 calls here); now the answered ones are processed and the job stops
  (`CostTracker.hold`), so they wait for the next batch. A limit under ten cents is shown exactly ($0.005, was $0.01).
- 28, batches: 46 title/abstract and 27 full-text requests went as batches at half price, every answer usable.
  The re-assessment after the criteria edit (54 calls, through the update engine) is not batched.
- 27, structured replies: no unusable reply in the whole run (no bad_replies.jsonl). The API refused this review's
  extraction schema ("compiled grammar is too large"); the call fell back to plain JSON mode as designed, 8 times
  (one per parallel call before the first refusal was known; a 400 is not charged).
- Criteria edit partway: I1 reworded after title/abstract screening, `reassess_excluded: needed`; the preview said
  "247 title/abstract decisions brought up to date (54 model calls, about $0.01)"; the protocol was approved again
  and 54 decisions re-assessed.
- Added PDFs: 13 PDFs copied into `fulltext/` for forwarded studies without a full text (all noticed, none ignored
  or taken for another paper) were read and screened at the next full-text screening (10 included).
- Stage audits: screening audited 24 exclusions in two runs, 1 suspect, forwarded by the second reading. Extraction
  audited 17 studies, 21 suspects; read against the paper: 12 correct, 7 wrong, 2 unclear (9 flags for a person). The
  flags found real problems (a population recorded as healthy volunteers for a hemophilia A study, a dose that does not
  match the label regimen, a sample size given two ways); about 6 suspects were values the auditor itself called
  plausible, so the prompt now leaves those out. `AUDIT_EXTRACT_SUSPECTS` is now the measured 1.2 per study.
- Screening against the known answers: 13 of 15 included (17 included in all). Missed: 26626991 (the first-in-human
  ACE910 study: the screener did not know ACE910 is emicizumab, as `validate_terms` was off in this run file, so no
  validated synonyms were given) and 29171814 (a correspondence letter, as in check 29).

**Check 29 (2026-11-18).** The two low-cost benchmark run files that differ only in `verify_screening_blind`
(`configs/benchmark/emicizumab_pk/*_anchored_agentonly.yaml`, `*_blind_agentonly.yaml`) were run with
every record (no `max_records`), `verify_screening: all` (every title/abstract exclusion and every full-text decision
read twice), up to full-text screening, into `runs/benchmark/emicizumab_pk/check29_anchored` and `check29_blind`.
Same screener answers (the blind run reused the cached calls). Cost $0.037 and $0.020.

| | Anchored (sees the screener's answer) | Blind |
|---|---|---|
| Second readings | 36 (23 title/abstract, 13 full text) | 37 (23, 14) |
| Disagreements | 0 | 7 |
| Title/abstract: gold include the screener excluded (29171814) | agreed: stays excluded | caught: forwarded to the full text |
| Title/abstract: false alarms (a correct exclusion forwarded) | 0 | 4 (recall-safe: costs a full-text reading each) |
| Full text: screener errors | 3, none caught | 3; 2 caught (both "include" where gold excludes) |
| Verifier cost per call | about 0.4 cent | about 0.6 cent |

The anchored verifier agreed with every answer, the wrong ones too, so it adds cost without information. The blind
one found the missed study and two of three full-text errors. With `fulltext_unclear: include`, a full-text
disagreement still ends in include, so in agent-only mode those two catches did not change the result; with a
person they would reach Needs you. The sample is small (15 gold includes, and 26-30 of about 40 forwarded records had
no open-access full text: check 30). Decided: the blind reading is the default (`verify_screening_blind: true`).

**Check 30 (2026-11-18).** `contact_email` is already in `api_env.yaml`, which the benchmark run files read, so the
missing full texts have other causes. Of the 39 forwarded records of `check29_anchored`, 13 had a full text. Of the
26 without one, 11 had no open-access copy at all. Most of the others had copies whose publisher refused a scripted
download (HTTP 403). Seven met Europe PMC or NCBI errors (HTTP 500, connection failures). Only the last group can be
recovered by code: a retry of a failed Europe PMC request. **Done 2026-11-25:** a request that fails after the quick
retries is recorded on the full text (`fetch_error`), and the next Full texts run asks again (before, the record kept
"abstract only" and its PDF was requested from a person).

## Chunk H · Rest of phase 6

| # | Item | Recommendation |
|---|---|---|
| 23 | Named, versioned prompts | Do, but it stops all cached answers being reused |
| 24 | Evidence locator for extraction | Only if a benchmark shows it helps |
| 25 | Feedback agent that can read sources | Only if a benchmark shows it helps |
| 26 | Planning sessions for protocol and search | Lowest priority |

**Status (2026-11-25): built and tested offline; 24 and 25 are off until a benchmark shows they help.**

- 23: every prompt is a named, versioned template (`prompts.Prompt`, 41 of them; the figure-reading prompt and the
  grounding judge moved into prompts.py). A template declares its inputs (its placeholders: a missing or an
  unexpected one is an error); a rendered prompt keeps its name and version, every call records it in usage.jsonl
  (`"prompt": "SCREEN@1"`), and the test mock answers by name (`template_of`), no longer by phrases of the text.
  `tests/golden/prompts.json` holds a fingerprint of each version: a changed text whose version was not raised
  fails `test_prompts_are_named_versioned_templates`. Not done as 04 §7 proposed: the version is not part of the
  cache key. The key already holds the whole text, so a changed prompt is never answered from the cache, and adding
  the version would only have thrown away every cached answer once.
- Tools (`sragent/tools.py`, `LLM.chat_tools`): one request may call tools before it answers. The model asks for a
  tool, sees its result, and so on; after 8 calls it is asked for its answer without tools. Every step is a call,
  checked against the budget and booked to its stage with its prompt; the answer and what was called are cached.
  The assistant turn goes back as it came, thinking blocks included, with every result in one message. Only the
  anthropic provider calls tools; another provider gets the prompt alone. Not yet run against the real API.
- 24: `pipeline.evidence_locator` (off): the extractor may look up sentences anywhere in the paper
  (`find_sentences`, `read_section`); what it looked up is kept on the extraction (`evidence_lookups`).
- 25: `feedback.agent` (off): checking a comment, the feedback verifier may read any paper, any output and what
  depends on it (`find_sentences`, `read_section`, `get_output`, `list_dependents`); what it read is kept with the
  proposal (`trace`). Only the check of the feedback reads; the revisions after it are as before.
- 26: a planning session for the search (`search.plan_session`, "Work it out on PubMed" beside Ask on the Search
  page, a job): the agent counts queries on PubMed and looks at the titles they find (`pubmed_count`,
  `pubmed_sample`) before it proposes one; what it tried is kept in the strategy's conversation and shown in the job
  log; the query is a draft the team confirms. No session for the protocol: its criteria are judged per record, and
  a PubMed count cannot test them.
- Tests: `test_prompts_are_named_versioned_templates`, `test_a_request_can_call_tools_before_it_answers`,
  `test_the_feedback_agent_reads_sources_and_the_search_session_tries_queries`.
- To measure (paid; cost first): 24 with the grounding evaluation on the check 31 benchmark, extraction with and
  without the locator; 25 with Claim 2 (planted errors), the feedback agent on and off.
- Run on the real API (2026-11-25): the tool loop works (one extraction, $0.0035: the model read sections and found
  sentences outside the part it was shown, answered with valid JSON; thinking blocks passed back without error).
- **24 measured (2026-11-25): no gain, stays off.** `check24_locator` is `check31_humanloop` re-extracted with the
  locator (17 studies, 48 look-ups, $0.22 against about $0.08 without). The same judge (a mid-tier model at low effort,
  `FIELD_JUDGE`) rated 90 of 145 values supported with the locator (62.1%) and 91 of 143 without (63.6%); the
  sentences located per value were the same (99% located, 3.8 places a value). Judging cost $0.49.
- **25 measured (2026-11-25): no gain on this benchmark, stays off.** Claim 2 with one case per type on
  `check25_plain` (the agent off, $0.46) and `check25_agent` (on, $0.29; the same review, `--from-run`). The cases B
  (re-include an eligible study), C (add a missing paper), D (reject a confident wrong comment) and E (refuse an
  ineligible paper) came out the same: B and C restored and correct, D and E refused. The planted-number case A could
  not be built (the corruption did not reach the synthesis on three studies). With the low-cost model at low effort
  the agent called no tool in any case: it judged from the evidence already in its prompt. To test it properly needs
  a case the prompt's evidence cannot settle, and a model that reaches for tools.

## Chunk I · OpenAI and Google parity (build is free; checks need those API keys)

| # | Item |
|---|---|
| 18 | Batch processing for OpenAI and Google, checking their current terms first |
| 19 | Structured outputs for OpenAI and Google; Google's may need its schemas adjusted |
| 20 | A log line when a batch stage uses a model that can't batch (today it switches to live calls silently) |

Last, because the API budget covers one provider only: it can be built and tested offline, but stays unproven on the
real services until someone spends a few cents on each.

**Status (2026-11-25): built and tested offline; not yet run on the real services.**

- Checked first (the providers' pages, 2026-11-25): OpenAI's Batch API takes a JSONL file of requests
  (`custom_id`, `method`, `url` `/v1/chat/completions`, `body`), `completion_window` only `24h`, 50% off, up to
  50,000 requests and 200 MB a batch, results as a JSONL file (`output_file_id`) in any order. Gemini's batch mode is
  50% off with a 24-hour target; through its OpenAI-compatible endpoint a batch is created and tracked with the OpenAI
  library, but the input file is uploaded and the results downloaded with the google-genai SDK.
- 18: `pipeline.batch_stages` works for openai (files, then batches, then the output file) and for gemini (the same
  requests; the file through google-genai, an optional dependency: `pip install google-genai`, `[gemini-batch]` in
  pyproject.toml). The budget room, the pending batch collected after a stop, the held-back requests and the half price
  in the estimate are as for anthropic.
- 19: on openai and gemini the per-record prompts ask for their reply shape as a strict `json_schema`
  (`response_format`); live calls and batches alike. A shape the API refuses (an "invalid schema" error, as for the
  extraction schema on anthropic) is asked in plain JSON mode from then on. The schemas needed no change: every
  property is required and no other property is allowed, which strict mode asks for.
- 20: a batch stage whose model cannot batch says so in the log ("... sends no batches (the google-genai package is
  not installed ...); normal calls") instead of switching silently.
- Test: `test_openai_and_gemini_ask_for_the_reply_shape_and_send_batches` (fake OpenAI-style client, a stand-in for
  google-genai).
- To check on the real services (cents; keys for both are in api_env.yaml): one screening batch of a few records
  with a low-cost openai model and one with a low-cost gemini model (after `pip install google-genai`), and one live
  call each with a reply shape.

## Chunk J · Quantitative synthesis (meta-analysis)

Asked on 2026-11-10 for the aspirin review: extraction good enough to pool, not only a narrative synthesis. Until
now each extraction item was one sentence of text per study, with numbers inside the prose, and nothing computed an
effect size. Agreed: the order below, the CSV for R (metafor) first, built-in pooling once the rows prove reliable,
and sFlt-1/PlGF (cells and clinical trials) as the first outcome groups to pool.

| Step | What | Status |
|---|---|---|
| J1 | **Rows items.** `kind: rows` with `columns` (a list of values, `number` or `text`) in `topic.extraction_fields` (`sragent/rows.py`). One row per result; each row cites its own sentences; every number is checked against them (found nowhere: `uncovered`); a value off a choice list is kept and marked. The model copies numbers as written and computes nothing; a figure-only result is a row with source `figure` and no numbers. The item's `value` is a summary written by the code, so every reader of `value` works unchanged; the synthesis input, the out-of-date check (`graph.READS`), hand edits (JSON lines on the study page), feedback revisions and the data-items card (columns kept) read the rows. Every column is a string in the reply schema: the API's structured outputs allow at most 16 union-typed (nullable) parameters per request. A reply shape the API cannot compile is asked again in plain JSON mode. `meta_rows.csv` (Data extraction page, `sragent op extract.export_rows`, and with every report). Reviews without a rows item send byte-identical prompts. Evidence is support, not a gate: a row's citations are optional (at most 2), the prompt says never to drop or shorten a row for lack of a sentence, and the code finds the sentences that hold the row's numbers itself (`_best_sentences`). | done |
| J2 | **Columns for the aspirin review** (`topic.yaml`, `outcome_data`, 31 columns), strengthened for pooling: `experiment` (rows sharing a control group), `comparison_design` (independent or paired), `unit_of_n`, `value_type` (mean, median, proportion, number of events: binary clinical outcomes use the count with n as group size), `measure_basis` (raw, normalised to control, change from baseline), dispersion with an upper bound for intervals, `effect_reported`, `p_value`, `direction`, `aspirin_form`, `source`. `models.extract.writer` runs at medium effort. | done: used for the extraction of every included study (J4) |
| J3 | **Pilot on 8-10 included studies** (the extraction writer at medium effort, about $1): how many results exist only in figures, whether the columns fit, whether `n` is independent experiments or replicates. Then adjust the columns. | done (superseded by J4) |
| J4 | **Extract every included study** (about $0.10 per study with the extraction writer at medium effort and ~10 rows: $15-20 for ~180; the total budget has to be raised). | done (checked 2026-11-17): 172 included studies extracted, 147 with rows, 879 rows |
| J5 | **Pooling by code** (`sragent/meta.py`, `synthesis.meta_analysis`; no model calls, no numpy or scipy). General code; what is specific to a review is its `topic.meta_analysis` plan (the rows item, which rows count, grouping, minimum studies, which columns hold n, value, spread). Log ratio of means (SD from SEM or 95% CI; a control normalised to 1 gets the treated CV, marked), log risk ratio from events or percentages, one effect per study and group (rows averaged, variance too), DerSimonian-Laird with the Hartung-Knapp interval, I², prediction interval, sensitivity without figure estimates and without high risk of bias, rows left out counted by reason. Writes `<run>/meta/`: `results.json`, `effects.csv`, `summary.md`, one forest plot (SVG) per pooled group. First run on the aspirin review (before figure reading): 261 of 879 rows gave an effect, 15 of 40 groups pooled. Added the same day: `refine` (finer groups from a text column by rules: clinical outcomes into preeclampsia, growth restriction, ... without re-extracting), `same_study` (papers of one trial count once in a group; identical effects are listed as possible duplicates), `binary_only_if` (a percentage counts events only for participants). **Synthesis:** a review with a plan is written per pooled group (`SYNTH_POOLED`: the pooled result and that group's rows) plus one call for what was not pooled (`SYNTH_UNPOOLED`: studies by direction); a statement keeps its pooled result (`pooled`), which its check and repair see; the whole extraction table is no longer sent in one prompt (it was 907,000 characters here). The single-call prompt no longer names PK findings. **Report:** the pooled table in `report.md`, the forest plots in `report_evidence.html`. **2026-11-11, without model calls:** medians with quartiles or range are converted to mean and SD (Wan 2014; 25 more rows used); `exclude` rules (46 rows of animal experiments reported inside included papers had been placed in the human tiers); `risk_of_bias_high` can name domains (the overall rating was "high" for 142 of 172 studies because dose and model relevance count like bias; on the four internal-validity domains 18 of the 64 studies in the analysis are high, so the sensitivity analysis means something); a statement's check and repair read exactly what it was written from (`basis`) - the first run had shown the check less than the writer, every statement was faulted and repaired by the synthesis writer ($14 lost); `pooled_sentence` writes a group's pooled finding by rule; the estimate measures input sizes on the review's own papers and counts a grouped synthesis with its checks and repairs; Data extraction has Read figures and selectable Extract, Synthesis has the pooled table with forest plots. **Figure estimates checked by eye against the page images: 24 rows in 8 studies, all 24 values matched the plot**; one comparator was wrong (Richards 2025, Fig 4e: the TNFα row was compared with the untreated control; corrected). The 56 statements of the aspirin review were brought to the recomputed results by rule (pooled findings) and by hand (the rest). **2026-11-25, without model calls:** a pooled statement follows the analysis by rule (`synthesis.refresh_pooled`, the engine's `rederive` for a statement with `pooled`): one that quotes the estimate is rewritten as `pooled_sentence`, one that does not keeps its words with the new `pooled` and `basis`, both are checked again, a group no longer pooled gets a flag, a statement a person edited gets a flag instead of a rewrite; a rewording when a new study is taken in keeps the statement's group (it was dropped before); operation `synthesis.refresh_pooled` for after a plan change. `columns.change` leaves changes from baseline out of a ratio of means (aspirin review: 19 rows had been used, 12 in pooled groups; PlGF in pregnant women 1.47 (0.74-2.92), 8 studies -> 1.55 (0.69-3.49), 7; placental morphology 0.99 -> 0.98, 6 -> 5 studies; three groups of `other` fell below 3 studies, 23 -> 20 pooled groups); the plan of the aspirin review has it, and its statements were brought to the new analysis by rule (S5 and S11 rewritten, S6 and S12 given the new basis, S41-S46 flagged: their groups are no longer pooled; S47-S52, the groups not pooled, still rest on the earlier plan). **Rows that merge analytes (agreed 2026-11-25):** a ratio of two analytes is its own group, whatever family it was extracted under (refine with `replace: true`: sFlt-1/PlGF ratio from 31510056, 32285820, 33940641 and 39342247, which had been in sFlt-1, other protein and other; prostacyclin/thromboxane and its inverse kept apart; activin/follistatin, activin/FSTL3, Bcl-2/Bax), and a composite outcome is its own clinical group (26597741, 38461094; it had been in preterm or early preeclampsia and other). The new sFlt-1/PlGF ratio group pools 3 studies (0.41); sFlt-1 in pregnant women is 3 studies now (0.37); 21 groups pooled. The statements were brought to the analysis by rule (S21, S33, S39 rewritten; S22, S34, S40 a new basis; S58 written for the new group; S45-S46 flagged: their group is gone); a newer refresh flag replaces an older one. Phospho/total ratios (already grouped as phosphorylation) and Doppler indices (O/E, S/D) are left as they are; a row giving two doses (33348283: 10 and 1000) stays (one effect per study averages its rows anyway). Not checked yet: the statements rewritten, written or given a new basis. The report of this review was 59 MB in one page (Appendix C, every eligibility decision of 6,860 records: 43 MB; Appendix A with each study's source text: 14.5 MB) and browsers could not render it: `report.split_report` now writes a report over 4 million characters as a main page (1.1 MB here, with the pooled table and forest plots after the synthesis) and appendix pages of about 2 MB in `report_parts/`, with links between pages kept; the interface serves the same pages (`/report`, `/report_parts/<page>`), built once per version of the store. | built 2026-11-10, checked 2026-11-11 |
| J6 | **Figure-only results** (`sragent/figures.py`, `extract.read_figures`): the PDF page that carries a row's figure is shown to the extraction model with that figure's rows; what it reads goes only into empty columns, each listed in `row["estimated"]` (study page: ≈ and "estimated from Fig N"; CSV: `estimated_from_figure`). Pilot 2026-11-10 on 3 PDFs: 27 of 28 figure rows read for $0.15; direction agreed with the text in all; one page (Fig 3 of 31004367, 7 rows) checked by eye and matched. Limits: studies whose text came from PMC without a PDF are skipped (56 of 179 have no PDF of their own); small panels of dense figures are less precise; a row that merges several analytes is not read. Not yet: run automatically after extraction (a pipeline setting), fetch missing PMC PDFs. | built; run on the aspirin review: 132 figure calls, 260 rows hold estimates |

## Order

**A → B → C → D → E → F → G → H → I**; J ran alongside: J1-J6 done. A to I are done: 24 and 25 measured and off (no gain), I not yet run on the real services.

What is left (checked 2026-12-03):

- Chunk I on the real services: one screening batch and one live call with a reply shape on each of the openai and gemini providers (cents; cost first).
- J6: figure reading runs only when asked (Data extraction → Read figures), not after extraction by a setting; PMC PDFs for studies whose text came without one are not fetched.
- The planning stage of the report for readers (07): designed, not built. The aspirin review's `report_plan.yaml` passes its check against the current analysis (21 pooled groups).
- In the aspirin review, items 2 and 3 above (S41-S46 for a person; writing the synthesis again for S47-S52).

| Dependency | Why |
|---|---|
| N1 before 3 | Resume after a budget stop needs jobs that save as they go |
| N3 before synthesis in a live run | Confirming risk of bias after a synthesis exists would trigger paid revisions |
| 5 before N7 | Newly included studies show their extraction and risk-of-bias cost |
| 29 before 17 | The default verifier is chosen from the comparison |

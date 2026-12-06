# The SRAgent pipeline

How a review runs, stage by stage, as the code does it today (checked against the code on 2026-12-06). For setup,
the web interface and the commands, see [GUIDE.md](../GUIDE.md); for every setting with its default, see
[configs/README.md](../configs/README.md). This document says what each stage reads, how it decides, what it writes,
where a person comes in, and what brings its outputs up to date when something upstream changes.

Contents

1. The review at a glance
2. The store and the dependency graph
3. The stages
4. Cross-cutting flows: people, updates, feedback, budgets
5. Models: roles, what each one sees, tools
6. Where the code is

---

## 1. The review at a glance

Ten stages, in this order (`sragent/stagespec.py` is the one list; `sragent/pipeline.py` runs it). Every stage
skips work that is already done, so a run that stopped continues where it stopped.

| # | Stage (key) | Page in the interface | Model roles | Writes |
|---|---|---|---|---|
| 1 | `protocol` | Protocol | writer | `protocol`, `crit:<id>` |
| 2 | `search` | Search | writer | `search`, `rec:<rid>` |
| 3 | `screen` | Title/abstract screening | writer, verifier | `screen:<rid>` |
| 4 | `retrieve` | Full texts | none | `ft:<rid>`, `pdf:<rid>` |
| 5 | `eligibility` | Full-text screening | writer, verifier | `elig:<rid>` |
| 6 | `snowball` | Citation chasing | writer | new `rec:<rid>` (then screened as above) |
| 7 | `extract` | Data extraction | writer, verifier | `ext:<rid>` |
| 8 | `rob` | Risk of bias | writer, verifier | `rob:<rid>` |
| 9 | `synthesis` | Synthesis | writer, verifier | `syn:S<k>`, `meta/` |
| 10 | `report` | Report | none | `report`, report files |

Feedback and the revisions it starts have model cells of their own (`models.feedback.*`) but are not a stage.

```mermaid
flowchart TD
  Q[question + eligibility text] --> P[1 protocol: PICO, atomic criteria, key concepts, risk-of-bias domains]
  P -->|person approves or edits| S[2 search: PubMed query, records, duplicates removed]
  S --> R{screening rules}
  R -->|excluded by rule| X1[excluded, with the rule]
  R --> TA[3 title/abstract: each criterion answered, decision by rule]
  TA -->|exclude| X2[excluded]
  TA -->|forward| FT[4 full texts: your PDF, Europe PMC, open-access copy]
  FT -->|none or unreadable| REQ[requested from the team]
  FT --> EL[5 full-text screening: same rule on the paper]
  EL -->|include| INC((included))
  EL -->|exclude| X3[excluded]
  EL -->|undecided| PER[verifier, then a person]
  INC --> SB[6 citation chasing: references and citing papers] --> R
  INC --> EX[7 extraction: values and result rows with their sentences]
  EX -->|eligibility doubt| EV[verifier reads the paper] -->|agrees| X3
  EX --> RB[8 risk of bias: draft per domain]
  EX --> MA[pooling by code: effect sizes, random effects]
  RB --> MA
  MA --> SY[9 synthesis: statements per pooled group, checked and repaired]
  SY --> RP[10 report: evidence-linked report, report for readers]
```

Two run settings shape the whole review: `pipeline.human_mode` (`agent_only`: people only supply full texts;
`human_in_the_loop`: people also decide, edit, confirm and approve) and `budget` (a total and a limit per stage).
Both are explained in section 4.

---

## 2. The store and the dependency graph

**Nodes.** Everything the review produces is a node in `store.json` (`sragent/store.py`): `id`, `type`, `data`,
`depends_on`, `dep_versions`, `evidence`, `status` (`active`, `excluded`, `retired`, `superseded`), `version`,
`history` (every earlier version) and `flags`. Every change is also appended to `store_changelog.jsonl` with its
actor, reason, the operation that made it and the earlier changes that caused it (`caused_by`). A node's id
names its study where it has one (`ext:31003963`; the PMID when there is one, else a stable hash).

**Settings are nodes too.** The question, the eligibility text, the screening rules, the record source, the people
mode, the full-text-unclear policy, the pooling plan and one node per extraction item and per risk-of-bias domain
(`cfg:*`, `field:*`, `dom:*`) are written from the run file at every start; a node's version changes only when its
value does. Settings that define a review are fixed once it has started (`config_lock.py`): an edit stops the run
until it is set back, moved to a new run file or accepted on purpose (`sragent accept-config`).

**Review state as nodes** (`state.py`): the protocol's approval, the search strategy the team confirmed, the
included set (`cohort`), the studies the synthesis has taken in (`synthesis_scope`), citation chasing, full-text
requests (`pdf:<rid>`), the last application of the screening rules, and what each stage audit has read.

**What each node type depends on** (`graph.TYPES`; a test checks that every node written has exactly these edges):

| Node | Depends on | Brought up to date by |
|---|---|---|
| `protocol` | `cfg:question`, `cfg:seed_eligibility` | a person (re-planning is never automatic) |
| `crit:<id>` | `protocol` | the protocol |
| `search` | `protocol`, `cfg:records`, the confirmed strategy | a person (a new search means a new run folder) |
| `rec:<rid>` | `search` | input; never out of date |
| `screen:<rid>` | `rec`, `protocol`, `crit:*`, `cfg:screening_rules` | re-assessing only the criteria that changed, or re-deriving the decision by rule |
| `ft:<rid>` | `rec` | retrieval |
| `elig:<rid>` | `screen`, `ft`, `protocol`, `crit:*`, `cfg:fulltext_unclear` | re-assessing changed criteria; screening again on a new text |
| `ext:<rid>` | `elig` (or `screen`), `ft` or `rec`, `field:*`, `cfg:question` | extracting again (a person's edited values are kept) |
| `rob:<rid>` | `ext`, `ft` or `rec`, and the domains: `dom:*` and `cfg:rob_tool` (written in the topic file) or `protocol` (drafted with it) | assessing again (a confirmed assessment is kept) |
| `syn:S<k>` | `ext` and `rob` of the cited studies, `cfg:question`, `cfg:meta_analysis` | by rule (a pooled statement) or a revision (the others) |
| `report` | the active statements | rendering |

**Out of date is a comparison.** Each edge records the dependency's version when the node was computed
(`dep_versions`). A node is out of date when a dependency was retired or is gone, or when **the part of it this node
reads** changed since that version (`graph.READS`):

| Reader ← input | The part read |
|---|---|
| search, strategy ← protocol | question, PICO, key concepts (not the criteria) |
| screening, full text, extraction, risk of bias ← record | title, abstract, publication types, DOI, PMCID, year, authors (not journal or pages) |
| risk of bias ← extraction | the values and the rows (not their located sentences) |
| synthesis ← extraction | the values, quotes and rows |
| synthesis ← risk of bias | the overall rating and each domain's judgment (not a confirmation) |
| risk of bias ← protocol | the risk-of-bias tool and domains |
| every other reader ← protocol | everything but the names of criterion groups and the risk-of-bias part |

So editing a criterion's wording leaves the search and the risk of bias current, changing a risk-of-bias domain
leaves every screening decision current, naming a criterion group changes nothing, and confirming
a risk-of-bias draft without changing a rating leaves the statements current. `sragent status` counts what is out of
date; `graph.stale_reasons` says why.

**Pinned.** A node a person decided, confirmed or edited (`human_decision`, `human_confirmed`, `edited`) is never
overwritten by the agent. An update reads it again where that helps (the fresh assessments are shown beside the
person's decision) and keeps the decision.

**Two kinds of notice.** A *flag* is stored on a node and records an event: a self-check's verdict, an eligibility
doubt, a stage audit's finding, feedback the agent disputed, a statement whose group is no longer pooled. A
*derived note* (`attention.py`) is read off the graph each time and holds exactly while its state holds: a
full-text decision still undecided, a record included by the unclear policy, an agent's reading that differs from a
person's decision, a confirmed assessment whose full text changed, outputs out of date with a person's edit.
Evidence markers (a value with no sentence, a number not found as written, a term a vocabulary does not list) are
shown beside the value and are neither.

---

## 3. The stages

Each stage below gives: what it reads, what it does, what it writes, where a person comes in, the settings that
change it, and what makes its outputs out of date.

### 3.1 Protocol (`stages/planning.py`)

- **Reads:** the topic's question and eligibility text, and the risk-of-bias tool it names, if any.
- **Does:** one call to the protocol writer (`PLAN`) turns them into PICO, atomic criteria and key concepts, and,
  when the topic file writes no `rob_domains`, the risk-of-bias tool and its domains (`PLAN_ROB`): the tool the topic
  names, or one the agent chooses for the study designs the criteria admit (RoB 2, ROBINS-I, Newcastle-Ottawa,
  QUADAS-2, or a custom set), each domain written as the question the assessor answers. Each
  criterion has a type (`inclusion`, `exclusion`, `practical`) and a stage (`title_abstract` or `full_text`).
  Inclusion criteria that are alternatives share an `any_of` label and may have a group name (a label for people).
  Practical criteria (access, language) are left to people. Drug and disease key concepts are looked up in RxNorm,
  PubChem, ChEMBL and MONDO; the validated synonyms feed the search and every screening prompt.
- **Writes:** `protocol`, one `crit:<id>` per criterion, and `protocol.yaml` as an export.
- **A person:** approves the protocol, asks the agent for a change in plain words (`protocol.revise`, one call to
  `PLAN_REVISE`), or edits criteria in place (`protocol.edit_criteria`, no model call). A hand edit of
  `protocol.yaml` is applied only by `protocol.import_file` (`sragent rescreen`); a run stops and asks for it.
  Every change is recorded as the team's judgment and asks for approval again; it is refused in agent-only mode.
  The risk-of-bias tool and domains are approved with the criteria and changed on the same card, by hand
  (`protocol.edit_rob`, no model call) or by asking the agent; nothing is screened on them, so such a change keeps
  the approval and re-derives no decision. Domains written in the topic file are the review's instead: the protocol
  then has none, and they are changed in the topic file (Data extraction, Data items and quality domains).
- **After a change:** rule-only decisions are re-derived at once (free). Screening decisions are re-assessed on the
  criteria that changed only, by the next run or "Update now". `pipeline.reassess_excluded` decides whether
  excluded records are re-assessed too: `all` (every one) or `needed` (only those that some answer on the changed
  criteria could bring back). The preview shows both counts and costs.
- **A fixed protocol** can be given instead (`topic.protocol_file`).

### 3.2 Search (`stages/search.py`)

- **Reads:** the protocol's question, PICO and key concepts, with their validated synonyms.
- **Does:** the search writer drafts a PubMed query (`SEARCH_QUERY`); with a query the team confirmed, that one runs
  instead. PubMed returns the hits; the records are fetched; duplicates are removed by PMID, DOI and near-identical
  title. Records PubMed returns in a form that is not an article (book chapters) are counted and removed with a
  reason. Record sources: `pubmed` (live), `synergy` (benchmark: records and known answers; the agent's own query
  still runs so its recall can be measured) or `file` (your JSONL).
- **Writes:** `search` (query, translation, counts, who chose the query) and one `rec:<rid>` per record. Known
  answers of a benchmark go to `eval_private/gold.json` only, never into the store or a prompt.
- **A person:** on the Search page before the search runs, sees the agent's query and five alternatives with their
  PubMed counts (`SEARCH_VARIANTS`), asks for changes in plain words (`SEARCH_REFINE`), works one out with the agent
  trying queries on PubMed (`SEARCH_SESSION`, tools `pubmed_count` and `pubmed_sample`), counts any query, and
  confirms one. With `pipeline.confirm_search` the run waits for that confirmation: the first run that reaches the
  search drafts the agent's query and the five alternatives (two calls) and stops; the next run after a query is
  confirmed searches with it.
- **Settings:** `records.pubmed_retmax`, `records.maxdate`; `pipeline.max_records` samples a benchmark (every known
  answer kept; refused for real reviews).
- **After a change:** a new search is a person's call and needs a new run folder; the search is never redone in place.

### 3.3 Title/abstract screening (`stages/screening.py`, `rules.py`)

1. **Screening rules first, no model call.** Empty records, conference and meeting abstracts, errata, editorials,
   reviews (a topic option), records with no abstract whose title names none of the key concepts, and, for records
   found by citation chasing, publication after the search's end date. Each exclusion carries its rule and reason, never overrides a person and can be restored
   (`screen.restore_rule_exclusion`).
2. **Each criterion answered.** The writer (`SCREEN`) reads the title, year, journal, publication types and
   abstract, and answers every criterion of this stage with `met`, `not_met` or `unclear`, a one-sentence reason
   and the ids of the sentences it relied on. A criterion it leaves out counts as `unclear`. Its own overall answer
   is kept (`llm_decision`) but does not decide.
3. **The decision follows a fixed rule** (`rule_decision`): exclude when an inclusion criterion is not met or an
   exclusion criterion is met; otherwise forward. A group of alternatives is met when any member is met and fails
   only when every member fails. A group with an alternative that is read only at the full text cannot fail here:
   the record goes forward. Nothing is included at this stage.
4. **Second reading** (`pipeline.verify_screening: all`): the stage's verifier reads each agent exclusion; a
   disagreement forwards the record to its full text, which decides. By default it reads blind
   (`verify_screening_blind: true`): the record and criteria, not the screener's answer.
5. **Stage audit** (`pipeline.stage_audits: [screen]`, off by default): the verifier looks across the agent's
   exclusions in batches for records that may be eligible (`AUDIT_SCREEN`); each suspect gets the second reading.

- **Writes:** `screen:<rid>` with the decision (`forward` or `exclude`), the criteria it rests on (`because`),
  every assessment with its located sentences, and the verifier's reading when there was one.
- **Batches:** with `pipeline.batch_stages: [screen]` the calls go through the provider's batch API at half price.

### 3.4 Full texts (`stages/fulltext.py`, `pdf.py`, `docparse.py`; no model calls)

Every forwarded record needs its full text. In order:

1. your file in the full-text folder: `<rid>.pdf` or `<rid>.txt` (supplements `<rid>_supp1.pdf` are appended);
2. Europe PMC open-access full text (JATS XML); NCBI's PMC copy when Europe PMC answers with server errors;
3. a legal open-access copy found by Unpaywall (needs `contact_email`), then OpenAlex, repositories first;
4. otherwise the study is "not retrieved" and its PDF is requested (`pdf:<rid>`, `fulltext/needed_pdfs.csv`).

- **Reading a PDF:** Azure Content Understanding when it is configured, else pdftotext. A PDF whose text layer is
  under 1,500 characters is a scan and is read by local text recognition (pdftoppm at 300 dpi and tesseract); the
  result is kept in `fulltext/.parsed/`. The text keeps page markers, so evidence reads "s45 · Page 3". The whole
  text is stored (`max_stored_chars`); prompts take it packed by section (results, tables and methods first;
  references and acknowledgements dropped; what was left out is marked).
- **Is it the right paper?** A PDF whose first pages (or its own document title) do not carry the study's title is
  another paper: it is not used and the study stays requested (`fulltext.title_on_page`).
- **Files you add later** are found by their content (`fulltext.added_files`), shown on the Overview and the Full
  texts page, and read at the next full-text screening. A file whose name matches no forwarded study is listed as
  ignored. A replaced file is read again and makes the study's full-text decision out of date.
- **A failed request** (Europe PMC or NCBI errors after retries) is recorded on the text (`fetch_error`) and asked
  again at the next run.
- **A person:** adds PDFs, declares a full text not obtainable (`retrieve.declare_unobtainable`), asks for a better
  copy (`retrieve.request`), or decides without it (`retrieve.decide_without`). A person's inclusion of a study
  without a full text waits for the full text.
- **Writes:** `ft:<rid>` (the text, where it came from, the parser) and what the agent fetched as files in
  `fulltext/auto/`.

The four outcomes are kept apart everywhere: **not retrieved**, **unreadable file**, **undecided** after the full
text, **excluded**.

### 3.5 Full-text screening (`stages/screening.py`)

- **Reads:** the full text, packed to `pipeline.fulltext_screen_chars`, and every criterion.
- **Does:** the same prompt and rule as title/abstract screening, now with the full-text criteria and the outcome
  `include`, `exclude` or `awaiting` (undecided). At this stage `unclear` is allowed only when the paper does not
  report what a criterion needs; an answer the code can settle is settled and the model's answer is kept beside
  it (`settle`):
  - an inclusion criterion the paper reports but the model left unclear is not met;
  - an exclusion the paper gives no sign of does not apply;
  - a group of alternatives of which the paper reports none is not met.
- **Undecided records:** `pipeline.fulltext_unclear` decides what happens to a record still undecided: `await` (a
  person decides), `include` or `exclude` (marked as decided by the policy).
- **Second reading** (`pipeline.verify_screening`), each level reading what the one before it reads and more:

  | Level | The verifier reads |
  |---|---|
  | `off` | nothing |
  | `pending` | full-text decisions the screener could not make |
  | `conflict` | also those its own overall answer disagrees with |
  | `full_text` | every full-text decision |
  | `all` | also every title/abstract exclusion by the agent |

  Agreement is recorded. On an undecided record the verifier's decision stands ("included (verifier)"). A
  disagreement on a decision makes it undecided for a person, who sees both readings; in agent-only mode the
  `fulltext_unclear` policy applies, flagged. A decision a person made is never read again.
- **A person:** decides undecided studies in the eligibility table (`eligibility.decide`, `decide_many`); a
  suggestion is pre-filled by the same rule.
- **Writes:** `elig:<rid>`, which from then on is the study's decision node (`selection.py` combines the two).

### 3.6 Citation chasing (`stages/snowball.py`; `pipeline.citation_chasing`)

For every included study, the papers it cites and the papers citing it (OpenAlex, else NCBI links), within the
search's end date. Records already in the review are only marked as also found this way. New papers pass a
deterministic filter (the title or abstract names an intervention concept or a synonym) and then go through the
whole route above: rules, title/abstract, full text. A record found this way carries `found_via`.
`citation_chasing_rounds` repeats it on what it found.

### 3.7 Data extraction (`stages/extraction.py`, `rows.py`, `figures.py`, `terms.py`)

- **Reads:** the paper, packed to `pipeline.context_chars`; the extraction items of the topic; the question; the
  full-text criteria (for doubts). A longer paper is read in consecutive parts with the same sentence ids, and
  values that differ between parts are merged in one more call (`EXTRACT_MERGE`).
- **Does** (`EXTRACT`): every item gets a value and the ids of the sentences behind it (up to 8, anywhere in the
  paper). The code then checks the evidence:
  - an id is resolved by lookup, so a location cannot be invented;
  - a number in a value that is in no cited sentence but in exactly one sentence of the paper gets that sentence
    cited; one found nowhere, in any written form, is marked "not found as written";
  - distinctive terms are treated the same way;
  - a value with no sentence at all is flagged; the other checks are markers beside the value.
- **Rows items** (`kind: rows`) give one row per result (outcome, comparison, dose, time point), each with its own
  sentences. The model copies numbers as written and computes nothing. A value off a column's list is kept and
  marked. A result shown only in a figure is a row with source `figure` and no numbers.
- **Figures** (`extract.read_figures`, run when asked): the PDF page with the figure is shown to the extraction
  model with that figure's rows (`FIGURE_READ`); what it reads fills only empty columns and is marked as an estimate
  (`row["estimated"]`, ≈ on the study page, `estimated_from_figure` in the CSV).
- **Terms:** drug and disease values are looked up in RxNorm, PubChem, ChEMBL and MONDO (`pipeline.validate_terms`);
  the result is a marker, not a flag.
- **Eligibility doubt (the upward check):** extraction reads the whole paper and may say the study fails a
  criterion. The eligibility stage's verifier then reads what the extraction read, with the claim and the screening's
  answer (`ELIGIBILITY_VERIFY`), and settles it:
  - the verifier finds the study eligible: it stays included (two readings against one), recorded;
  - the verifier agrees on an agent's decision: the study is excluded ("extraction + verifier") and its outputs are
    set aside;
  - the verifier agrees on a person's decision: the decision stands and the person is asked (keep, exclude, or
    screen again).
- **Stage audit** (`stage_audits: [extract]`): the extraction verifier looks at each item's values across the studies
  (a rows item within each outcome group, `AUDIT_EXTRACT`) and reads each suspect against its paper
  (`AUDIT_EXTRACT_VERIFY`). A value the paper reports is recorded as checked; one it does not report is a flag for
  a person. No value is changed.
- **Evidence locator** (`pipeline.evidence_locator`, off: no gain on the benchmark): the extractor may look up
  sentences anywhere in the paper before it answers (tools `find_sentences`, `read_section`).
- **A person:** edits values (`extract.edit_values`); an edited value survives any later extraction (the fresh one
  is kept beside it). `extract.studies` extracts chosen studies only.
- **Writes:** `ext:<rid>`, and `meta_rows.csv` with every row of every included study.
- **Extracting again** (a new full text, a changed item): the rows are written afresh, so figure estimates cannot be
  matched to them and are dropped; the extraction records how many (`figure_readings_dropped`) and Read figures
  must be run again.

### 3.8 Risk of bias (`stages/rob.py`)

- **Reads:** the paper, the domains (the topic file's, or the protocol's: `rob.definition`) and the extracted values.
- **Does** (`ROB`): a judgment per domain (`low`, `some_concerns`, `high`, `unclear`) with a rationale and sentences,
  an overall rating, and the agent's own doubts. A draft has a reason for a second look when the agent doubted a
  domain, when a low or high judgment cites no sentence, or when the overall rating is milder than a domain.
- **Second look** (`pipeline.verify_rob: flagged`): the verifier reads the source, the draft and the reasons
  (`ROB_VERIFY`) and settles them; its judgments replace the draft's, and the agent's are kept beside them. A draft
  it cannot settle goes to a person. Drafts without a reason stay drafts a person may confirm.
- **A person:** confirms drafts (one or many), changes domains, or asks the agent to assess again with a note. A
  confirmed assessment is never drafted again; when its full text changes, a derived note says so.
- **Writes:** `rob:<rid>`.

### 3.9 Synthesis (`stages/synthesis.py`, `meta.py`)

**With a pooling plan** (`topic.meta_analysis`):

1. **Pooling by code, no model call** (`meta.analyse`). For each combination of the plan's `group_by` dimensions:
   - effect sizes: log ratio of means, or log risk ratio from events;
   - one effect per study and group (its rows averaged);
   - random effects (DerSimonian-Laird) with the Hartung-Knapp interval, I², and a prediction interval from five
     studies on;
   - sensitivity analyses without figure estimates and without studies at high risk of bias;
   - rows that cannot be used, counted by reason.

   Unlike quantities are never pooled together: a blood level, a tissue level and a transcript are separate groups
   (the plan's `classify` and `refine` rules), and change scores are left out of a ratio of means. A group is pooled
   from `min_studies` studies. Written to `meta/`.
2. **Statements per pooled group** (`SYNTH_POOLED`): the writer sees that group's pooled result, its studies' effects
   and rows, and their risk of bias, and nothing else. One more call covers the groups not pooled (`SYNTH_UNPOOLED`:
   studies counted by direction). Each statement keeps what it was written from (`basis`).
3. **A pooled group's sentence by rule:** a group without a statement gets one written by rule (`pooled_sentence`).
   It says when the interval includes no effect and how many studies the high-risk-of-bias sensitivity analysis leaves out, by its rule in words (`columns.risk_of_bias_high`; with domains, not the overall rating).

**Without a plan:** one call (`SYNTH`) over the extraction table and the risk-of-bias ratings; statements one claim
at a time, at most six citations each.

**Every statement is then checked and repaired:**

- **Check** (`SYNTH_VERIFY`, the synthesis verifier): against exactly what it was written from; a statement that says
  something is absent is checked against every included study. It returns errors (a number, count, weight, dose,
  direction or study the data contradict or do not contain; abstract-only data presented as a full-text finding)
  and notes (scope broader than the data, omissions, wording, interpretation), with a verdict (supported,
  partially supported, unsupported) and overgeneralization yes/no. Only errors raise a flag for a person; notes are
  shown beside the statement. Checking again closes the check's earlier flag.
- **Repair** (`pipeline.repair_synthesis`): one round, for statements with errors. The writer fixes them against
  what the statement rests on now (`SYNTH_REPAIR`) and the statement is checked again; one with no supported
  version is retired; an error still found keeps its flag for a person. `repaired_from` keeps the original.
- **Citation guard, no model call:** an included study named in the text is added to its citations, and a citation
  of a study that is not included is dropped.

**When the data change:** a pooled statement follows the analysis by rule (`synthesis.refresh_pooled`, no model
call):

- a statement that quotes the estimate is rewritten from the new result;
- one that does not keeps its words and rests on the new result;
- both are checked again, and one the check finds an error in (its words no longer fit the new result) is
  repaired;
- a statement a person edited gets a flag instead of a rewrite, and so does one whose group is no longer pooled.

A newly included study is taken in by `SYNTH_INTEGRATE`, which sees only the studies with rows in the same outcome
groups (`related_studies`). A changed pooling plan makes the statements out of date with "write the synthesis
again" (`synthesis.write` with `rewrite`); `synthesis.verify` checks the statements not checked yet and repairs
those with errors.

`pipeline.wait_for_pdfs`: the first synthesis waits until every requested full text is supplied or declared not
obtainable. An existing synthesis is never held back.

### 3.10 Report (`stages/report.py`, `reportplan.py`, `figlib.py`; no model calls)

- `report.md`: the report alone (methods, PRISMA counts, tables, synthesis, references).
- `report_evidence.html`: the same review with its evidence, laid out to PRISMA 2020 and Cochrane conventions. It
  contains the flow diagram, the study tables, the risk-of-bias figure, the synthesis with numbered citations and the
  pooled table with forest plots. The appendices hold every statement with its check, every value with its located
  sentences, every criterion-level decision, the open flags and the revision history, with a *comment / ask the
  agent* box under each item. A report over 4 million characters keeps its main text there and puts appendices A and
  C on pages in `report_parts/`.
- `manuscript.html`, the report for readers, when `report_plan.yaml` exists beside the run file. The team writes the
  plan: key messages, sections, figures (evidence map, effect direction plot, pathway, dose plot, forest plots,
  risk-of-bias summary) and tables. Every number in it is a computed token (`{{pool:...}}`, `{{n:...}}`,
  `{{dir:...}}`, `{{dose:...}}`), so it follows the data. `reportplan.check` refuses citations of studies not
  included and pooled groups that do not exist or are ambiguous. The same data and plan render to the same bytes.

**What the reports state even when the answer is "not done":**

- The flow diagram adds up: what the query returned, the records that are not articles, duplicates, and each
  exclusion step.
- A synthesis whose check has not run says so; a sensitivity analysis that does not apply says so.
- A prediction interval is shown only from five studies on.
- Terms a reference vocabulary does not list are reported apart from the open flags.
- The methods describe the analysis that ran and name what was not done (reporting bias, GRADE, a second screener).
- `search.bibliography` completes journal, volume, issue and pages from PubMed for the reference list. It makes
  nothing out of date, because records are read for their content only.

---

## 4. Cross-cutting flows

### 4.1 People

| | `agent_only` | `human_in_the_loop` |
|---|---|---|
| Supply full texts, declare one not obtainable | yes | yes |
| Approve or change the protocol, confirm the search | no | yes |
| Decide eligibility, edit values, confirm risk of bias | no | yes |
| Send feedback, accept or reject proposals, re-run a step | no | yes |

Every human input goes to `provenance.jsonl` (`pdf_provision`, `human_judgment`, `annotation`, `config_change`)
and every decision to `human_decisions.jsonl`. In agent-only mode a judgment action is refused. Everything waiting
for a person is listed on **Needs you**, by stage; the item is decided on its stage page. The **Overview's Next
step** names the single most useful thing to do now.

### 4.2 Operations

Every change to a review is an operation (`sragent/ops`; `sragent op --list`), whether it comes from a stage page,
the study page, Needs you or the command line. It behaves and is logged the same way every time:

- a check of the people mode;
- one decision-log line and one provenance record under the operation's name;
- a save.

Anything that reaches other outputs is previewed first on a copy of the review (`ops.preview`, `impact.narrate`):
two sentences on what it changes and what it keeps, then the detail and the cost. One process writes a run folder at
a time (`.lease`); the interface queues a change made while a job holds it.

### 4.3 The update engine (`engine.py`)

One engine brings everything downstream of a change up to date, whatever the change was: a decision, an edited
value, a changed protocol, an accepted settings change, a new full text.

- **`plan`** lists what is out of date and what is missing, each with an action and an estimated cost, without a
  model call. The actions:

  | Action | What it does |
  |---|---|
  | `rederive` | the decision again by rule, or a pooled statement brought to the analysis |
  | `recompute` | read again, on the changed criteria only for screening |
  | `revise` | a statement the change reaches |
  | `retire` | the outputs of a study that left the review |
  | `reactivate` | a study included again |
  | `render` | the report |
  | `kept` | a person's output, or a change that needs a person (re-planning, a changed pooling plan) |
  | `current` | nothing to redo |

  Missing outputs are planned too: an included study with no extraction or assessment, a study the synthesis never
  saw, and new extraction items or risk-of-bias domains.
- **`execute`** runs the plan in dependency order, in rounds (at most four), until nothing is out of date, and
  renders the report last.
- **Where it runs:** on the live review for "Update now" and the next `sragent run`. For feedback, a re-run or a
  manual edit it runs on a copy, and the result is a proposal.
- **`update_policy.<kind>`** decides per kind of output whether an update is applied (`auto`), offered for
  acceptance (`propose`) or only listed (`manual`). A person's output is never overwritten, whatever the policy.

Long steps run in parallel through `Ctx.map` (`llm_defaults.concurrency`) and save every 90 seconds, so a stopped job
loses at most that much. Progress is written to `progress.json` for the interface. A model reply that cannot be
used skips that item (logged in `bad_replies.jsonl`); running the stage again retries it.

### 4.4 Feedback, re-runs and manual edits (`feedback.py`, `actions.py`)

**Feedback** on any output goes through these steps:

1. **split**, when it names several outputs or none (`DECOMPOSE`);
2. **locate** what it is about (`LOCATE`);
3. **verify** it against the source (`FEEDBACK_VERIFY`); unsupported feedback is refused and stays flagged;
4. **revise** the target (`FEEDBACK_APPLY`);
5. **propagate** through the graph: what depends on it, and the other outputs of the same study (`IMPACT`,
   `REVISE_DEPENDENT`). An exclusion removes the study from the synthesis; an inclusion extracts, assesses and
   integrates it;
6. **check** every revised output again, with one repair round (`SOURCE_CHECK`, `SYNTH_VERIFY`, `REPAIR`);
7. **audit** the whole review for statements that now contradict the data (`CONSISTENCY`).

It all happens on a copy and becomes a proposal. Accepting it is refused if any output it changes moved on in the
meantime. Feedback the agent cannot interpret becomes a question for the person. With `feedback.agent` (off: no gain
on the benchmark) the check may read any paper and any output (tools `find_sentences`, `read_section`, `get_output`,
`list_dependents`).

**A re-run** of one step for one study (screening, extraction, risk of bias), with any model and an optional note,
is a proposal too. The note goes only to that step's writer.

**A manual edit** never calls a model; it is a new version by `user`. When other outputs use it, Needs you asks
whether to propose updates to them or to mark them current.

### 4.5 Budget, batches and estimates

- **Budget:** `budget.total_usd` and a limit for every stage that calls a model, each a number or `unlimited`. A
  call runs only when both the total and its stage have room (`CostTracker.check`, before every call, retries
  included). A job that reaches a limit stops cleanly: exit code 3, `budget_stop.json`, and **Raise and resume**
  in the interface. Finished work is kept and the job continues where it stopped.
- **Batches** (`pipeline.batch_stages`) send a stage's per-record calls through the provider's batch API at half
  price, on the anthropic, openai and gemini providers (gemini needs the `google-genai` package). A batch holds only
  what the budget allows. A batch the budget cut short is collected, and the rest waits for the next batch. A stage
  whose model cannot batch says so in the log.
- **Estimates:** every model job shows its estimate first (`/api/run_estimate`, `estimate.py`). Each stage is priced
  with its own model and the long-context price where a prompt exceeds it. Sizes come from this review's own calls
  (three calls of a kind) or from defaults. The answer is "no model calls are expected" when nothing is left to do.
- **Cache:** every model and web answer is cached on disk (`.cache/`), keyed by the whole prompt, so asking again costs
  nothing and a changed prompt is never answered from the cache.

---

## 5. Models

### 5.1 Roles and how a model is chosen

- **Writer:** produces a stage's output.
- **Verifier:** gives the second reading of what has a reason for it: undecided or conflicting screening decisions,
  flagged risk-of-bias drafts, eligibility doubts, every synthesis statement, the checks after feedback, the stage
  audits.

`config.model_for(cfg, stage, role)` resolves `models.<stage>.<role>`, then `models.default.<role>`. A verifier with
no cell of its own is `models.default.writer`, not the stage's writer, so a stage written by a stronger model is
still read again by another one. Evaluation roles (`judge`, `judge2`, `reviewer`) come from `eval.models`. A model
picked in the interface for one job replaces that job's writers, never a verifier. A started stage's cells are
fixed. Every call is booked to its stage and role in `usage.jsonl`, with its prompt template and version.

| Stage | Writer prompts | Verifier prompts |
|---|---|---|
| protocol | `PLAN`, `PLAN_REVISE` | none |
| search | `SEARCH_QUERY`, `SEARCH_VARIANTS`, `SEARCH_REFINE`, `SEARCH_SESSION` | none |
| screen | `SCREEN` | `SCREEN_VERIFY_BLIND` or `SCREEN_VERIFY`; `AUDIT_SCREEN` |
| eligibility | `SCREEN` (full text) | the same second readings; `ELIGIBILITY_VERIFY` (doubts raised at extraction) |
| snowball | `SCREEN` for the records it adds | as screen and eligibility |
| extract | `EXTRACT`, `EXTRACT_MERGE`, `FIGURE_READ` | `AUDIT_EXTRACT`, `AUDIT_EXTRACT_VERIFY` |
| rob | `ROB` | `ROB_VERIFY` |
| synthesis | `SYNTH`, `SYNTH_POOLED`, `SYNTH_UNPOOLED`, `SYNTH_REPAIR` | `SYNTH_VERIFY` |
| feedback | `DECOMPOSE`, `LOCATE`, `FEEDBACK_APPLY`, `IMPACT`, `REVISE_DEPENDENT`, `SYNTH_INTEGRATE`, `REPAIR`, `CONSISTENCY` | `FEEDBACK_VERIFY`, `SOURCE_CHECK`, `SYNTH_VERIFY` |
| evaluation only | `INJECT_*` | `JUDGE_*`, `FIELD_JUDGE` (judges), `REVIEWER_TASK` (simulated reviewer) |

Every prompt is a named, versioned template in `prompts.py` (41). A template declares its inputs, and
`tests/golden/prompts.json` holds a fingerprint of each version, so a changed text needs a new version.

### 5.2 What each model sees

| Prompt | Sees |
|---|---|
| `PLAN` | the question, the eligibility text and, without domains in the topic file, the tool it names |
| `SEARCH_*` | the question, PICO and key concepts with validated synonyms; the current query and its count; your instruction |
| `SCREEN` | the stage's criteria, the synonyms, the record (title/abstract) or the packed full text |
| `SCREEN_VERIFY_BLIND` | the same as the screener, not its answer (the default) |
| `SCREEN_VERIFY` | the same plus the screener's answers and decision (`verify_screening_blind: false`) |
| `EXTRACT` | the question, the items, the full-text criteria, the paper (or one part) |
| `ELIGIBILITY_VERIFY` | the criterion, the screening's answer and reason, the extraction's doubt, what the extraction read |
| `FIGURE_READ` | the PDF page image, the figure's rows and the columns to fill |
| `ROB` | the domains, the extracted values, the paper |
| `ROB_VERIFY` | the same plus the draft and the reasons for a second look |
| `SYNTH_POOLED` | the question, one group's pooled result, its studies' effects and rows, their risk of bias |
| `SYNTH_UNPOOLED` | the groups not pooled with studies by direction, why rows were not used, the pooled groups' names |
| `SYNTH_VERIFY`, `SYNTH_REPAIR` | the statement and exactly what it was written from (all studies for an absence claim) |
| `SYNTH_INTEGRATE` | the new study, the related studies' extraction table, the current statements |
| `FEEDBACK_VERIFY` | the feedback, the output and its evidence |
| `AUDIT_*` | one item's values across the studies, or a batch of excluded records, and the criteria |

**Never in a prompt:**

- known answers of a benchmark;
- cost, budget and model names;
- who the person is;
- a person's decision itself (the code keeps it beside the fresh output);
- flags and evidence markers, except the reasons given to `ROB_VERIFY` and the check results given to the repair
  prompts.

**Your own text that enters prompts:** the eligibility text, instructions for the protocol and the search, a re-run
note (only to that step's writer), feedback and comments sent to the agent, supplied PDFs and supplements, and the
item and domain descriptions of the topic file, and the risk-of-bias domains as the team approved or changed them. A study read only from its abstract is marked "(abstract only)" in
what the synthesis writer and check read.

### 5.3 Tools a model may call (`tools.py`)

A request may call read-only tools before it answers (`LLM.chat_tools`). After eight calls the model is asked for its
answer without tools. Every step is a call that is checked against the budget, and what was called is kept with the
output. Only the anthropic provider calls tools; another provider gets the prompt alone.

| Tools | Used by | Setting |
|---|---|---|
| `find_sentences`, `read_section` | extraction (evidence locator) | `pipeline.evidence_locator` (off) |
| `find_sentences`, `read_section`, `get_output`, `list_dependents` | the feedback check | `feedback.agent` (off) |
| `pubmed_count`, `pubmed_sample` | the search planning session | Search page, "Work it out on PubMed" |

### 5.4 External services (no model)

| Service | Used for | Needs |
|---|---|---|
| NCBI E-utilities | the search, record details, citation links (fallback), PMC text when Europe PMC fails, bibliography | `contact_email`, `ncbi_api_key` (optional) |
| Europe PMC | open-access full text (JATS), supplements list | none |
| Unpaywall, OpenAlex | open-access copies; OpenAlex also the citation graph | `contact_email`; `openalex_api_key` (optional) |
| RxNorm, PubChem, ChEMBL, MONDO (OLS4) | key concepts and extracted drug and disease terms | none |
| Azure Content Understanding | PDF parsing with sections, tables and figure descriptions | its endpoint and key (optional) |
| poppler (pdftotext, pdftoppm, pdfinfo), tesseract | PDF text, page images, scans, a PDF's own title | installed locally |
| Crossref, SYNERGY | benchmark records only | none |

Web answers are cached like model answers.

---

## 6. Where the code is

| Concern | Code |
|---|---|
| Stage list, roles, run order | `stagespec.py`, `pipeline.py` |
| Store, graph, out-of-date rule, review state | `store.py`, `graph.py`, `state.py`, `selection.py`, `attention.py` |
| Stages | `stages/planning.py`, `search.py`, `screening.py`, `fulltext.py`, `snowball.py`, `extraction.py`, `rob.py`, `synthesis.py`, `report.py` |
| Screening rules, terms, evidence | `rules.py`, `terms.py`, `evidence.py` |
| Rows, figures, pooling, audits | `rows.py`, `figures.py`, `meta.py`, `audit.py` |
| Report for readers | `reportplan.py`, `figlib.py` |
| Updates, operations, previews | `engine.py`, `ops/`, `impact.py`, `sync.py` |
| Feedback, edits, re-runs | `feedback.py`, `actions.py` |
| People and settings | `provenance.py`, `todos.py`, `settings.py`, `config.py`, `config_lock.py` |
| Models, prompts, tools, cost | `llm.py`, `prompts.py`, `schemas.py`, `tools.py`, `estimate.py`, `context.py` |
| Interface | `ui/server.py`, `ui/stagepage.py`, `ui/static/` |

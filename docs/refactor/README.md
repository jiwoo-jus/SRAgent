# SRAgent refactor dossier

The record of the refactor: the issues found, the plan that removed them, and the work after it. How the pipeline
works now is described in [docs/pipeline.md](../pipeline.md); how to use it, in [GUIDE.md](../../GUIDE.md).

| Document | What it answers |
|---|---|
| [03 · The inconsistent flows, with their reasons](03-inconsistencies.md) | Written 2026-11-05 against commit `59eea5d`: 112 issues, each with evidence and the reason it existed; ten root causes and the part of the plan that removes each. The checklist the refactor worked through. |
| [04 · The refactor plan](04-refactor-plan.md) | The five rules, the canonical vocabulary, the target pipeline interface and graph, the operations layer, the stage-page template and the dependency preview, model roles, agentic upgrades, the migration phases with the status of each, decisions taken. |
| [06 · Update plan after the refactor](06-update-plan.md) | Added 2026-11-10. The work after phase 5 in build order (engine fixes, budgets, page fixes and the full-text flow, settings, rest of phase 5, phase 6, checks, the openai and gemini providers), with the status of each item and what is left. |
| [07 · A report planned with the team](07-report-planning.md) | Added 2026-11-16. The report for readers: report plan, figure library, renderer (built); the planning stage in which the agent proposes the plan with the team (designed, not built). |

Reading order: 03 §1 (the ten reasons) → 04 §0-§1 (rules and vocabulary) → 04 §9 (decisions) → the rest of 04 →
06 (what was built after, and what is left).

Conventions: in 03, `file.py:NN` references point at commit `59eea5d` and stage keys are the ones of that time
(`plan`, `fulltext`, `synthesize`); 04 uses the keys the code has now (`protocol`, `retrieve`, `eligibility`,
`synthesis`). Diagrams are Mermaid (GitHub renders them; VS Code needs a Mermaid preview extension).

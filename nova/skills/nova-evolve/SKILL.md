---
name: nova-evolve
description: Prepare a controlled NOVA harness configuration experiment.
---

# nova-evolve

Use approved local task observations from nova metrics and nova learn. Distinguish symptoms from root causes. Draft independent development and holdout tasks with pinned Git baselines, explicit acceptance criteria, trusted checks, and protected test paths. Obtain user approval of actual commands, provider access, data, and budget. Use nova evolve plan to produce an inspectable JSON plan (no model calls). Do not fabricate outcomes or approval hashes. The human should run nova evolve run, promote and rollback from their own terminal. Never change security policies, tests, budgets, or production code to win a benchmark. Do not use holdout results for iterative tuning; prepare fresh holdouts for later experiments. Config-only evolution is implemented; autonomous source/skill rewriting is not.

NOVA v1.5: compare matched historical task contracts with `nova compare-traces BASELINE_FOLDER CANDIDATE_FOLDER`. Real evolution trials now report observed usage coverage; do not compare incomplete token or cost totals as if complete. The default search reward and promotion use verified outcomes and elapsed time; v2.0 supports an explicit complete-usage token objective, not a cost estimate objective.

NOVA v2.0: inspect `nova evolve registry` and `nova evolve propose --repo .` for the closed runtime module registry and failure-associated hypotheses. Use `nova evolve plan --suite PATH --modules` to compare module compositions with unchanged routing knobs. Add `--objective tokens` only when provider usage coverage is expected to be complete. Human approval is required for benchmark execution and promotion; the module registry does not accept generated instructions, executable code, new tools or arbitrary skills. Treat hypotheses and small-sample gains as provisional; prepare fresh holdouts for subsequent experiments.

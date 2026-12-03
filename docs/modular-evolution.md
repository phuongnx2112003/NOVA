# NOVA v2.0 — Governed modular harness evolution

NOVA now experiments with executable *compositions* of a closed, controller-owned module registry. This is a bounded form of self-evolution, not an autonomous source-code generator. The runtime uses selected modules during ordinary delivery and collaboration; benchmarks exercise the same runtime. No new dependency or infrastructure is required.

## 1. Inspect the registry and historical signals

    nova evolve registry
    nova evolve propose --repo .

Both commands are read-only and make no model calls. The proposal ranks candidate module changes using historical failure-category counts from the selected repository. It includes terminal-task count, scan limitations and recorded human outcomes, but does not infer a proven root cause or send prompts, source code or logs to a model. Failure categories can overlap. Empty history means no evidence-supported preference; a controlled experiment is still possible. No automatic experiment or activation occurs.

Available modules:

| Dimension | Default | Alternative |
|---|---|---|
| planning | standard | criteria_first: instruct Planner to map criteria, expected changes, edge cases and checks |
| implementation | standard | test_first: instruct Builder to identify a regression test/reproduction before changes |
| context | hybrid | compact: halve supplemental context byte budget for Planner and Builder |

Planning and implementation modules are fixed prompt fragments, not new agents or deterministic enforcement of test-first behavior. The compact module deterministically reduces only the supplemental byte allowance; total model tokens depend on the native agent. Reviewer instructions, reviewer context, quality gates, protected paths, check commands and provider permissions cannot be selected or weakened by these modules.

## 2. Prepare and approve an experiment

Use the existing evolution-suite.example.json format with at least two development and two holdout cases, pinned Git commits, explicit acceptance criteria, protected test files and check mappings. Use trusted disposable repositories and authorized provider data sharing. Prefer distinct holdout repositories and fresh holdouts for later experiments. Worktrees are not OS isolation.

    nova evolve plan --repo . --suite /path/to/suite.json --modules --algorithm grid --trials 2 --repetitions 2 > plan.json

Store plan.json outside the benchmark/project checkouts to keep them clean. Module search compares up to seven alternate compositions (2 x 2 x 2 minus baseline), with the original provider/routing/budget knobs held constant. Without --modules, the original v1 configuration search remains available and preserves the active module composition. Grid follows evidence-informed candidate ordering; UCT and LinUCB use module-aware features and their own exploration heuristics. Neither guarantees a global optimum. Default objective is latency. Optionally add --objective tokens for an experiment with complete observed usage coverage.

Inspect the exact plan, module choices, case commands, policies, provider notice, maximum task-run count and approval hash. The number of paid agent calls can exceed the number of task runs; each task is subject to its controller limits. A plan can use up to 96 task runs or a lower project governance limit. No automatic fallback to weaker verification.

    nova evolve run --plan /path/to/plan.json --approve PLAN_SHA256 --output /path/to/new-experiment

Run the human-approved plan only when willing to use both providers as indicated. The winner is selected on development cases and frozen before holdout; the selection and report are hash-bound. Each baseline/candidate holdout pair must be evaluated on the same approved case. This is a small-sample screen, not statistical proof of causal improvement.

## 3. Evaluation objectives

Quality dominates search reward and final candidate selection. For the default latency objective, promotion still requires all candidate holdout tasks to verify, at least two repetitions, no paired regression, and either better verified quality or at least 10% lower aggregate elapsed time when both sides pass all cases.

The tokens objective requires every recorded call in every evaluated trial to have completed, with a complete provider-reported total token count. Missing, ambiguous, interrupted or incomplete usage blocks the experiment, rather than being treated as zero. Quality remains first; selection among equally successful candidates favors lower observed tokens, then elapsed time. Promotion requires the same quality safeguards and complete holdout usage. If quality is unchanged and both sides pass all cases, the candidate must reduce aggregate observed tokens by at least 10% and must not increase elapsed time by more than 10%. The holdout token summary is recomputed from task state during promotion. Controller records do not account for all possible provider-native sessions or hidden work, and different models can tokenize text differently. Token reduction is not a guarantee of lower cost, subscription usage or total compute. Cost estimates remain diagnostic only.

## 4. Promote or roll back

    nova evolve promote --output /path/to/new-experiment --approve REPORT_SHA256
    nova evolve rollback --output /path/to/new-experiment --approve ROLLBACK_SHA256

Review the final report and actual evidence before using promotion. Promotion verifies current project profile and governance, registry, frozen candidate selection, benchmark records, candidate composition, worktree/evidence hashes and holdout gate. It writes only the approved profile knobs/module IDs; no commit or merge occurs. A receipt permits exact rollback if the profile has not changed since promotion. Review and commit the resulting profile manually before starting new tasks.

Active composition is stored in .nova/profile.json, for example:

    "modules": {
      "planning": "criteria_first",
      "implementation": "test_first",
      "context": "compact"
    }

This is an illustrative choice, not a recommended or benchmark-proven winner. Existing projects without modules use the standard composition. New normal tasks and collaboration plans pin the registry and composition in their approved records. Existing runs are not changed by promotion. Context preview respects the profile module selection. Recreate unfinished pre-v2.0 tasks and older experiment plans.

## Boundaries

This release automatically generates finite module combinations and searches them when a human runs an approved experiment. It does not generate new arbitrary prompt text, rewrite native SKILL.md, add tools/MCP servers, modify controller source, install untrusted plugins, weaken policies, launch background jobs, perform automatic canary promotion, or provide OS/network isolation. A provider cannot grant itself permission by selecting a module. The local integrity checks are not signatures or a hostile-process security boundary. The actual benefit of these modules requires live Claude Code/Codex benchmarks on representative projects; unit tests use fake agents and fixtures. Do not claim verified improvements from illustrative examples.

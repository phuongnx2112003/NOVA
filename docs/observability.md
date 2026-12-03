# NOVA v1.5 — Deep Observability

## Native usage

The controller uses Codex exec --json with --output-last-message, and Claude Code -p --output-format json. The structured result is decoded without changing reviewer JSON semantics. An unsupported or invalid Claude result fails closed; the controller never automatically retries a possibly paid/mutating CLI call because output parsing failed. Codex final response remains the output file; absent or ambiguous usage is unknown. Ordinary provider permissions are unchanged.

Reference:
- https://developers.openai.com/codex/noninteractive
- https://code.claude.com/docs/en/headless

Usage fields are normalized per invocation:
- input_tokens: all reported input including cache; Codex already includes cached input. Claude input is the sum of uncached, cache-read and cache-creation counts when all are present.
- output_tokens: provider-reported output (including reasoning where the provider includes it).
- cached_input_tokens, uncached_input_tokens, cache_write_input_tokens: details, not extra tokens to add to input_tokens.
- reasoning_output_tokens: Codex detail if reported and consistent; not extra output.
- total_tokens: input_tokens + output_tokens only when both are known.
- estimated_cost_usd: Claude CLI client-side estimate if provided; not an invoice or subscription charge. Codex is null.

No arbitrary pricing table, API balance, remaining subscription quota, model name guessing or conversion of context bytes to tokens. Missing fields, failed processes without usable results, mocked agents and legacy records are unknown. Some provider reports may omit background/subagent usage; no claim of accounting completeness beyond the fields received. The raw JSON/JSONL stream is not persisted by this collector; existing private task answers and provider-native session storage remain subject to their own retention behavior.

## Inspect traces

    nova trace /path/to/task-folder
    nova observe --repo .
    nova compare-traces /path/to/baseline-task /path/to/candidate-task

trace shows sanitized call metadata (role, provider, start/end, elapsed ms, supplemental context bytes, context preparation time, status, usage) and test/browser timings. Nonzero check exit code remains a failed check even if the subprocess completed normally. A resumed or interrupted call may have incomplete duration. The historical task phase is not fresh evidence.

observe scans at most 1,000 folder entries per run root and collaboration root. It aggregates the exact repository's ordinary task capsules and worker telemetry separately, grouping by provider, role and workflow. Final integration calls are read only from the ordinary run capsule, not copied from the collaboration report. Use --runs-dir and --collaborations-dir for custom roots; pass each experiment's run root separately. Partial or invalid records are flagged. Totals are observed subtotals with known_calls coverage; they do not represent all provider activity. Failure counts represent recorded round observations, not unique tasks or proven root causes. The collaboration report includes controller wall time; summed parallel call durations measure work, not elapsed collaboration time.

compare-traces requires equal repository, baseline, requirement, criteria, commands and verification policy. Delta is candidate minus baseline, only for metrics with complete recorded call coverage on both sides. These are descriptive comparisons, not randomized benchmarks; model versions, external configuration, environment, task success and sample size matter. Keep task quality and evidence separate from usage.

## Post-run budget audit

    nova observe --repo . --max-observed-tokens 100000

Returns EXCEEDED if the observed subtotal exceeds the limit, PASS only if the scanned records have sufficient recorded coverage and remain within the limit, otherwise UNKNOWN. EXCEEDED and UNKNOWN return exit status 1. This is not a preflight reservation or live cap, and cannot account for unobserved sessions, custom roots not provided, provider-side hidden work, or activity outside NOVA. Existing per-call timeout and repair limits are unchanged.

## Evolution

Real experiment trials include usage_summary; aggregate development and holdout summaries include observed token/context/cost coverage. The search reward and promotion gate still use verified outcomes and wall time. Usage is diagnostic only and cannot waive tests. No automatic routing decisions from raw counts.

## Validation and limitations

Run ordinary tests first, then explicitly opt in to the existing live Claude/Codex smoke test using both authenticated CLIs. Structured output is version-dependent; mock fixtures do not prove compatibility with installed CLI versions. No paid calls are made by trace/observe/compare-traces. No OTLP exporter, real-time monitoring server, full tool spans, enforced token/cost budget, exact billing, or subscription limit tracking. Reports are local and should remain private. Worktree and existing sandbox limitations still apply.

## Offline HTML report

    nova observe --repo . --html "$HOME/nova-observability.html"

Use a new .html path outside the project repository. The report contains sanitized aggregates, coverage, per-agent/role/workflow breakdown, failure observations and optional post-run budget audit. It has no JavaScript, network resources or execution controls. The file is a static snapshot; keep it private and choose a new path to refresh. No automatic upload.

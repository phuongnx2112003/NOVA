# NOVA Personal Harness — v2.1.0

Local-first pipeline for Claude Code and Codex. Python 3.10+, Git, and signed-in official CLI binaries. No runtime dependencies, database or API key storage. Recommended on Windows: WSL2 with both CLIs installed inside WSL; native Windows is not yet validated.

## Quick start

```sh
python -m pip install -e .
nova doctor
cd /path/to/your-project
# Commit or stash local changes first. The check is an example for Python projects.
nova run "Add password reset" --primary claude --mode standard --accept "Expired reset tokens are rejected" --accept "Existing login still works" --check '["python","-m","unittest","discover","-s","tests"]'
```

Reverse roles by setting `--primary codex`. For JavaScript use a trusted project command such as `--check '["npm","test"]'` in WSL/Linux. Provide multiple `--check` flags for build, lint, test, etc. Each check is an argv array, not a shell expression. Install dependencies in the new worktree as appropriate using an explicitly trusted check or before resuming. Do not use commands that alter tracked files. Ensure tests actually discover meaningful cases.

## Workflow

- FAST: primary plans, builds and self-reviews; deterministic checks are still mandatory.
- STANDARD: primary plans/builds; the other agent reviews the exact staged diff and acceptance criteria.
- DEEP: adds independent planning critique before implementation (not a security certification).
- On failure, feed findings and bounded test output back to the builder, up to `--repairs` (default 2). Each invocation/check has `--timeout` seconds (default 600). No automatic fallback, merge, commit, push or deployment.
- `verified` requires successful configured checks, a valid PASS review of every acceptance criterion, and an unchanged Git tree; human review is still required. This does not guarantee correctness or test adequacy.

```sh
nova status ~/.nova/runs/<task-id>
nova resume ~/.nova/runs/<task-id>
```

Replace `<task-id>` with the printed ID. Resume restarts an interrupted phase (a partially completed builder may be called again); terminal `blocked` is intentionally not retried. Inspect the saved reason and start a new task when appropriate. If a hard crash leaves `run.lock`, verify no process is running before removing it. After verification inspect the staged changes in the printed worktree, commit manually if satisfied, then integrate via your normal Git workflow. Your original checkout is untouched. Remove the worktree with `git worktree remove <workspace>` only after preserving wanted changes; manage the task branch separately.

## Safety and limitations

Only use trusted repositories and check commands, and only where sharing code/diffs with BOTH providers is permitted. No permission-bypass flags. Native CLI permissions are not a hostile-code sandbox; your existing CLI configuration, tools, hooks and credentials may still affect execution. Git worktree isolates source edits, not OS, network, processes, secrets or database. Run in an isolated environment with test credentials and no production access. A check may execute code modified by an agent; protected external holdout tests and stronger sandboxing are not implemented. Review changes to tests and build scripts yourself. `git add -A` stages nonignored files in the task worktree: configure ignores for secrets, dependencies and build outputs first. Logs and diffs may contain private content; runs are stored locally under `~/.nova/runs`, not automatically uploaded or redacted. Timeouts are per child invocation, not a guaranteed process-tree kill or token quota. CLI versions/authentication and live provider behavior must be verified on your machine.

## Tests

```sh
python -m unittest discover -s tests -v
```

Tests use real temporary Git repositories, real check subprocesses and mock agents; no paid model calls. See `docs/architecture.md` for the implemented scope and future work.

## Native integration (v0.2)

Install/update NOVA, then from a trusted project repository:

```sh
nova init
git status --short
# Review and commit the generated integration files yourself before starting a run.
```

Restart both local coding CLIs. In Claude Code use `/nova-plan`, `/nova-build`, `/nova-review`, `/nova-debug`, `/nova-handoff`, `/nova-learn`, `/nova-evolve`, `/nova-status`. In Codex use the corresponding `$nova-build` etc. via the skill picker. The build skill drafts a request, previews it and invokes the existing pipeline after approval. Shell permission is required; otherwise run the suggested command yourself. Requests belong outside the checkout. Approve actual checks and sharing code with both providers. Do not launch NOVA inside its own worker. Existing instructions are preserved; if an existing CLAUDE.md does not import AGENTS.md, add the import manually if desired.

Edit `.nova/profile.json` to set default primary, workflow and trusted check argv arrays. Defaults deliberately have no checks; NOVA rejects an empty check list. The profile is user-owned. Refresh managed skills using `nova sync`. The installer refuses to overwrite unmanaged files or local edits. Resolve conflicts manually and retain backups. Review generated files before committing; the installer is intended for one process at a time.

JSON request example (save outside repository):

```json
{"requirement":"Add input validation","criteria":["Invalid input is rejected"],"primary":"codex","mode":"standard","checks":[["python","-m","unittest","discover","-v"]]}
```

```sh
nova submit --request /tmp/nova-request.json --preview
nova submit --request /tmp/nova-request.json
```

### Optional integrations

- `nova init --hooks` installs minimal telemetry hooks for both clients if their settings files do not already exist. It refuses conflicting configurations; use `nova hook-config --agent claude` or `--agent codex` to print a snippet and merge manually. Hooks need nova on PATH and native trust/approval. They log only selected event metadata to ~/.nova/telemetry/hooks.jsonl, and are not enforcement gates.
- `nova package --agent claude --output ./nova-claude-plugin` or `--agent codex --output ./nova-codex-plugin` creates a new skills-only plugin directory. For Claude, test with `claude --plugin-dir ./nova-claude-plugin` (namespaced commands). For Codex use the local plugin installation flow supported by your installed version. Avoid duplicate entries by using project skills or plugins, not both. The generator does not publish or install plugins.
- Optional read-only MCP server: `python -m pip install -e '.[mcp]'`; register `nova-mcp` (stdio) with your native client, e.g. `claude mcp add nova -- nova-mcp` and `codex mcp add nova -- nova-mcp` where supported. The server exposes capability and request-schema tools only; it does not launch agents, read source or modify files. Check CLI help and approve registration.

These integrations are local-first; they do not install inside a remote Codex cloud runtime automatically. Skill discovery, hook approval, plugin loading and MCP handshake require live smoke tests on your installed client versions. Learning and evolution skills produce proposals only; they do not automatically store memory or modify the harness.

## Adaptive orchestration (v0.3)

New project profiles default to `primary: auto`, `mode: auto`, `preferred: claude`. Existing profiles are not overwritten by `nova sync`; set auto explicitly if desired. CLI run defaults to auto; direct Python start retains its prior explicit defaults. Explicit modes still work, except known sensitive requests require DEEP.

```sh
nova route "Sửa lỗi chính tả trong README" --prefer codex
nova route "Thêm chức năng đăng nhập" --prefer claude
nova route "Add a search feature" --accept "Existing results still work"
```

Route is a read-only, local explanation. It reports classification, matched English/Vietnamese signals, chosen primary, mode, stages, required and missing executables, and blockers. It does not authenticate or rank models. FAST is used for narrow low-risk signals; ordinary or unknown changes default to STANDARD; sensitive signals require DEEP. Keyword rules can misclassify tasks, so review the result and choose a stronger workflow when warranted.

Auto selection uses an explicit preference and executable availability, not benchmark claims or remaining subscription quota. STANDARD/DEEP need both agents and never silently fall back to FAST. For direct auto CLI runs, review the route first; both providers must be authorized for code sharing. For JSON requests with auto settings, preview first and pass the exact displayed approval_route:

```sh
nova submit --request /tmp/nova-request.json --preview
# Example only: use the approval_route actually printed by preview.
nova submit --request /tmp/nova-request.json --expect-route claude:standard
```

The expectation pins the selected provider and workflow, not the entire request; review the request and trusted checks before execution. The controller stores its decision in state.json. After building, a scope guard examines all staged changed paths; sensitive paths outside DEEP, or more than five changed files in FAST, block the run with a suggested stronger mode. The user must review the retained worktree and approve a new run. No automatic provider expansion or transfer of unverified edits. This is a conservative heuristic, not a complete security detector. No automatic model ranking, quota integration, arbitrary workflow graph execution, or MCTS/LinUCB yet.

After updating NOVA run `nova sync` in each project, review generated changes and commit manually. The new native plan/build instructions understand auto routing. Optional MCP adds read-only nova_route.

## Context engineering (v0.4)

NOVA builds a fresh role-specific supplemental context pack from repository-local source and curated project memory before each agent call. Local lexical relevance scores prioritize file names and matching content; excerpts include line numbers. This is not semantic embeddings, a symbol index or a dependency graph. Agents can still inspect additional files through their native tools. The reviewer receives the exact diff separately, with curated memory but without extra source excerpts.

```sh
nova context "Implement product search"
nova context "Implement product search" --budget 6000 --role builder
nova context "Implement product search" --show-text
nova handoff /path/to/task-folder
```

Context preview is local and read-only, with metadata by default. The optional text output can contain private source. Default supplemental context budget is 12,000 UTF-8 bytes, configurable 0..48,000 (0 disables it). This is not an exact tokenizer limit and does not bound the contract, diff, native instructions, tool results or whole model context window. Set `context_bytes` in .nova/profile.json for native requests, or pass `--context-bytes 0` / another value to direct nova run. A preview shows the configured budget. Existing profiles inherit the new default; set 0 if you do not want automatic excerpts.

The scanner considers paths present in HEAD, ignores common secrets, generated/vendor directories, binary/large files, symlinks and obvious secret patterns, and bounds work to 240 files / 2 MB of successfully read source. It reads current workspace source for those paths. It cannot detect every secret or prompt injection; only run against trusted repositories authorized for the selected providers. Source data is explicitly marked untrusted. Native tools and exact review diffs are not filtered by this scanner.

### Curated project memory

`nova init` / `nova sync` creates .nova/memory/project.json if missing. The file is user-owned. Example:

```json
{"version":1,"entries":[{"id":"M-001","kind":"convention","text":"Search results use stable ordering.","source":"docs/search.md","status":"approved"}]}
```

Review and commit the entries; only approved entries from the committed memory file are retrieved. Drafts are not used. Do not store secrets. Memory is scoped to this repository and is not copied across projects. It does not update automatically. The learn skill proposes draft entries only.

### Checkpoints and context handoff

The controller stores checkpoint.json at creation, before each agent invocation and on state transitions; context-N-ROLE-AGENT.json stores selected paths, content hashes, memory IDs and byte counts (not the injected text). state.json remains authoritative. nova handoff exports a deterministic checkpoint with contract, plan, feedback, phase and next action. It is not a provider-native transcript export, session ID or actual native compaction hook. The latest call may have been interrupted; inspect evidence rather than assuming success.

Resume uses fresh agent calls with the persisted contract, plan, feedback and retrieved context. Interrupted phases can be replayed; terminal blocked tasks still require human intervention. Switching provider roles in the middle of a run is not implemented. Checkpoints can be sensitive and remain local; share only with authorized recipients.

After upgrading, run nova sync in your project, review and commit the generated files. Native session discovery, actual token savings and long-running provider behavior require live testing.

## Advanced verification (v0.5)

Every run checks candidate changed paths and added diff lines before executing configured checks or sending the diff for review. The default protected paths are .nova, .claude, .codex, .agents, AGENTS.md, CLAUDE.md and .github/workflows. Add literal repository-relative test paths to protect existing holdout tests from edits/deletions/renames. This prevents changes to those paths at the gate, not reads or hostile process access; use independent tests outside the worktree and OS isolation for stronger protection. If you need to change the harness or protected files, do so through an explicitly reviewed separate workflow.

The security gate rejects common sensitive file paths and heuristic added-line credential patterns. Findings do not reproduce matched secret values. False positives and false negatives are possible; this is not a complete scanner, dependency audit, or sandbox. Earlier agent context, native tools, logs and Git history are outside this gate.

Supply a verification object in a native request or project profile, or a JSON file with direct CLI `nova run ... --verification /path/to/policy.json`. Example for two acceptance criteria and two existing check commands:

```json
{"protected_paths":["tests/holdout"],"criterion_checks":{"1":["check-1"],"2":["check-2"]},"browser":[]}
```

Each command's one-based ID is check-N; browser scenarios are browser-N. If criterion_checks is nonempty, every acceptance criterion must link to at least one valid check. Successful mapped checks on the same Git tree and PASS reviewer verdict are required; all configured checks must still pass. Without mapping, legacy requests remain valid, with UNLINKED deterministic coverage explicitly reported. Mapping expresses user-approved test intent, not proof that a test adequately verifies a criterion.

```sh
nova evidence ~/.nova/runs/TASK_ID
```

Evidence is historical: inspect the tree ID and use resume to invalidate stale verified workspaces. security.json, evidence.json and verification.json report findings, real exit codes and criterion links. A blocked run may lack later reports; earlier round artifacts may remain. No automatic merge or deployment.

### Optional browser and scenario testing

```sh
python -m pip install -e '.[browser]'
python -m playwright install chromium
```

Use a trusted local application server command with an unused loopback port, run from the candidate worktree. Example verification object (static HTML project):

```json
{
  "protected_paths": ["tests/holdout"],
  "criterion_checks": {"1":["browser-1"]},
  "browser": [{
    "url": "http://127.0.0.1:8765",
    "server": ["python","-m","http.server","8765","--bind","127.0.0.1"],
    "viewport": [390,844],
    "steps": [
      {"op":"visible","selector":"h1"},
      {"op":"no_overflow"},
      {"op":"image_alt"}
    ],
    "mocks": {"/api/products":{"status":503,"body":{"error":"unavailable"}}}
  }]
}
```

Supported operations: click, fill, visible, text (exact normalized text), no_overflow, image_alt (attribute presence only). Each scenario needs at least one assertion. The runner launches a fresh browser and local server, rejects occupied ports, blocks ordinary browser requests to other origins and can fulfill same-origin paths using static JSON responses. It captures a screenshot and server log in a unique run artifact directory; failures block verification or enter the bounded repair loop. Mock requests are not required to occur, and no automatic visual similarity score or WCAG certification is claimed. This is lightweight scenario mocking, not a full Digital Twin Universe.

Use isolated test environments and fake data. Browser routing is not OS/network isolation (server processes, redirects, WebSockets and descendants may require additional controls). Server shutdown is best effort; outer timeout can interrupt cleanup. Do not run against production or use real credentials. Screenshots/logs remain local and may contain private data. Dependency scanning and full accessibility/visual evaluation can be added as explicitly trusted check commands; NOVA does not bundle scanners. Browser/CLI integration and test adequacy must be validated in the actual project.

## Knowledge and learning (v0.6)

The controller records agent attempts, role, round, elapsed wall-clock milliseconds, completion/failed/interrupted status, supplemental context bytes, and per-round check/review outcomes. Before the reviewer runs, the check outcome is persisted as PENDING; the actual verdict replaces it after review. Replayed rounds replace earlier observations of that round; attempts are counted individually. Terminal state transitions generate experience.json, a metadata-only historical summary, separate from the existing private task artifacts.

```sh
nova experience ~/.nova/runs/TASK_ID
nova learn ~/.nova/runs/TASK_ID
nova metrics --repo .
```

Learning maps observed failure categories to conservative draft lessons. It is deterministic and does not call a model. A failed test is a symptom, not a confirmed root cause. Inspect supporting task evidence and validate proposed lessons before adopting them. The learn command only prints JSON and never writes project memory or Skills. Historical runs without v0.6 telemetry have incomplete observations; they are labeled accordingly.

### Explicit human feedback

From your own terminal, after inspecting a terminal task:

```sh
nova feedback ~/.nova/runs/TASK_ID --outcome accepted --rating 4
nova feedback ~/.nova/runs/TASK_ID --outcome needs_changes --rating 2 --preference "Prefer small functions"
nova learn ~/.nova/runs/TASK_ID
```

Examples are alternatives; feedback replaces the previous feedback record for that run. Outcome is accepted, rejected or needs_changes; rating (1..5) and preference are optional. Feedback does not modify the verified/blocked state, and acceptance does not merge code. Internal NOVA workers are barred from recording feedback via the CLI; this guard is advisory against accidental recursion, not an OS security boundary. Preference text is private local data; avoid secrets and personal details. The learn command can emit a preference draft based on explicitly recorded feedback.

To apply a useful draft, review its evidence, edit as needed, copy it into .nova/memory/project.json entries, change status to approved and commit it yourself. The context engine recognizes the new project-scoped preference kind alongside architecture, convention, business and decision. Uncommitted or draft memory is not injected. No global knowledge transfer, automatic skill updates or automatic approval.

### Metrics

Metrics scan at most 1,000 entries in the local run directory, restrict aggregation to the exact repository root, include terminal verified/blocked outcomes, and group by primary agent, workflow and task category. They report task counts, repair rounds, agent call attempts, elapsed time, failure-task counts and explicit human outcomes. They do not collect token counts, API prices, native model identifiers or raw prompt/test output. Elapsed time is call wall time, not model compute time. Failed or interrupted process kills may leave incomplete durations; older runs have missing telemetry. Metrics are historical, not causal model-quality rankings; task mix, models and environments differ. They do not automatically change the router. Supply --runs-dir for an alternate local run root. No upload or external database is required.

## Controlled self-evolution (v1.0)

NOVA now runs opt-in configuration experiments using real existing coding workflows. It composes candidates from context byte budget, preferred agent (only if primary is auto), and workflow (unchanged or strengthened to deep). The baseline's primary setting, checks, verification policy, timeout and repair limits are not optimized away. Recurring observed failure counts inform candidate ordering, not root-cause diagnosis. The algorithms are bounded UCT tree search (MCTS-inspired finite discrete search), linear UCB with suite-level context features, and a deterministic grid comparator. Each candidate is evaluated on the full development split. A single winner is frozen before holdout evaluation; neither search consumes holdout rewards.

**This is config-only evolution, not autonomous rewriting of source, skills, prompts, or arbitrary orchestration graphs.** It is local, explicitly human-initiated, and requires the official authenticated coding CLIs and a trusted test environment. It may consume substantial subscription usage or API cost. No exact token/cost budgets or global process deadline are implemented. The plan reports a hard maximum of 96 task runs (each task can invoke multiple agents/checks). Inspect per-call timeouts and repair limits. Use throwaway benchmark repositories with fake data, isolated processes and independent tests; worktrees are not OS isolation.

### 1. Prepare an independent suite

Run nova init and commit the target project's profile first. Create a JSON file outside repositories with a cases array. Each case requires:
- id: unique label; split: dev or holdout (at least two distinct cases in each, 4..12 total)
- repo: absolute or suite-relative path to a clean benchmark Git repository; commit: full HEAD hash
- requirement and criteria: actual task and nonempty acceptance list
- checks: user-approved argv arrays; verification: explicit criterion_checks mapping plus protected_paths naming existing independent tests (same policy format as v0.5)

See docs/evolution-suite.example.json for the format. Replace every placeholder with real independent tasks, hashes and meaningful tests. Do not duplicate development cases in holdout, even with rewording. The runner detects exact duplicate normalized requirements for the same repo/commit, not semantic duplicates. Protect baseline tests and preferably use an independently maintained external test runner. Do not put holdout answers into model prompts. Holdout cases are separated by scheduling, not hidden from a person with access to the plan or filesystem. Keep suite, plans and runs private. All cases must use repositories authorized for both providers when cross-review is required.

### 2. Preview and approve

```sh
nova evolve plan --repo /path/to/project --suite /path/to/suite.json \
  --algorithm mcts --trials 2 --repetitions 2 > /tmp/nova-plan.json
```

Choose grid, mcts or linucb. Review the plan's candidates, tasks, provider access, tests, max_task_runs and approval SHA-256. A plan makes no model calls. With 2 dev and 2 holdout cases, 2 trials, and 2 repetitions this is 20 task runs. A one-repetition exploration cannot be promoted. Benchmark baseline checkout and project profile hashes must match the plan.

```sh
nova evolve run --plan /tmp/nova-plan.json --approve PLAN_SHA256 \
  --output "$HOME/.nova/experiments/experiment-001"
```

Use a new output directory outside all repositories. Each evaluation executes the actual NOVA pipeline with a fresh worktree, pinned baseline and configured checks. Run artifacts, trial ledger, selection and report remain local. An interruption leaves partial artifacts; restart with a new output directory after inspection (no automatic resume). A missing agent or invalid baseline blocks rather than downgrading verification.

### 3. Review and promote

The report includes dev scores, holdout baseline and candidate counts, paired regressions, elapsed wall time, and eligibility. All candidate holdout runs must verify, no paired regression is permitted, and either quality improves or all runs pass with at least 10% lower total elapsed time. At least two repetitions are required. This is a conservative small-sample screening rule, not statistical proof. Inspect individual evidence, actual test adequacy and model/environment variability. The CLI prints the report approval SHA-256.

```sh
nova evolve promote --output "$HOME/.nova/experiments/experiment-001" --approve REPORT_SHA256
```

Promotion checks plan/report/trial hashes, completeness, matching holdout task states, verification evidence and current profile baseline. It writes only the three allowlisted knobs in the project profile, preserves other fields, and creates a rollback receipt. No auto commit, push, merge, deployment or policy changes. Review and commit manually. Profile applies to native JSON submissions; direct nova run still uses CLI options. Run a small manual canary on your actual project before broad use. Local hashes protect against accidental mismatches, not malicious tampering; use a trusted filesystem and one human process at a time. Do not repeatedly tune against the same holdout.

```sh
nova evolve rollback --output "$HOME/.nova/experiments/experiment-001" --approve ROLLBACK_SHA256
```

Rollback restores exact prior profile bytes only if the current profile matches the promoted version; otherwise inspect and restore manually. The report and receipt may contain private configuration. Live benchmark effectiveness, native provider sessions and production-grade security remain unvalidated.

## v1.1 readiness and breaking approval change

See [readiness and audit](docs/readiness.md). All `nova submit` executions now require `--expect-request` from the approved preview, in addition to `--expect-route` for auto routing. Old examples above are superseded. `nova readiness` probes versions without model calls. `nova resume` rechecks canonical evidence hashes for newly verified runs. Old v1.0 experiment plans cannot be promoted by v1.1; create a fresh plan. Production readiness is NOT certified: live authenticated testing remains an explicit local acceptance step.

## v1.2 Developer experience

See [quickstart](docs/quickstart.md) for `nova onboard`, `nova task`, `nova tasks`, `nova report` and `nova dashboard`. These are local wrappers over the v1.1 controller, not a new agent runtime. Preview first, approve exact request SHA, and review verified changes before merging. Dashboard is a static HTML snapshot, not a live server. Live authenticated agent tests remain opt-in.

## v1.3 Advanced context

See [advanced context](docs/context.md). The context engine now combines lexical matching, symbol matching and bounded one-hop import relationships. Python uses its built-in AST; JavaScript/TypeScript use heuristic static patterns; other languages retain lexical retrieval. `nova symbols QUERY` and `nova impact REPO_RELATIVE_PATH` inspect local metadata without model calls. No new dependency, external embeddings, complete call graph or persistent index. Parse results are cached by content in the current process and re-used across roles/repair rounds. Existing context byte limits and reviewer isolation remain unchanged.

## v1.4 Multi-agent collaboration

See [collaboration guide](docs/collaboration.md). `nova collaborate plan` validates an explicit user-approved task DAG with disjoint file ownership. `nova collaborate run` executes up to two different-provider workers concurrently on separate worktrees, applies ancestor patches, rejects ownership and integration conflicts, then uses the existing standard quality gate on a combined candidate. `nova collaborate status` reads the historical report. Sensitive/DEEP tasks remain on the existing workflow. No auto decomposition, model-generated merge resolution, automatic resume or merge. Both providers contribute, so final fresh review is not a fully independent third-provider review. No new dependencies.

## v1.5 Deep observability

See [observability guide](docs/observability.md). Native structured CLI output is normalized into metadata-only per-call token counts, provider cost estimates, context size and timing. `nova trace`, `nova observe`, and `nova compare-traces` expose historical measurements with explicit coverage. Worker telemetry is retained in collaboration artifacts; evolution trial reports include observed usage. `nova observe --max-observed-tokens N` is a post-run local audit, not a live spending limit. No raw provider event stream, exact invoice or remaining subscription quota is collected. Authenticated live adapter verification remains required.

Use `nova observe --html PATH` for a local offline usage report; output is exclusive and outside the project checkout.

## v1.6 Advanced governance

See [governance guide](docs/governance.md). Optional `.nova/governance.json` provides controller-enforced restrictions for providers, roles, workflows, protected paths, check argv and resource counts. Policy digests bind previews and active runs; local audit chains record decisions. Evolution can require distinct dev/holdout repositories. The native sandbox permissions remain unchanged; `require_os_isolation: true` fails closed because no verified OS isolation backend is implemented. Audit hashes are not signatures. Review the limits before adopting.

## v2.0 Governed modular evolution

See [modular evolution guide](docs/modular-evolution.md). The closed registry composes built-in planning, implementation and context modules in actual runtime calls. `nova evolve propose` ranks hypotheses from historical failures, `nova evolve registry` inspects options, and `nova evolve plan --modules` benchmarks alternative compositions. Opt-in `--objective tokens` requires complete recorded usage and preserves all quality gates. Promotion/rollback change only approved profile settings, never executable source or security rules. No arbitrary model-generated code or automatic skill rewriting; no OS sandbox or hidden holdout. Live effectiveness is not yet measured.

## v2.0.1 — Claude CLI compatibility fix

A WSL live smoke test with Claude Code 2.1.334 revealed that the positional prompt after the variadic `--tools` option was interpreted as another tool name. The prompt is now placed immediately after `-p`, before the options, while the full task remains on stdin. Existing role permissions, JSON decoding and verification gates are unchanged. Regression tests cover all three role argument lists and stdin forwarding. Re-run the opt-in live smoke test locally to confirm real CLI compatibility; a successful unit test alone does not verify authentication or model behavior.

## v2.0.2 — Native Agent Experience

See [native experience](docs/native-experience.md) for ordinary prompt activation, conversational approval, user-local launchers and the optional project-bound MCP gateway. Existing managed projects need `nova sync` and a reviewed Git commit. Unmanaged instructions are preserved and must be integrated manually. Native instructions and client permissions are not an OS sandbox; live acceptance on both clients remains required.

## v2.0.3 — Native reliability

Dirty native previews report a blocker and issue no approval hash. Task/submit/report return observed usage coverage, verification linkage and review kind. `nova task --verification PATH` accepts an explicit reviewed mapping. `nova deliver TASK_ID` previews a separately approved exact verified tree transfer to the clean unchanged source checkout; `--approve` stages only (no commit/merge/push). FAST remains same-provider review, never an automatic quota fallback. See [delivery and native reliability](docs/delivery.md).

## v2.0.4 — Audit hardening

Verified resume and delivery now compare the existing index, unstaged changes and untracked files without restaging the candidate. MCP stdio read-only smoke is independently opt-in (`NOVA_TEST_MCP=1`); the invalid-approval execution-tool exposure test additionally requires `NOVA_TEST_MCP_EXECUTION=1`. Both have finite protocol deadlines. No provider calls in either test. See [audit follow-up](docs/audit-followup.md).

## v2.0.5 — Native workflow intelligence

`nova inspect` diagnoses project configuration and candidate baselines; `nova sync --preview` is a maintenance preview, not a coding task. Native task previews check storage and Git write permissions before approval. `nova open --client codex --enable-execution` starts a project-bound MCP session with per-call confirmation requested and no permanent client configuration changes; optionally use `--only codex` for an explicit single-provider FAST session. Read-only is the default. See [native bootstrap](docs/native-bootstrap.md). Host execution is trusted local orchestration, not OS isolation or independent human authentication.

## v2.1.0 — Isolated external evaluation (first increment)

Opt-in committed `.nova/evaluation.json` pins an immutable local Docker image and a private external holdout manifest. `nova evaluate TASK_ID --suite PATH` previews, and `--approve SHA256` evaluates the exact verified Git tree with all criteria linked to independently authored checks. Delivery requires a matching PASS receipt when policy is enabled. No network, host credential mounts, Git metadata, or writable source mount in the evaluator. This is isolated **evaluation**, not full OS isolation of native agents or ordinary checks; `require_os_isolation` continues to fail closed. See [evaluation guide](docs/independent-evaluation.md). Existing projects are unchanged until they opt in.

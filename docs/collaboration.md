# NOVA v1.4 — Multi-agent collaboration

Use collaboration for separable, ordinary-risk changes with clear interfaces and disjoint file ownership. For sensitive tasks, DEEP projects, ambiguous dependencies or edits to the same file, use the original single-task pipeline. No model calls during preview. No additional package dependencies.

## 1. Prepare a specification

See collaboration.example.json. Replace the example with your project's real shared contract and meaningful test commands. Define 2..8 workers, each with id, agent (claude or codex), requirement, criteria, depends_on (worker IDs), and owns (literal portable repository-relative files or directories). Both providers must be present. No globs, traversal, overlapping ownership (including parent-child and case variants), or protected paths. Each path should be as narrow as practical. Ownership permits reading other files but the controller rejects exported changes outside the allocated paths. Worktrees are not OS isolation. Use trusted repositories and authorized source sharing only.

A dependency means that its validated patch, including transitive ancestors, is applied before the dependent worker starts. Unrelated completed work is not copied into the dependent worker checkout. Common interfaces should be specified up front or implemented by a dedicated predecessor node. Worker criteria guide the worker; they are not independently tested until the final integrated contract. Express all important behaviors in the shared criteria and final checks. The project must have a clean committed baseline. Configure checks and verification policy in .nova/profile.json or in the spec; configured nonempty project checks, browser scenarios and criterion mapping cannot be replaced by collaboration. Protected paths are additive. All shared acceptance criteria must map to actual checks or browser scenarios. Protect independently maintained tests explicitly.

## 2. Preview, approve and execute

    nova collaborate plan --spec /path/to/collaboration.json

The preview shows topological waves, resolved checks, baseline Git SHA, providers, timeout per call, context budget and approval hash. It also shows missing CLIs. No automatic model calls, task decomposition or approval. Set parallelism to 1 or 2. At most one worker per provider per wave. The max agent call count is two per worker (planner + builder) plus one final reviewer; CLI internal calls/token usage are not measured. Final checks and optional browser scenarios run once. There is no global wall-clock deadline.

    nova collaborate run --spec /path/to/collaboration.json --approve APPROVAL_SHA256

The exact resolved plan is recomputed and must match the approved hash. Run from a trusted local environment, after approving quota and code sharing with both providers. Use --output for a new directory outside the project, otherwise artifacts live in ~/.nova/collaborations/ID. The result prints the output directory and normal integration task capsule. Use absolute spec paths or invoke from the same directory.

Workers plan and build in separate detached Git worktrees. They may see only approved ancestor patches as changes to the baseline, but can read other baseline source. The controller constructs an incremental text patch from staged trees, checks changed paths, rejects nonregular files, binary changes, sensitive paths, possible secrets and patches over 100,000 bytes. Patch hashes are checked before application. A worker candidate is NOT verified. A failed wave stops later waves after already-started workers finish. The scheduler does not forcibly cancel other running workers.

## 3. Integration and delivery

Validated patches are applied topologically with git apply --check --index then git apply --index. Integration conflicts stop the task, rather than letting an agent rewrite other workers' files. The final normal task capsule uses the existing standard verification pipeline (no repair rounds): protected path/secret gate, trusted commands, optional browser scenarios, fresh reviewer call, criterion evidence and evidence integrity. Both providers may have written code, so the reviewer is not a fully independent third contributor. Require human review of the complete candidate; never merge automatically. The original checkout is not intentionally modified.

    nova collaborate status /path/to/output
    nova report TASK_ID

The second command reads normal integration task metadata when available. Historical status is not a fresh verification. Review the integrated capsule, source tree and real evidence. Existing nova resume can recheck a verified integration task, or rerun an interrupted final verification if authorized; it does not resume the worker DAG or refresh the collaboration report. Failed or interrupted worker collaboration requires a new approved run. Worker worktrees and patch artifacts remain on disk for inspection; remove them manually with git worktree remove after review (do not discard needed changes). Artifacts may contain private source. No background jobs or auto merge.

## Limits

File ownership is checked after edits, not enforced by an OS sandbox. Detached worktrees share Git metadata and local process privileges; native CLI tools, hooks, credentials, ignored files and subprocesses remain trusted. Static protection/secret heuristics are incomplete. No automated conflict resolution, parallel repair, task-level cancellation, external hidden holdout, full autonomous scheduling or third-party reviewer is provided. Worker calls do not enter normal task metrics. Live authenticated parallel behavior and real-world speedup require local testing; unit tests use fake agents and real worktrees.

## v1.5 telemetry update

Each worker now records sanitized call metadata in telemetry.json; successful worker candidate reports include usage_summary, and the collaboration report records elapsed_ms. Use nova observe with the appropriate run and collaboration roots to include these calls without double-counting final integration. This supersedes the earlier note about worker calls being absent from observability (ordinary v0.6 metrics still exclude them). No live speedup claim.

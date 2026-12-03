# NOVA v1.6 — Advanced Governance

NOVA Constitution: human authority; no self-granted permissions or weakened tests; evidence before completion; no automatic commit/push/merge/deploy; unknown usage is not zero.

## Policy
Run nova governance show --repo . to inspect the normalized default or project policy and its SHA-256. Copy docs/governance.example.json to .nova/governance.json in a trusted project, review every field, and commit it before starting a run. The installer does not overwrite or automatically create this user-owned file. Missing file means compatible defaults; malformed files and symlinks are rejected. Explicit null allowed_checks means trusted checks supplied in the human-approved contract, not an executable sandbox.

Limits are hard upper bounds within the controller: allowed_agents and role_agents, minimum_mode, max_agent_calls (32), max_check_calls (128), max_timeout per subprocess, max_repairs, max_context_bytes, max_workers, max_parallelism, max_experiment_runs. Both planned worst-case counts and persisted actual attempts are checked for ordinary tasks. Interrupted attempts count against the budget; new approval/run may be required after interruption. Counts are controller-level calls, not internal model turns or tool calls. Collaboration uses its bounded wave/worker plan plus one final review; a failed wave stops later work. Evolution limits task-run count and filters configurations against project and case policies. It is not a global token, spending, process or wall-time cap.

Set require_strict_mapping true to require every shared criterion to map to a trusted check. Extra protected_paths are additive to the existing default list. allowed_checks, when non-null, allows only exact argv lists and disables browser scenarios; it does not prove commands are safe or that scripts cannot run other commands. Use narrow independently maintained tests and verify their contents. Tests in candidate worktrees are still subject to existing mutation checks and can execute arbitrary trusted project code.

Set allow_collaboration or allow_evolution false to disable those operations. For evolution, require_distinct_holdout_repos true rejects dev/holdout cases using the same repository root. Baselines, protected tests, candidate selection before holdout and human-approved promotion remain as in earlier versions. Distinct repositories are not hidden or isolated; keep suite and results private. Config evolution cannot change governance itself.

## Audit and revalidation

    nova governance show
    nova governance audit /path/to/task-folder

Task capsule hashes bind the contract and normalized governance policy, checked on resume. Each permitted call and check is logged before execution; denied runtime policy decisions are also recorded. Collaboration records wave and integration decisions in its output folder and worker call decisions in worker folders. Evolution records experiment trial and promotion/rollback authorization in its experiment folder. Some preflight rejections have no capsule or audit file. Audit is a bounded local JSONL hash chain, with a pinned head in task state and completed experiment report. It detects accidental modifications and missing tails relative to those anchors; it is neither signed nor tamper-proof against a process with write access to both the file and anchor. A crash between audit append and state save may require a new task. No raw prompts, source or credentials in audit events.

A changed policy invalidates pending previews and governed task resumes. Unfinished legacy tasks require new approval; previously verified legacy tasks can be inspected/revalidated for their existing evidence, not granted new execution. Recreate earlier evolution plans when upgrading. Rollback remains available with the exact existing receipt and a valid audit chain, even after a policy change, for recovery.

## Security boundary

Governance applies to NOVA-controlled execution, not manual invocation of Claude/Codex or hostile processes on the same host. It relies on trusted controller, file system, local operator, native CLI permissions, project scripts and Git. Worktree isolation is not OS isolation. No new filesystem/network sandbox backend is claimed: require_os_isolation true deliberately refuses agent execution until such a backend is implemented and verified. There is no third-party hidden holdout service, independent security audit, signed policy, automatic canary, real-time quota enforcement or certified production security. Use isolated disposable environments and credentials for untrusted projects; do not run them with ordinary local permissions.

No model calls are made by the governance inspection commands. Live provider and environment validation are still required.

## v2.0 module evolution

Module selections and the versioned registry digest are part of new task contracts and benchmark plans. Only built-in module IDs may be selected. Existing governance, provider authorization, protected tests, timeouts, attempt budgets and explicit promotion remain mandatory. Unfinished tasks created before the module registry must be recreated; terminal tasks retain their prior evidence. No arbitrary model-generated prompts, new executable source or skill files may be promoted by this mechanism.

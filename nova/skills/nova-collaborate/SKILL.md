---
name: nova-collaborate
description: Prepare an approved DAG for Claude and Codex to collaborate on disjoint file scopes.
---

# nova-collaborate

Inspect the task and relevant code, then draft a shared contract and 2..8 worker contracts. Assign each worker a provider, explicit acceptance criteria, dependencies and nonoverlapping literal file or directory ownership. Establish any shared interface before dependent work; never assign the same file to two workers. Require trusted integration checks with explicit criterion_checks. If the task or expected paths are sensitive or require DEEP, use the existing single-task workflow instead. Do not weaken project tests or policy.

Prepare a JSON specification following docs/collaboration.example.json in the NOVA repository, or the installed CLI documentation. Show the user the complete specification, provider data sharing, resource limits and planned waves. Use nova collaborate plan --spec PATH for a local preview. The user must approve the exact preview hash. Prefer that the human run nova collaborate run --spec PATH --approve HASH themselves, after confirming both providers may receive source. Do not invent approval or automatically recompute it.

Inspect nova collaborate status OUTPUT and the final normal NOVA task evidence. Worker candidates alone are not verified. Both providers contribute code, so the fresh final reviewer is not a fully independent third-party model. On conflict, blocked verification or interruption, stop and request a revised approved plan; do not merge, deploy or run nested NOVA. Worktrees and file ownership are not a security sandbox.

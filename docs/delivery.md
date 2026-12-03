# v2.0.3 native reliability and delivery

Native task/submit previews now mark a dirty checkout as blocked, exit nonzero in CLI and issue no approval hash. Review, commit or stash deliberately, then obtain a fresh preview. Never silently downgrade if an agent is out of quota. For an explicitly approved low-risk task, --primary codex --mode fast uses only Codex, including review; no cross-provider independence. Sensitive tasks and stricter governance can reject FAST. Availability only means executable found, not authentication or quota.

The task/submit execution result and report include observed input/cache/output/total usage, known_calls counts, check records, linkage summary and same/cross-provider review. Missing costs are null, not zero; this is not a bill or full interactive-session usage. The report is historical, not fresh verification. The optional --verification PATH on nova task accepts reviewed JSON with protected_paths, criterion_checks and browser scenarios. No invented mapping or automatic change to trusted checks. Existing strict-mapping policy remains opt-in and does not prove test independence.

## Deliver a verified candidate

Run from the original project checkout:

    nova deliver TASK_ID

Review the returned baseline, target branch, tree, changed files, evidence hashes and approval_delivery, and inspect the candidate's exact staged diff (git -C WORKSPACE diff --cached). After separate user approval, the agent may call:

    nova deliver TASK_ID --approve EXACT_APPROVAL

This stages the exact verified patch in the original checkout without committing, merging or pushing. The baseline must still match, the original checkout must be clean, the candidate branch, index, evidence, governance and audit must match. Approval binds the patch, target branch, tree and contract. Git apply --check --index is used before staging; the resulting index tree is checked. A stale baseline or previously staged/committed candidate requires manual review or a fresh task. The source tree and evidence remain separate until approval. The worktree is retained.

Review the staged diff, run the project's trusted checks again, then commit only on explicit human approval. No automatic reset, stash, worktree deletion or branch switch. If a post-stage check fails, inspect manually. This is intended for trusted local Git repos; concurrent external processes, hostile git config/hooks/filters and malicious local filesystem access are not isolated. Local hashes are not signatures. Sandbox and independent holdouts remain separate work.

Upgrade the harness, then nova sync in projects; review and commit the changed managed files. Existing candidates whose baseline is changed by the config commit cannot use exact-tree delivery; review those before syncing or run fresh tasks.

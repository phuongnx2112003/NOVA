---
name: nova-status
description: Inspect the status of a named NOVA task.
---

# nova-status

Request the task folder if missing. Run nova status PATH safely quoted. Report phase, workspace, branch, reason and round. Historical status is not a fresh verification. Do not resume or spend more agent calls without approval.

With NOVA v1.2, use `nova tasks --repo .` to find task IDs for the current repository and `nova report TASK_ID --repo .` for historical metadata. These do not run agents or verify the current tree. Do not silently resume a run or claim that a historical verified label is fresh evidence.

NOVA v1.5: use `nova trace TASK_FOLDER` and `nova observe --repo .` for sanitized timing, context and provider-reported usage. Coverage counts matter; null is not zero. Claude cost is a client estimate, not a subscription charge; Codex cost is unknown. Do not expose raw provider events or infer remaining quota.

Use nova_project_status for a bound MCP session or nova inspect --repo . before a new task or maintenance. Explain manifest version versus CLI, checksum conflicts, dirty managed files and verified candidates (same baseline, exact tree at HEAD, stale, or startup failure). Do not equate stale history with delivered or undelivered code. Do not modify anything or auto-resume.

Report external_evaluation separately from controller verification. A required but absent or invalid holdout receipt blocks delivery; do not infer full sandboxing or hidden-test independence from a PASS receipt.

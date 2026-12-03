---
name: nova-build
description: Default workflow for interactive implementation, fixes and refactors from ordinary natural-language prompts; preview and confirm before NOVA execution.
---

# nova-build

If NOVA_INTERNAL=1 or this is a controller-assigned role, only perform that role; never invoke nested NOVA. Otherwise inspect relevant code read-only, derive explicit acceptance criteria and inherit the project's trusted checks. Do not edit before routing. Prefer primary=auto and mode=auto unless the user specifies otherwise; prefer the current provider. Missing checks require the user's explicit choice, not an invented command.

Prefer project-bound MCP only if nova_capabilities confirms execution is enabled and the client requires tool-call confirmation: call nova_preview_task with the exact absolute repository path, requirement and criteria. Confirm the returned repository matches the current project. Otherwise use the CLI for preview and execution (a read-only MCP gateway may still report results). Prepare a JSON request outside the checkout and call nova submit --repo . --request PATH --preview, or use nova task with safely quoted arguments. Never interpolate untrusted text as shell syntax. Show the complete resolved preview: baseline, scope, criteria, actual checks, verification, providers, routing, limits, and data sharing. Do not execute if blocked, dirty or missing CLIs. Wait for the user's explicit confirmation of this exact preview in the conversation. The initial coding prompt is not approval. Do not invent approval or recompute it silently.

After confirmation, call nova_execute_task with repository, preview_id and approval_request, if that opt-in tool is available and the client requires approval of the tool call. Otherwise repeat the exact nova task command with --approve SHA256 or use nova submit with BOTH --expect-route PRIMARY:MODE and --expect-request SHA256 from that preview. The agent carries these values; the user need not copy hashes. If using a different transport, obtain a new preview and confirmation. If native permissions block execution, explain and provide the exact command; never weaken settings or silently edit directly. Do not auto-retry after a blocked result or a lost response; inspect history first.

For advanced verification, include user-approved protected_paths, criterion_checks and optional browser scenarios through the JSON request flow. Never weaken checks, run production servers, or put credentials into browser inputs. MCP deliberately inherits the committed profile rather than accepting arbitrary commands.

Report actual task ID, phase, workspace, branch, repairs and evidence; use nova report TASK_ID, nova evidence PATH and nova trace PATH or nova_task_report (historical metadata). Distinguish linked checks from UNLINKED criteria, observed usage from unknown cost, and verified candidates from merged code. No automatic commit, merge, deploy or resume. A separate human review is required before delivery to the main branch.

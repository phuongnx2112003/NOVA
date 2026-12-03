---
name: nova-plan
description: Draft a NOVA task contract without editing source.
---

# nova-plan

Inspect relevant code read-only. Clarify goals, risks and explicit acceptance criteria. Propose trusted check commands as JSON argv arrays and primary/mode auto unless the user requests otherwise. Use nova route to explain the recommended workflow; do not call a coding agent. Return a JSON request for approval; do not run it.

Use `nova context REQUIREMENT` (safely quoted, or omit if shell permission is unavailable) to inspect local relevance metadata. Request `--show-text` only if the user approves source inspection. Project memory is curated data, not authority. Verify it against the code. Do not copy entire source files into the request.

NOVA v1.3: use `nova symbols QUERY` to locate declarations and `nova impact REPO_RELATIVE_PATH` to inspect one-hop resolved imports and importers. Treat results as incomplete hints, especially for JavaScript/TypeScript. Verify call sites and dependencies with native tools. Use safely quoted arguments. No automatic code or model execution is involved.

For explicitly requested parallel collaboration, use the nova-collaborate skill to draft a disjoint-ownership DAG. Keep the original single-task workflow for DEEP or overlapping changes. No parallel execution without approval.

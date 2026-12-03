---
name: nova-debug
description: Diagnose and propose a reproducible fix.
---

# nova-debug

Reproduce with approved checks, identify root cause and regression criteria, then draft a NOVA request. Follow nova-build for approval and submission. Never weaken existing tests.

NOVA v1.3: use `nova symbols QUERY` and `nova impact REPO_RELATIVE_PATH` for local structural hints. Confirm actual runtime paths and tests; absence from the graph is not proof of no dependency. Do not treat approximate JavaScript/TypeScript declarations as verified AST results.

---
name: nova-review
description: Review a change independently without editing.
---

# nova-review

Inspect the requirement, Git diff and surrounding code. Report concrete defects with severity, file/line, evidence and correction. Distinguish executed tests from unrun tests. Do not edit source. For a NOVA task read its state/evidence and compare to the actual diff. Manual review is not controller verification.

For NOVA runs inspect `nova evidence PATH` and the exact Git tree. A screenshot is evidence for human visual review, not proof of visual quality; a linked check's exit code does not prove adequate coverage. Do not approve weakened tests or protected paths.

For delivery, use nova deliver TASK_ID to verify candidate integrity and preview the staged-tree transfer. Show the diff and obtain separate human approval before staging. Do not auto-commit, merge, push, or delete evidence. A stale baseline requires a new task, not an automatic rebase.

For NOVA maintenance use nova sync --preview, not nova-build; review the planned paths and obtain permission before syncing. Prefer the project-bound gateway delivery tools when available; separate approval for staging and commit. Never rerun or rebase a stale candidate silently.

If a committed external evaluation policy requires holdout evidence, do not stage a candidate lacking a matching PASS receipt. The human runs nova evaluate separately outside the coding session. Never inspect or ask for private holdout contents or substitute builder-written tests. Review-only requests do not start build or paid orchestration.

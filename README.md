# NOVA Personal Harness — v0.1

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

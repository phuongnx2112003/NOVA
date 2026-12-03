# NOVA Personal Harness — v0.3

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

## Native integration (v0.2)

Install/update NOVA, then from a trusted project repository:

```sh
nova init
git status --short
# Review and commit the generated integration files yourself before starting a run.
```

Restart both local coding CLIs. In Claude Code use `/nova-plan`, `/nova-build`, `/nova-review`, `/nova-debug`, `/nova-handoff`, `/nova-learn`, `/nova-evolve`, `/nova-status`. In Codex use the corresponding `$nova-build` etc. via the skill picker. The build skill drafts a request, previews it and invokes the existing pipeline after approval. Shell permission is required; otherwise run the suggested command yourself. Requests belong outside the checkout. Approve actual checks and sharing code with both providers. Do not launch NOVA inside its own worker. Existing instructions are preserved; if an existing CLAUDE.md does not import AGENTS.md, add the import manually if desired.

Edit `.nova/profile.json` to set default primary, workflow and trusted check argv arrays. Defaults deliberately have no checks; NOVA rejects an empty check list. The profile is user-owned. Refresh managed skills using `nova sync`. The installer refuses to overwrite unmanaged files or local edits. Resolve conflicts manually and retain backups. Review generated files before committing; the installer is intended for one process at a time.

JSON request example (save outside repository):

```json
{"requirement":"Add input validation","criteria":["Invalid input is rejected"],"primary":"codex","mode":"standard","checks":[["python","-m","unittest","discover","-v"]]}
```

```sh
nova submit --request /tmp/nova-request.json --preview
nova submit --request /tmp/nova-request.json
```

### Optional integrations

- `nova init --hooks` installs minimal telemetry hooks for both clients if their settings files do not already exist. It refuses conflicting configurations; use `nova hook-config --agent claude` or `--agent codex` to print a snippet and merge manually. Hooks need nova on PATH and native trust/approval. They log only selected event metadata to ~/.nova/telemetry/hooks.jsonl, and are not enforcement gates.
- `nova package --agent claude --output ./nova-claude-plugin` or `--agent codex --output ./nova-codex-plugin` creates a new skills-only plugin directory. For Claude, test with `claude --plugin-dir ./nova-claude-plugin` (namespaced commands). For Codex use the local plugin installation flow supported by your installed version. Avoid duplicate entries by using project skills or plugins, not both. The generator does not publish or install plugins.
- Optional read-only MCP server: `python -m pip install -e '.[mcp]'`; register `nova-mcp` (stdio) with your native client, e.g. `claude mcp add nova -- nova-mcp` and `codex mcp add nova -- nova-mcp` where supported. The server exposes capability and request-schema tools only; it does not launch agents, read source or modify files. Check CLI help and approve registration.

These integrations are local-first; they do not install inside a remote Codex cloud runtime automatically. Skill discovery, hook approval, plugin loading and MCP handshake require live smoke tests on your installed client versions. Learning and evolution skills produce proposals only; they do not automatically store memory or modify the harness.

## Adaptive orchestration (v0.3)

New project profiles default to `primary: auto`, `mode: auto`, `preferred: claude`. Existing profiles are not overwritten by `nova sync`; set auto explicitly if desired. CLI run defaults to auto; direct Python start retains its prior explicit defaults. Explicit modes still work, except known sensitive requests require DEEP.

```sh
nova route "Sửa lỗi chính tả trong README" --prefer codex
nova route "Thêm chức năng đăng nhập" --prefer claude
nova route "Add a search feature" --accept "Existing results still work"
```

Route is a read-only, local explanation. It reports classification, matched English/Vietnamese signals, chosen primary, mode, stages, required and missing executables, and blockers. It does not authenticate or rank models. FAST is used for narrow low-risk signals; ordinary or unknown changes default to STANDARD; sensitive signals require DEEP. Keyword rules can misclassify tasks, so review the result and choose a stronger workflow when warranted.

Auto selection uses an explicit preference and executable availability, not benchmark claims or remaining subscription quota. STANDARD/DEEP need both agents and never silently fall back to FAST. For direct auto CLI runs, review the route first; both providers must be authorized for code sharing. For JSON requests with auto settings, preview first and pass the exact displayed approval_route:

```sh
nova submit --request /tmp/nova-request.json --preview
# Example only: use the approval_route actually printed by preview.
nova submit --request /tmp/nova-request.json --expect-route claude:standard
```

The expectation pins the selected provider and workflow, not the entire request; review the request and trusted checks before execution. The controller stores its decision in state.json. After building, a scope guard examines all staged changed paths; sensitive paths outside DEEP, or more than five changed files in FAST, block the run with a suggested stronger mode. The user must review the retained worktree and approve a new run. No automatic provider expansion or transfer of unverified edits. This is a conservative heuristic, not a complete security detector. No automatic model ranking, quota integration, arbitrary workflow graph execution, or MCTS/LinUCB yet.

After updating NOVA run `nova sync` in each project, review generated changes and commit manually. The new native plan/build instructions understand auto routing. Optional MCP adds read-only nova_route.

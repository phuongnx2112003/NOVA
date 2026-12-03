# NOVA v2.0.2 — Native Agent Experience

## Upgrade in WSL/Linux

    cd ~/NOVA
    source .venv/bin/activate
    git pull --ff-only
    python -m pip install -e '.[browser,mcp]'
    nova --version
    nova launcher
    nova launcher --apply

The launcher command previews or creates user-local shell wrappers under ~/.local/bin for the current virtual environment. Existing different files or symlinks are never replaced. If you previously installed a symlink, inspect it yourself; use it or deliberately remove it before installing wrappers. Add ~/.local/bin to PATH in your shell if needed; keep the virtual environment. The wrappers prepend the venv bin path to subprocess PATH. No shell rc or provider permission settings are changed. On native Windows use your existing installed console scripts.

In each trusted project:

    nova sync
    git status

Review and commit the managed changes before starting a task. Existing custom AGENTS.md/CLAUDE.md are preserved; manually incorporate the default workflow from nova/native.py if they are not managed. Existing modified managed files cause a conflict, not an overwrite. Restart both interactive clients.

## Ordinary prompt, not a command

Open Claude Code or Codex in the committed project, then type a normal implementation request, e.g. "Add a divide function and tests; reject division by zero." The native instructions direct the agent to inspect read-only, activate nova-build or nova-debug, prepare a preview with automatic routing, show the actual criteria, checks, providers, baseline and limits, and wait for explicit conversational approval. After confirmation the agent passes the exact approval hash itself, runs the controller and reports evidence. Do not automatically commit or merge. If the agent lacks permission to launch the controller it must explain the blocker, not bypass it. Explicitly choose a manual workflow if that is what you want.

Read-only questions do not launch a paid pipeline. Plan and review skills remain read-only. Evolution, collaboration, learning changes and handoff need explicit intent. FAST is chosen only by the existing conservative router; no new automatic cost-saving algorithm or live spending cap is introduced.

## Optional MCP gateway (stdio)

Without arguments, nova-mcp retains its read-only route/schema/capabilities tools. To add project-scoped preview, history and report, configure your client's local MCP server command as:

    /home/YOU/.local/bin/nova-mcp --repo /absolute/project --preferred claude

For Codex use --preferred codex. Use your CLI's local MCP configuration UI or inspect claude mcp add --help / codex mcp add --help for the installed version. The configuration must be local and point to the intended project, not be silently installed or committed by an agent. An absolute venv nova-mcp executable is also supported if the launcher is not installed.

Only if you trust that client and project and have enabled per-call confirmation for nova_execute_task, add --enable-execution to the server arguments. Do not auto-allow that tool. Restart client and inspect discovered tools. Never expose this stdio server through a remote endpoint or grant it to an untrusted client.

The gateway requires a clean checkout, committed .nova/profile.json with trusted checks, an exact absolute bound repository path, an unexpired session-local preview ID and matching approval hash. One pending preview, 15-minute TTL, one execution attempt, revalidation of contract, route and governance through existing native submit. No arbitrary check argv, output directory, resume, merge, evolution or collaboration tools. Reports are scoped historical metadata with evidence presence and observed usage, not raw logs. Execution can take longer than client tool timeout; inspect history before any retry. The CLI fallback uses the same approval contract. A tool annotation and hash are not proof of human identity or approval; client confirmation is essential. A malicious local client could call preview then execute without human approval if execution is enabled. Instructions are best effort, not an enforcement boundary. No OS sandbox or new credentials.

## Acceptance on both real clients

1. Ask a read-only explanation. Verify no new NOVA task.
2. Ask for a small implementation change in an isolated project with trusted checks. Verify it previews before editing, and doesn't launch calls before you approve.
3. Refuse the preview. Verify no new task, no changes in source checkout.
4. Ask again and approve in chat. Verify the agent calls NOVA itself, reports task ID/phase and evidence; original checkout remains unchanged.
5. Repeat from the other provider with a different small task.
6. If using MCP, test read-only default and opt-in execution separately, verify confirmation UI, and check wrong repository, expired/mismatched approval and replay are denied.
7. Inspect candidate worktree and independent checks before any merge. Compare matched tasks against direct CLI baseline before claiming savings.

Automated tests cover deterministic integration and gateway contracts, not actual client auto-activation, permission UI, language understanding or authenticated model quality. The original live smoke test is still available.

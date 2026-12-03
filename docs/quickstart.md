# NOVA v1.2 quickstart (WSL/Linux recommended)

## Install

Clone NOVA, use a Python 3.10+ virtual environment and install it:

    git clone https://github.com/phuongnx2112003/NOVA.git
    cd NOVA
    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -e .
    nova readiness

For Windows PowerShell use .venv\Scripts\Activate.ps1. The authenticated CLI and native skill behavior must still be tested on your machine. See readiness.md. Use the v1.2 branch until its PR is merged.

## Onboard a trusted Git repository

    cd /path/to/your-project
    nova onboard

The preview detects conventional Python, JavaScript/TypeScript, Maven, Rust and Go manifests and suggests possible test commands. It does not execute or approve them. Verify commands and dependencies against the actual project; Python tests may use pytest rather than unittest, JS may use another package manager, and suggested scripts may not be meaningful.

    nova onboard --apply --check '["python","-m","unittest","discover","-s","tests","-v"]'

For JS, use actual project scripts, e.g. --check '["npm","run","test"]' --check '["npm","run","build"]'. --apply without --check installs skills but leaves checks unchanged. Existing nonempty configured checks are preserved; edit .nova/profile.json yourself to change them. Existing unmanaged/modified instructions and skills are subject to installer conflict protection. Optional --hooks requires --apply. Review all changes, then commit what you approve. NOVA requires a clean checkout for new runs.

## Preview and execute

    nova task "Add input validation" --accept "Reject invalid input" --accept "Existing valid input still works"

This makes no model calls and shows resolved request, baseline, provider/workflow, missing CLIs, blockers and approval_request. If the profile has no trusted checks, supply --check JSON argv. Optional --primary, --mode and --prefer override project routing settings. Review actual acceptance criteria, test commands and authorization to share source with both providers.

Repeat the exact command with --approve and the printed SHA-256:

    nova task "Add input validation" --accept "Reject invalid input" --accept "Existing valid input still works" --approve APPROVAL_REQUEST_SHA256

If HEAD, resolved request, or route changes, preview and approve again. The command reconstructs a temporary request and calls the existing native submit path. There is no automatic approval. No commit or merge occurs. Keep the printed task folder; inspect its worktree and evidence. The existing /nova-build and $nova-build skills and JSON submit commands remain supported.

## Task history and dashboard

    nova tasks
    nova tasks --phase blocked
    nova report TASK_ID
    nova dashboard --output "$HOME/nova-dashboard.html"

Open the HTML file in your browser. The output must be a new .html file outside the project checkout; choose a new filename for refresh. The dashboard has no server, scripts, network resources or actions that launch agents. It displays historical task IDs, phases, agents, workflows, repair counts, failure categories, lock presence and timestamps. It does not show raw prompts, logs, source or feedback. Keep it private nonetheless. Counts refer to displayed rows; scans are capped at 1,000 entries and report truncation. A lock is only a file-presence signal, not proof that a process is alive. All views are scoped to the exact repository root. Use --runs-dir for a separate run directory. Reports show artifact presence, not fresh validity. For a verified task, use nova resume with the full task folder to recheck integrity; do not resume nonterminal tasks unless willing to invoke agents.

## Acceptance

Run the normal CI/local tests and opt-in live integration as described in readiness.md. Developer experience tests mock agent execution and use disposable Git repositories. No token-saving or production-safety claim follows from those tests.

# v2.0.5 native workflow intelligence

## Why this release exists

Actual Codex interactive sessions could prepare and approve a FAST task but were blocked at run storage and subsequently Git worktree creation. The shell sandbox protects paths outside the checkout and Git metadata. Do not chmod Git, grant broad additional writable roots, turn off the client sandbox, or run the controller inside a restricted shell and hope it can write.

NOVA already automatically creates a run folder and worktree; it needs a suitable execution environment. The new launcher opens a client with a session-local project-bound stdio MCP gateway. The gateway process, when launched by the client host with the launching account's rights, performs normal controller orchestration, not the interactive shell. Its own preflight runs before issuing a hash. A host that also restricts MCP filesystem/network access will still be blocked. Client approval modes are requested, not proven by a server-side hash.

## WSL setup and use

Merge reviewed PR and update the harness from a normal WSL terminal:

    cd ~/NOVA
    source .venv/bin/activate
    git switch main
    git pull --ff-only
    python -m pip install -e '.[browser,mcp]'
    nova --version

In the project, inspect before syncing:

    cd ~/duan_navo
    nova inspect
    nova sync --preview

Review any configuration conflicts, same-baseline candidates and stale candidates. With explicit approval:

    nova sync
    git diff --check
    git diff
    git status --short

Review and commit only managed changes you approve. Do not automatically commit or rebase a candidate. A config commit changes the Git baseline; historical candidates remain preserved. Do not treat stale as already delivered. Verify actual code if necessary.

From a normal WSL terminal in the project, preview the session:

    nova open --client codex --enable-execution --only codex --preview

Then open the client:

    nova open --client codex --enable-execution --only codex

The explicit --only codex flag is for a user-confirmed single-provider session (e.g. Claude out of quota). It proposes FAST, still subject to routing and governance and fresh approval. It does not detect quota automatically. Remove --only codex when cross-provider use is permitted. No persistent client config or shell configuration is modified. The launcher is one command each session rather than plain codex; this avoids editing global settings. Existing manually configured gateways still work. Read-only is the default when --enable-execution is omitted. For Claude, nova open --client claude --enable-execution uses inline MCP JSON; Claude permissions remain user-controlled.

The client must expose the bound NOVA server, and its mutating tools must prompt on each call. Use client MCP inspection (e.g. /mcp in Codex if supported). Do not approve persistent access or proceed if confirmations are absent. Codex uses session config overrides for the MCP command/args and tool prompt policy (see https://developers.openai.com/codex/config-reference); client version and actual permission UI still require acceptance. Claude CLI support must also be checked locally. Do not use this launcher inside an already restricted Agent shell. MCP does not automatically escape host restrictions or grant privileges.

In the interactive client, enter only the ordinary requirement:

    Thêm chức năng tính lũy thừa vào Calculator.

Agent inspects project status, selects the gateway, displays scope, baseline, checks, criteria and provider route, then waits for your confirmation. Separately approve the client tool call. NOVA creates storage and Git worktree itself. Review result, evidence and usage. To stage delivery, approve a separate delivery preview and tool call. Never auto-commit or merge.

## Boundaries

- Permission preflight creates and removes small temporary files, not Git branches or tasks; read-only status does not probe. Actual permissions can change or Git/agent startup can fail later. Startup failures retain a minimal marker when possible, no automatic cleanup.
- Existing run storage remains ~/.nova/runs for compatibility; the gateway scopes access by repository, not an OS-enforced per-project storage boundary. Do not give the interactive shell write access to all history.
- Read-only delivery preview no longer acquires run.lock or applies the patch; application revalidates under the run lock and checks the exact patch before staging. Preview is optimistic, not concurrency isolation.
- Maintenance uses nova sync --preview and explicit nova sync, not nova-build. Conflicts with edited or unmanaged files are refused. Manifest checksums are not publisher signatures.
- Client-side prompt policy, hashes, and tickets are not independent human authentication. No separate authorization service, OS sandbox, hidden holdout, or automatic quota detection is added in this release.
- Session tool timeout is 7200 seconds; a long or interrupted task may outlive a client timeout. Inspect history; never automatically retry. Client MCP configuration, permissions and provider login may differ by version.
- Unit tests and stdio transport smoke do not prove real client tool permissions or nested provider execution. Live acceptance is needed on WSL.

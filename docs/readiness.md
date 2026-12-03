# NOVA v1.1 — audit and readiness checklist

## Findings addressed
- Request approval previously pinned only provider/workflow. Full resolved request plus HEAD and route is now hashed. Preview again after any change. Native requests cannot remove protected paths configured in the project profile.
- Evidence could survive from a prior failed round; canonical reports are removed on replay. New verified tasks bind security/evidence/review/verification files by SHA-256; resume invalidates modified or missing reports. Promotion checks the actual holdout tree and report hashes.
- Corrupt phase or mismatched worktree could allow incorrect transitions or staging. Validate capsule location, branch and phase before execution; disallow run storage inside source repo.
- Diff disclosure could include removed secrets or unchanged context lines. Heuristic gate scans all three line types; no textconv or rename detection in reviewer diff. Secret cleanup requires separate manual review. No guarantee of redaction.
- POSIX child process groups are killed on timeout or keyboard interrupt. Detached descendants may escape; native Windows still has direct-process timeout only.
- Reject boolean criterion IDs and boolean resource limits. Atomic JSON writes use unique temporary files.

## Install and local acceptance (WSL/Linux recommended)

    python -m pip install -e .
    nova readiness
    python -m unittest discover -s tests -v

Version probes do not authenticate. Sign in to both official CLIs, ensure both have permission to process the disposable fixture, and explicitly opt in to live paid calls:

    NOVA_TEST_LIVE_AGENTS=1 python -m unittest discover -s tests -p test_live_agents.py -v

This runs cross-agent review in both directions on a temporary Git repository with one independent check, no real project data, and zero repair rounds. It is not a benchmark of model quality. The temporary repository and reports are deleted after the test; inspect failure output. Do not enable in unattended CI.

For native integration, create a separate disposable Git project, run nova init, review/commit generated files, restart each CLI and inspect /nova-build or $nova-build. Check preview and authorization of both providers. Test optional hooks, plugins and MCP independently if used. For manual native request approval:

    nova submit --request /tmp/request.json --preview
    nova submit --request /tmp/request.json --expect-route CLAUDE_OR_CODEX:MODE --expect-request APPROVAL_REQUEST_SHA256

Use exact printed values. This hash is not a signature or authorization boundary against a malicious local process. Direct nova run remains a human CLI command and does not use the project profile unless explicitly configured; protect test paths via --verification. No auto merge/deploy.

## CI and packaging
CI covers Windows, Ubuntu and macOS logic tests and optional Chromium on Ubuntu. A wheel-install job checks packaged skills and CLI version from outside the checkout. Live agent test is opt-in and skipped in ordinary CI. No dependency vulnerability audit or independent penetration test is claimed.

## Release acceptance gates
- [ ] Latest CI and wheel installation pass.
- [ ] Local readiness output shows both CLI versions.
- [ ] Both live cross-agent directions pass.
- [ ] Native skill discovery and approved submission work in both CLIs.
- [ ] Optional browser/MCP/hooks verified in the actual environment if used.
- [ ] Inspect real project smoke result and independent tests before adoption.
- [ ] Evaluate real task quality/time/usage against direct CLI baseline before claiming improvement.

## Remaining limitations
Native Windows CLI and process-tree behavior, genuine provider sessions, token/cost accounting, external holdout isolation, OS/network sandbox, secret scanning completeness, and automated vulnerability scanning are not proven. Existing native settings, Git hooks, subprocesses and credentials can affect execution. Use trusted repositories and isolated test credentials. Local report hashes are integrity checks, not signed attestations. Existing v1.0 verified tasks lack report hashes; re-run important tasks for new evidence. v1.0 experiment plans require recreation. Production readiness remains conditional on actual environment and use.

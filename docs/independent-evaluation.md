# NOVA v2.1.0: isolated external evaluation, first increment

## Scope and threat model

This release adds a separately approved, opt-in Docker evaluator and required delivery gate. It does **not** sandbox native Claude/Codex agents or their normal trusted checks. Their existing host permissions, Git commands and provider credentials are not changed. The existing require_os_isolation governance flag continues to reject a full pipeline that claims OS isolation. Do not enable that flag expecting this evaluator to satisfy it.

The evaluator exports regular tracked blobs directly from the frozen verified Git tree (no working tree, checkout filters, Git archive export rules, symlinks or submodules). It rejects sensitive filenames and bounded size violations. Each check runs in a new Linux Docker container with a pinned local image ID, no network, no host credentials or Git mount, read-only root and inputs, nonroot UID, dropped capabilities, no new privileges, memory/CPU/process limits, bounded /tmp and timeout. Docker's default seccomp profile is retained. The host uses a trusted local Docker daemon at /var/run/docker.sock, not a remote context. No Docker socket is mounted inside the container. No automatic pull, install, sudo, permission change or host test fallback. Docker and the host image must be trusted; Docker is not a VM, and kernel/container escape risk remains. A script can be affected by adversarial candidate behavior in its own process; these are behavioral checks, not proof of arbitrary malicious code correctness. Tracked blobs can themselves contain secrets; review the repo and image before evaluation.

Holdout scripts and manifest are supplied by the human or separate evaluator, outside source and NOVA run storage. Commit only the manifest digest and image ID before the task. The suite's exact criteria must match the approved task. All criteria must have at least one explicit check. Builder receives no script content or holdout output from NOVA; separate host users or storage permissions are required to prevent a hostile native agent from discovering a same-user file. This is independent *authorship and execution*, not a cryptographic guarantee of hidden tests or human identity. Local receipts and hashes can be tampered with by a privileged local process. No holdout log contents are retained or passed to repair. One attempt per task, including failures or interruption; a new task and explicit approval are required to retry. Do not use this as an automatic self-evolution benchmark. 

## Install / smoke

In a trusted WSL/Linux terminal (outside an Agent), update the NOVA environment. Docker must already be installed and authorized by the user. Check:

    docker version
    docker info

For the disposable test fixture only, explicitly fetch the official Python image:

    docker pull python:3.12-slim
    cd ~/NOVA
    NOVA_TEST_EVAL_IMAGE="$(docker image inspect python:3.12-slim --format '{{.Id}}')" \
      .venv/bin/python -m unittest discover -s tests -p test_evaluation.py -v

No live model calls. The live test checks isolated read-only mounts, nonroot user, absence of socket and secret env, network namespace and required delivery gate. Ordinary unit tests mock only the evaluator subprocess, preserving real Git/controller/evidence/delivery behavior. Smoke uses an explicit test image pull; production evaluation requires a reviewed immutable local ID and uses --pull=never.

## Opt in per project and task contract

Default projects remain unchanged. For a task requiring this gate, arrange the exact approved criteria and independently author private Python check scripts before starting. Store the suite in a trusted external directory not readable by an untrusted Builder; do not ask the Coding Agent to create the holdout. Example external suite.json (replace the SHA-256 string with sha256sum of the actual script):

    {
      "version": 1,
      "criteria": ["power(2, -3) equals 0.125"],
      "checks": [
        {"id":"negative-exponent","file":"check.py","sha256":"<64 hex>","criteria":[1]}
      ]
    }

Example independently authored check.py:

    import sys
    sys.path.insert(0, "/candidate")
    from calculator import power
    assert power(2, -3) == 0.125

The scripts execute as isolated Python (-I -B) with working directory /candidate, no installation. Use separate processes or black-box protocols where practical to reduce interference by the code under test. Exit status is the only pass signal. The local image must contain all necessary dependencies. The manifest and scripts cannot be symlinks at the file level, and paths are validated. Human-authored criteria and script digests are the contract; do not blindly map a generic test to all criteria.

Create .nova/evaluation.json in the project with the reviewed immutable local Docker image ID and exact digest of suite.json:

    {"version":1,"image":"sha256:<64 hex>","suite_sha256":"<64 hex>","timeout":30}

Review and commit the policy before creating the NOVA task. The policy is protected, hashed into the native preview and task contract, and checked at runtime. Evaluation is an additional gate to existing governance; it never substitutes for trusted checks or review. The existing check/time ceilings also bound evaluation (separate evaluation budget, not a live global cap). The suite must match the task's exact criteria; if the Agent proposes different criteria, do not approve that task. No automatic modification of the policy, tests or criteria.

## Evaluate and deliver

After the controller reports verified, the human opens the trusted terminal in the original project. The target must still be clean at the task's baseline.

    nova evaluate TASK_ID --suite /absolute/private/suite.json

Review the returned candidate tree, criteria mapping IDs, image ID and approval_evaluation. Then explicitly run:

    nova evaluate TASK_ID --suite /absolute/private/suite.json --approve EXACT_HASH

The approved execution runs only checks in the isolated container. A missing image, Docker permission failure, unsupported mount, timeout, or cleanup failure blocks. A failed test yields FAIL. The receipt binds task, base, tree, evidence, policy, image, suite digest, approved check metadata and exit codes. The run's own lock serializes evaluation with delivery; the tree and evidence are rechecked afterward. Preview does not execute Docker. The Docker environment can change; no backend availability guarantee until execution. Failed or interrupted attempts remain retained; if cleanup fails inspect the named container manually. The host user is responsible for daemon trust and local permissions.

Only after PASS may the Agent present the normal delivery preview. The CLI and MCP delivery use the same gate, revalidate the receipt and bind its hash to the separate delivery approval. No automatic stage/commit/merge/push. Controller verified is not the same as an external holdout PASS; NOVA report distinguishes these. A manual Git operation outside NOVA is outside its enforcement.

## Remaining work for v2.1

Full Planner/Builder/Reviewer and ordinary check isolation, trusted provider credential broker, independent human approval authority, signed/remote evidence anchors, hidden evaluator service with distinct identity, and robust protection against adversarial test interference remain future increments. Do not claim release-wide security certification. Existing native workflow remains the default; strict holdout setup is explicit and task-specific rather than an automatic long user prompt.

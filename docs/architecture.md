# NOVA — implementation architecture

```mermaid
flowchart TD
 U[Developer intent + acceptance criteria + trusted checks] --> O[Local Python orchestrator]
 O --> W[Dedicated Git worktree]
 O --> P[Primary planner]
 P --> D{Deep mode?}
 D -->|yes| C[Secondary plan critique]
 D -->|no| B[Primary builder]
 C --> B
 B --> T[Snapshot + actual check subprocesses]
 T --> R[Reviewer: other CLI in standard/deep]
 R --> Q{Checks + review + unchanged tree}
 Q -->|pass| V[Verified candidate: manual commit]
 Q -->|repair budget| B
 Q -->|blocked or exhausted| X[Blocked]
 O --> S[(Local state and artifacts)]
 T --> S
 R --> S
```

The controller owns transitions and executes checks outside the model. Each run has a versioned source baseline, explicit acceptance contract, isolated worktree, local state, logs, review and evidence. State is written atomically and a per-run lock prevents concurrent NOVA execution. Agent responses are never treated as test exit codes. All code changes are staged only in the task worktree, not merged. The same official CLI can play any role. Fresh invocations reconstruct context from the contract, plan, feedback and current workspace instead of sharing proprietary sessions.

| Target v3.0 layer | v0.1 implementation | Later |
|---|---|---|
| Intelligence | Explicit intent/criteria, manual mode | Risk classifier, preference engine |
| Orchestration | Bounded state machine, three modes | Dynamic routing, DAG, resource quotas |
| Context | Contract/plan/feedback handoff | Retrieval, native compaction hooks |
| Native integration | CLI adapters | SDK, skills, hooks, plugins, MCP |
| Execution | Worktree, one writer | OS sandbox, parallel workers |
| Verification | Actual exit codes, review schema, tree binding | Protected tests, browser/scenario checks |
| Observability | Phase history, transcripts, test logs | Structured events, redaction, metrics |
| Knowledge | Local task artifacts | Curated project/experience memory |
| Evolution | Evidence for later analysis | Failure distillation, experiments, MCTS, LinUCB |
| Governance | Bounded retries, native permission modes, no merge | Enforced policies, protected contracts and approval workflow |

No claim of autonomous learning or production-grade security in v0.1. Add features only when evaluation demonstrates benefit.

## v0.2 Native integration

```mermaid
flowchart TD
 A[Canonical packaged skills] --> I[nova init / sync]
 I --> C[Claude project skills]
 I --> D[Codex project skills]
 C --> R[Approved JSON request]
 D --> R
 R --> P[nova submit preview]
 P --> U[User approves checks and scope]
 U --> E[Existing v0.1 controller]
 E --> S[Worktree and evidence]
 C --> H[Optional metadata hooks]
 D --> H
 M[Optional read-only MCP] --> C
 M --> D
 A --> G[Skills-only plugin packaging]
```

The native installer owns only its managed files, records content hashes and refuses collisions or local edits. Existing AGENTS.md and CLAUDE.md are preserved. Project defaults are user-owned. Skills are advisory; approval, native permissions and completion checks remain in the controller and client. NOVA_INTERNAL marks worker calls to prevent accidental recursion, not malicious subprocesses. Hooks are observational and optional. MCP exposes capability/schema tools, not privileged actions. Adaptive routing and automatic learning/evolution remain future work.

## v0.3 Adaptive orchestration

```mermaid
flowchart TD
 R[Requirement and criteria] --> A[Local intent and risk rules]
 A --> W[Workflow router]
 W --> P[Primary preference and executable availability]
 P --> C[Compose actual runtime stages]
 C --> V[Preview and user approval]
 V --> E[Existing execution state machine]
 E --> G[Late changed-path scope guard]
 G -->|within policy| T[Checks and review]
 G -->|risk increased| B[Blocked; suggest stronger workflow]
 T --> S[Versioned decision and evidence in task state]
```

Routing is deterministic, bilingual for defined keywords, and versioned. It does not introduce model-based inference or performance estimates. Workflow composition describes existing runtime mechanisms and maps to executable FAST/STANDARD/DEEP paths, not an arbitrary DAG. Auto JSON submissions pin approved primary:mode; missing required CLIs block auto runs. Existing explicit profile selections remain unchanged unless sensitive-risk policy requires DEEP. Late escalation blocks instead of automatically starting more agent calls. Governance, stronger sandboxing, context retrieval and measured adaptive performance remain future work.

## v0.4 Context engineering

```mermaid
flowchart TD
 T[Contract + current role] --> R[Bounded lexical retrieval]
 G[Committed path inventory] --> R
 M[Curated committed project memory] --> R
 R --> B[UTF-8 byte budget]
 B --> P[Role-specific context pack]
 P --> A[Existing Claude or Codex adapter]
 P --> L[Context selection metadata]
 S[State machine] --> C[Portable checkpoint]
 C --> H[Handoff or resume]
 H --> T
```

Planner and Builder receive relevant excerpts and selected project facts. Reviewer receives curated facts and the controller's independent diff, not the builder's reasoning transcript. The user owns project memory; the runtime does not promote it. Context metadata and checkpoints are local. Source retrieval is bounded lexical search, not a full dependency graph. Budget measures supplemental UTF-8 bytes, not native token use. Controller-level checkpoint reconstruction complements but does not replace native context compaction. Mid-task provider migration and semantic retrieval remain future work.

## v0.5 Advanced verification

```mermaid
flowchart TD
 B[Candidate Git tree] --> P[Protected path and added-line secret gate]
 P -->|fail| X[Blocked]
 P -->|pass| T[Trusted subprocess checks]
 T --> S[Optional local browser scenarios and mock responses]
 S --> R[Independent or FAST self review]
 R --> E[Criterion evidence contract bound to tree]
 E -->|all checks and review pass| V[Verified candidate]
 E -->|fail| L[Bounded repair or blocked]
```

Verification policy is resolved before execution and persisted in task state. Default protected paths cannot be removed via request. Browser config is optional, user-approved, and executed from the task worktree; screenshot artifacts are for manual visual review. The security gate and context filtering are heuristics, not an OS sandbox. Criterion links are optional for backward compatibility. Unlinked criteria are labeled rather than presented as deterministic coverage. Full holdout isolation, visual scoring, dependency scanning integration, comprehensive accessibility and multi-service twins remain future work.

## v0.6 Knowledge and learning

```mermaid
flowchart TD
 E[Execution and verification] --> O[Structured attempt and round observations]
 O --> S[Local task state and experience summary]
 S --> F[Failure classification]
 H[Explicit human feedback] --> D[Draft lessons and preferences]
 F --> D
 D --> V[Human validates against evidence]
 V --> M[Approved committed project memory]
 M --> C[Existing context engine]
 S --> P[Project-scoped aggregate metrics]
 P --> X[Future evolution experiments]
```

The learning loop is separate from the delivery gate. Structured observations and elapsed time do not expose raw logs in the experience summary. Local task state remains authoritative and historical. Learning emits draft templates, not inferred root causes. Human feedback is explicit and separate from verification. Only manually approved and committed memory enters subsequent context; no automatic change to skills, routing or governance. Metrics describe observed tasks, not causal model comparisons. Experimentation, automatic candidate generation and promotion remain future work.

## v1.0 Controlled configuration evolution

```mermaid
flowchart TD
 O[Local observed failure counts] --> C[Allowlisted configuration candidates]
 P[Current profile + approved pinned benchmark suite] --> C
 C --> S[Grid / bounded UCT / LinUCB]
 S --> D[Development trials via actual NOVA pipeline]
 D --> S
 D --> W[Freeze single winner]
 W --> H[Paired baseline / winner holdout trials]
 H --> G[No regression + all candidate checks pass + measured improvement]
 G -->|eligible and human approved| A[Profile-only promotion + backup receipt]
 G -->|otherwise| R[Reject]
 A --> B[Manual canary / Git review / rollback]
```

The search space is a closed composition of executable configuration knobs, not arbitrary code generation. UCT explores a tree of configuration prefixes without repeated candidates; LinUCB fits a shared regularized linear model using configuration and suite-context features. Both use actual dev outcomes with a small elapsed-time penalty. Holdout results never update search. The promotion gate requires complete matching evidence, at least two repeats, all candidate holdout tasks verified and no paired regression. It is a screening rule, not statistical significance. AHE-inspired failure observations guide candidate ordering; root-cause inference and autonomous skill/source rewriting are deferred. Separate experiment artifacts from normal task metrics. Governance remains human approval, protected checks, constrained changes and exact-byte rollback; local files and native CLI permissions are not a hostile-code security boundary.

## v1.1 Audit hardening

Native approval binds the resolved request, Git baseline and selected route. Canonical evidence reports are invalidated on replay and hashed on verification; resume and promotion recheck hashes. POSIX timeouts/interruption terminate the ordinary process group. Unknown phases and mismatched workspaces fail closed. These controls mitigate accidental misuse; local files, agent tools and subprocesses remain trusted and OS/network isolation is not provided. See readiness.md for limitations and verification procedure.

## v1.2 Developer experience

`onboard` → project profile and native installer; `task` → temporary request → existing native preview/approval/submit; `tasks`/`report` → project-scoped capsule metadata; `dashboard` → escaped offline HTML snapshot. No new execution authority, automatic test approval, web service or background worker. All runtime gates remain in the existing controller.

## v1.3 Advanced context

Filtered committed-path inventory → bounded source scan → Python AST / JS-TS heuristic / lexical fallback → symbol and local import index → hybrid relevance → bounded one-hop neighbor selection → progressively reduced line excerpts under the existing UTF-8 budget. Parser cache is bounded and process-local; changed content gets a new cache entry. Reviewer still receives no automatic source excerpts. Code graph edges are static import hints rather than a complete dependency or call graph. See docs/context.md.

## v1.4 Multi-agent collaboration

```mermaid
flowchart TD
 A[Approved shared contract + explicit worker DAG] --> B[Validate ownership / risks / checks / baseline]
 B --> C[Topological scheduler]
 C --> D[Claude worker worktree]
 C --> E[Codex worker worktree]
 D --> F[Validated incremental patches]
 E --> F
 F -->|ancestor patches only| C
 F --> G[Deterministic Git patch integration]
 G --> H[Standard runtime verification, no repair]
 H -->|all checks + review pass| I[Verified candidate, human review]
 H -->|failure| J[Blocked, retained artifacts]
```

Maximum eight worker nodes, at most two concurrently (one per provider). Each worker plans and builds on its own detached worktree at the approved baseline plus transitive ancestor patches. Only its incremental delta may be exported. Protected paths, ownership overlap, secret heuristics, nonregular/binary changes and unexpected scope block. Final capsule is a normal NOVA task initially blocked until all patches are applied; it enters verification without a new builder call and with zero repairs. Existing evidence gates and project protections remain in force. The final reviewer uses a fresh call, but is a provider that also contributed to the task. Do not interpret it as independent third-party certification. Collaboration reports and worktrees are retained, separate from ordinary run metrics; worker calls are not included in normal agent performance metrics. No distributed workers, automated task decomposition, OS sandbox or automatic conflict repair.

## v1.5 Deep observability

```mermaid
flowchart TD
 A[Claude Code JSON result] --> N[Usage normalization]
 B[Codex JSONL completed turn] --> N
 N --> C[Per-call metadata + monotonic timing]
 D[Context retrieval and trusted checks] --> C
 C --> R[Normal task capsule]
 C --> W[Collaboration worker telemetry]
 R --> O[Local trace and aggregate reports]
 W --> O
 R --> E[Benchmark trial usage coverage]
 O --> Q[Matched trace comparison and post-run audit]
 E --> F[Existing evolution report]
```

The adapters preserve the existing string result interface; only sanitized usage counts travel with the answer. Context and call duration are measured separately; test and browser invocations also record duration. Worker elapsed sum is not parallel wall time. Unknown, invalid and legacy usage is represented by null and explicit coverage, never fabricated as zero. Claude's reported client-side cost estimate is not actual billed spend; Codex cost is not available. Search reward, promotion policy and quality gates remain unchanged. No external telemetry service or dependency, no full native tool event trace, and no online token/cost limit.

## v1.6 Governance plane

Project policy → normalized digest → preview/contract binding → pre-call authorization and persisted attempt limits → protected-path verification → local chained audit → promotion gate. Delivery, collaboration and configuration evolution consult the controller policy. Policy changes invalidate pending approval and governed resume. Distinct holdout repositories are optional; they are not hidden or OS-isolated. There is no new OS sandbox, signed log, external authorization service, real-time token cap, or automated canary. See docs/governance.md.

## v2.0 Modular evolution

Historical task observations → failure-associated hypotheses → closed module registry → approved module composition experiment → development search (UCT/LinUCB/grid) → frozen candidate → holdout gate (quality, latency or complete observed token objective) → explicit human promotion → project profile → normal delivery/collaboration runtime. Registry and module configuration hashes bind runtime contracts and benchmark plans. Reviewer, checks, security policy and protected tests remain unchanged. No autonomous source mutation, untrusted plugin loading or automatic activation. See docs/modular-evolution.md.

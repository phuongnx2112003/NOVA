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

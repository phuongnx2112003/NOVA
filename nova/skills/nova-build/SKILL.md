---
name: nova-build
description: Run the NOVA cross-agent pipeline for an explicitly approved change.
---

# nova-build

If NOVA_INTERNAL=1, implement only the supplied controller task; never launch a nested NOVA run. Otherwise inspect relevant code and .nova/profile.json if present. Draft JSON with requirement, criteria, primary, mode, checks (nonempty trusted argv arrays unless inherited from the profile). Prefer primary=auto and mode=auto unless the user requests otherwise. Set preferred to the current agent if known. Preview resolves the actual primary, workflow, required providers and checks. Show the request and obtain approval of scope, actual checks and sharing code with both providers. Write the approved JSON to a temporary file outside the repository. Run nova submit --repo . --request PATH --preview, with PATH safely quoted. Show the resolved routing and reasons; obtain approval for the actual providers, checks and workflow. Do not run if blockers or missing_agents are reported. Then run nova submit --repo . --request PATH --expect-route PRIMARY:MODE using approval_route from preview. If the route changes, preview and ask again. Never interpolate requirement text into shell syntax. If native permissions block execution, give the user the command instead; do not bypass permissions. Do not run on a dirty checkout. Report task folder, phase and evidence. Do not merge or deploy.

If advanced verification is needed, include a user-approved verification object: protected_paths (literal repository paths), criterion_checks (all criterion IDs to check-1/browser-1 etc.), and optional browser scenarios. Never invent a test command, run a production server, or put real credentials into browser inputs. Check the resolved policy in preview. Use `nova evidence PATH` to report historical gate results and distinguish linked checks from UNLINKED criteria.

Required in v1.1: show the complete resolved preview (including Git baseline and approved providers/checks). After human approval, pass BOTH `--expect-route PRIMARY:MODE` and `--expect-request SHA256` using the exact preview values. Never recompute a new approval silently after the request or baseline changes.

NOVA v1.2 also offers `nova task REQUIREMENT --accept CRITERION` for a local preview using project defaults. The human can repeat the exact command with `--approve APPROVAL_REQUEST` from the preview. This is an alternative to the JSON request flow, not a bypass of approval. Do not launch paid runs without the user's approval.

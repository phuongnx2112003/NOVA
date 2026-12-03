---
name: nova-build
description: Run the NOVA cross-agent pipeline for an explicitly approved change.
---

# nova-build

If NOVA_INTERNAL=1, implement only the supplied controller task; never launch a nested NOVA run. Otherwise inspect relevant code and .nova/profile.json if present. Draft JSON with requirement, criteria, primary, mode, checks (nonempty trusted argv arrays unless inherited from the profile). Default primary to the current agent if known. Show the request and obtain approval of scope, actual checks and sharing code with both providers. Write the approved JSON to a temporary file outside the repository. Run nova submit --repo . --request PATH --preview, with PATH safely quoted. If the resolved request differs, obtain approval again. Then run nova submit --repo . --request PATH. Never interpolate requirement text into shell syntax. If native permissions block execution, give the user the command instead; do not bypass permissions. Do not run on a dirty checkout. Report task folder, phase and evidence. Do not merge or deploy.

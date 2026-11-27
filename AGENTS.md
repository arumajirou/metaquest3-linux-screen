# VR Platform Development Rules

## Mandatory safety

- Preserve the working WiVRn and WayVR production setup.
- AMD iGPU is the VR GPU.
- NVIDIA RTX 5070 Ti is reserved for AI workloads.
- Golden encoder baseline: AMD VAAPI H.265.
- Never execute legacy launchers during development tests.
- Never perform recursive chown or chmod.
- Never delete live IPC directories.
- Never use broad process-name matching to terminate processes.
- Never upload PINs, cookies, pairing keys or portal tokens.
- Never copy private baseline files into the repository.
- No driver, CUDA, firewall or system package changes without approval.
- No push, pull request, merge or release without approval.
- No automatic production deployment.

## Verification

- Use isolated fixtures and mock adapters first.
- Distinguish capability discovery from actual runtime verification.
- Never report unexecuted tests as PASS.
- Preserve Run IDs, exit codes and evidence.
- Use fast local checks during development.
- Execute full CI only at the final quality gate.
- Hardware-only tests require actual hardware evidence.

## Improvement loop

Observe -> Diagnose -> Plan -> Change ->
Test -> Measure -> Judge -> Accept/Rollback.

Every loop must have bounded retries, timeout,
resource limits, and explicit stop conditions.

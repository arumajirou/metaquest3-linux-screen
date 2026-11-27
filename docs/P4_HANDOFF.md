# P4 local experiment handoff

Status: PARTIALLY_VERIFIED. Hardware observations are from user-supplied local run logs, not remote CI.

- P4-008: 6 virtual + 2 physical outputs, 120 s hold and restoration verified.
- P4-009: layout, mixed 720p/1080p/1440p/4K, scales 1/2, independent removal/recreation verified.
- P4-010A/B: sequential and concurrent capture of six virtual outputs verified.
- P4-010C/D: synthetic damage and update frequency comparisons completed. These are not actual application frame-rate controls. Performance targets remain unmet.
- P4-010E: BLOCKED before worker launch: Python GI reports Namespace GstAllocators not available. Gst itself is available. No DMA-BUF or encoding conclusion yet.

Run from repository root:
```bash
bash scripts/p4/preflight-memory.sh
bash scripts/p4/check-memory-dependency.sh
```
The second command only simulates an APT transaction. Package ownership is a candidate, not yet confirmed on the target system. Do not install without approval.

## Local source import
The hardware-tested native client, worker, controller and pattern are currently outside Git in local state directories. Do not copy entire state directories, environment snapshots, binary files, logs or private configuration. Import reviewed source files only after checksum verification and secret scanning. The remote preflight does not create displays or run production launchers. It is not yet a complete P4 backend.

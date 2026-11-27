# VR Platform Requirements

Status: APPROVED SCOPE
Implementation status: PROPOSED

REQ-001 Independent VR management platform.
REQ-002 Dynamic physical and virtual displays.
REQ-003 Up to eight screens as a validation target.
REQ-004 Resolution and refresh-rate optimization.
REQ-005 Layout, curvature, presets and restoration.
REQ-006 Multiple input modes with conflict prevention.
REQ-007 VR, MR and passthrough modes.
REQ-008 Virtual keyboard and Japanese IME.
REQ-009 VR launcher and workspace management.
REQ-010 Use-case-based quality and latency optimization.
REQ-011 Encoder and codec comparison.
REQ-012 Network measurement and optimization.
REQ-013 Staged benchmarks and Optuna tuning.
REQ-014 Dynamic multi-objective quality gates.
REQ-015 Self-healing and blackout recovery.
REQ-016 Quest session lifecycle management.
REQ-017 IPC and dependency health monitoring.
REQ-018 Transactional configuration and rollback.
REQ-019 CLI, REST API, Web UI and VR UI.
REQ-020 Observability and experiment management.
REQ-021 Notifications and automatic reports.
REQ-022 Security and permission separation.
REQ-023 Recursive research and fact checking.
REQ-024 Verification harness and final CI.
REQ-025 Integrated development and staged rollout.

## Golden baseline

- WiVRn Flatpak 26.9.
- WayVR AppImage 26.2.1.
- AMD PCI 0000:71:00.0.
- NVIDIA PCI 0000:01:00.0.
- Resolve DRM devices by PCI identity, not fixed node numbers.
- AMD VAAPI H.265.
- PipeWire ScreenCopyCpu / SHM / BGRA.
- HDMI-A-1: 1920x1080 at 60Hz.
- DP-1: 3840x2160 at 30Hz.

## Provisional performance targets

- Eight screens: two physical and six virtual.
- 4K multi-screen stress tests are experimental.
- Quest refresh rate target: 90Hz.
- End-to-end latency P95 target: 50ms.
- Network RTT P95 target: 10ms.
- Packet loss target: <= 0.1 percent.
- Dropped frame target: <= 1 percent.
- Encoder latency P95 target: 8ms.
- AMD utilization P95 target: <= 85 percent.
- Stability test target: eight hours.

Targets are not measured results or guarantees.

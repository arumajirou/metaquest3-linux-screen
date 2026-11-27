# Native ScreenCast experimental baseline

Status: PARTIALLY_VERIFIED.

These files preserve the locally tested P4-010D
experimental source baseline without modification.

Source run:
native-adaptive-20261127-210435-805037

This is an experimental snapshot, not a production
launcher or a standalone installable backend.

Verified on the original hardware:
- Native virtual display creation and cleanup.
- Six virtual and two physical displays.
- Mixed resolutions and scales.
- Dynamic creation and removal.
- PipeWire concurrent capture.
- Synthetic adaptive-update benchmarks.

Not yet verified:
- Direct GstAllocators buffer inspection.
- DMA-BUF end-to-end zero-copy.
- Native hardware encoding.
- Quest rendering and headset integration.
- Production CLI/API integration.

Do not run worker.sh directly from this directory.
It still requires a dedicated run directory and
locally derived runtime configuration.

Runtime configuration, private environment files,
logs, binaries and credentials are not included.

Preserve upstream copyright and license notices.

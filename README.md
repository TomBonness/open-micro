<!-- SPDX-FileCopyrightText: 2026 Open Micro Contributors -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Open Micro

Open Micro is an original, open-source 96 × 96 mm desktop programming controller. It combines twelve full-height Cherry MX-compatible hot-swap controls, thirteen reverse-mount RGB indicators, a five-way joystick, a push encoder, a capacitive touch action, USB-C, and Bluetooth Low Energy. The host bridge exposes status and input events to Oh My Pi (OMP) and to any process that can speak the documented local JSON protocol.

This repository targets a DIY/JLCPCB **revision 0.1 first article**. Design-rule, firmware, host, simulator, and generated-artifact checks are automated. No physical board or enclosure has been assembled or qualified yet; do not call this a production design. Complete every item in [`docs/qualification.md`](docs/qualification.md) before promoting the hardware revision.

## Features

- EBYTE E73-2G4M08S1C nRF52840 module; USB keyboard/vendor HID and bonded BLE keyboard/custom GATT.
- Twelve direct active-low MX inputs, five-way joystick, 24-detent push encoder, and AT42QT1010 touch input.
- Thirteen locally animated RGB indicators with host leases, current budgets, and USB/battery power policy.
- ZMK keymap and Studio support; five BLE profiles and USB/BLE endpoint selection.
- Rust daemon, strict CLI, and full packet/control simulator.
- OMP extension mapping lifecycle state to per-agent lights and hardware controls back to the active session.
- Parametric printed and CNC enclosure variants, plate, knob, joystick cap, touch puck, MX fit coupon, and 32 attributed Lucide keycap legends.
- Complete 138-part product assembly in STEP, named/color GLB, and multi-object 3MF, with validated fit metadata plus hero and transparent cutaway renders.
- Deterministic protocol, electronics, CAD, and release exporters with SHA-256 manifests.

## Start without hardware

Build the host tools, then run the simulator and daemon in separate terminals:

```sh
cd host
cargo build --locked --workspace
./target/debug/open-micro-sim
```

```sh
cd host
./target/debug/open-microd --transport sim
./target/debug/open-microctl doctor
./target/debug/open-microctl led set agent-1 --effect breathe --primary '#4D8DFF' --period 1400 --ttl 15
```

The simulator control endpoint is `127.0.0.1:47951`; the emulated device endpoint is `127.0.0.1:47950`. The daemon creates a private local socket at `$TMPDIR/open-micro-$UID.sock` on macOS, `$XDG_RUNTIME_DIR/open-micro.sock` on Linux when that directory exists, and `\\.\pipe\open-micro` on Windows.

## Repository map

| Path | Purpose |
| --- | --- |
| `protocol/` | Canonical 20-byte device protocol, local IPC schema, generators, and fixtures |
| `hardware/` | KiCad source, electrical manifest, deterministic Gerber/drill/BOM/CPL exporter |
| `firmware/` | Pinned ZMK board/shield, Open Micro module, tests, and UF2 bootloader configuration |
| `host/` | Rust protocol crate, daemon, CLI, and simulator |
| `integrations/omp/` | OMP lifecycle/control adapter |
| `integrations/generic/` | Standalone newline-delimited JSON producer |
| `mechanical/` | Shared layout, CadQuery source, keycaps/icons, fabrication exporters and checks |
| `docs/` | Assembly, flashing, setup, SDK, inspection, and first-article qualification |
| `releases/` | Deterministic versioned release builder |

## Documentation

1. [`docs/assembly.md`](docs/assembly.md) — ordering and physical assembly.
2. [`docs/flashing.md`](docs/flashing.md) — initial SWD recovery, UF2 updates, ZMK, pairing, and reset paths.
3. [`docs/setup.md`](docs/setup.md) — daemon, CLI, simulator, platform permissions, and OMP installation.
4. [`docs/sdk.md`](docs/sdk.md) — generic local IPC and raw 20-byte device protocol.
5. [`docs/inspection.md`](docs/inspection.md) — incoming, pre-power, electrical, mechanical, and RF inspection.
6. [`docs/qualification.md`](docs/qualification.md) — explicitly unperformed first-article tests and release gate.

## Canonical identity

Revision 0.1 uses provisional USB identity `0x1209:0x4D50`, device protocol `1.0`, vendor HID report ID `5`, and BLE name `Open Micro`. The VID/PID is not an assigned production identity. Obtain an appropriate assignment before distribution and change only `protocol/open-micro-protocol.json`, then regenerate all consumers.

## Licenses

Hardware and mechanical design sources: CERN-OHL-S-2.0. Software: Apache-2.0. Documentation: CC-BY-4.0. Pinned Lucide icon sources retain the ISC license recorded under `mechanical/keycaps/icons/`. Host release binaries carry generated locked-crate notices. See `LICENSE`, `LICENSES/`, `NOTICE`, and `REUSE.toml`.

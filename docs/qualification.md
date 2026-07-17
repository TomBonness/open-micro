<!-- SPDX-FileCopyrightText: 2026 Open Micro Contributors -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Revision 0.1 first-article qualification status

## Status: NOT PHYSICALLY QUALIFIED

This repository/release is a design package, not evidence that manufactured Open Micro hardware is safe, functional, compliant, or ready for sale. No PCB, PCBA, battery assembly, printed enclosure, CNC enclosure, assembled control, or radiated-RF sample was available in this implementation environment. Therefore every physical acceptance item below is **UNPERFORMED** as of 2026-07-15.

Do not convert a generated-artifact check, software test, DRC/ERC run, mesh collision check, render, supplier datasheet value, or simulation into a physical pass. The authoritative execution procedure is `inspection.md`; results must identify the actual serial-numbered samples and calibrated instruments.

| Qualification area | Status | Required first-article evidence |
| --- | --- | --- |
| Incoming PCB/PCBA dimensions, stackup, impedance, finish, and solder quality | UNPERFORMED | Measurements, supplier coupon/report, optical inspection photos, lot records |
| USB-C D+/D− signal integrity and enumeration | UNPERFORMED | USB 2.0 eye/signal checks as appropriate, cable matrix, host enumeration logs |
| VBUS protection, fuse, ESD, and no-backfeed behavior | UNPERFORMED | Instrumented fault/power-direction measurements |
| E73 VDDH startup and 3.3 V regulator stability | UNPERFORMED | Rail scope captures, current-limited startup data, load steps |
| BQ24074 100/500 mA input modes and 250 mA charge limit | UNPERFORMED | Inline current/voltage/temperature logs across battery states |
| Power-path switchover, slide-off charge, and true battery-off | UNPERFORMED | USB removal/insertion captures and leakage measurements |
| TPS61023 5 V rail stability and LED current budgets | UNPERFORMED | Rail ripple/load transients and 180/250/120 mA cap measurements |
| Battery polarity, protection, clearance, abrasion, and thermal behavior | UNPERFORMED | Pack records, dimensional inspection, charge/discharge thermal data |
| Twelve sockets, stabilizer, encoder, joystick, touch, and reset | UNPERFORMED | Per-control functional and cycle test results |
| Thirteen RGB channels/effects and lease/local priority | UNPERFORMED | Optical/current measurements and end-to-end event logs |
| BLE profiles, encrypted GATT, reconnect, and bond clear | UNPERFORMED | Multi-host pairing matrix and protocol traces |
| RF performance through printable and CNC variants | UNPERFORMED | At minimum RSSI ≥ −65 dBm at 1 m line of sight; range/orientation data |
| Deep sleep, wake sources, battery runtime, and quiescent current | UNPERFORMED | Current traces and timed sleep/wake measurements |
| Printed enclosure fit, inserts, plate, caps, and fasteners | UNPERFORMED | Dimensional report, photos, torque/engagement records |
| CNC enclosure fit, anodize/finish, isolation, and polymer windows | UNPERFORMED | Supplier inspection report and assembled measurements |
| SWD, UF2, double-tap, CLI bootloader, and hard recovery | UNPERFORMED | Blank-module flash and destructive recovery logs |
| Real USB/BLE OMP lifecycle and physical prompt controls | UNPERFORMED | Captured daemon/device/OMP traces and operator observations |
| EMC, radio, safety, battery transport, environmental, and commercial compliance | OUT OF SCOPE / UNPERFORMED | Applicable accredited-lab and regulatory evidence |

## Completed non-physical evidence

These checks reduce source-release risk only; they do not alter the status above:

- deterministic protocol constants and IPC validators generated from canonical JSON;
- host simulator/daemon/CLI/integration lifecycle exercised without hardware;
- firmware source and Twister policy tests built against pinned revisions;
- KiCad schematic/PCB generated with a zero-violation DRC and static fabrication constraints;
- deterministic Gerber/drill/BOM/CPL export and manifest comparison;
- deterministic CAD exports, mesh/watertight/collision checks, 3MF provenance checks, and renders;
- versioned package manifest with per-file SHA-256 hashes.

The exact commands and results for a packaged release belong in its `verification.json`; use that file rather than inferring completion from this document.

## Release gate

Revision 0.1 remains a **first-article fabrication candidate** until all applicable rows above have measured evidence and every mandatory check in `inspection.md` passes. Any PCB pinout, footprint, polarity, antenna, thermal, battery, USB, charger, or mechanical correction requires a new hardware revision, regenerated release, and repeated qualification. Production distribution additionally requires a non-provisional USB PID and a jurisdiction-specific compliance plan.

<!-- SPDX-FileCopyrightText: 2026 Open Micro Contributors -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# First-article assembly

This procedure is for revision 0.1 first articles. It is not a production work instruction. Keep the battery disconnected until the pre-power inspection in `inspection.md` passes.

## 1. Generate and review order files

Use KiCad 10.0.4 or the pinned compatible release:

```sh
python3 hardware/export.py --output hardware/generated/fabrication-release
```

The output contains:

- `open-micro-gerbers.zip`: four copper layers, paste, mask, silkscreen, outline, plated and non-plated drill files;
- `assembly/jlc_bom.csv` and `assembly/jlc_cpl.csv`: SMT order inputs;
- `assembly/fabrication.json`: stackup and controlled-geometry notes;
- zero-violation `reports/drc.rpt` and `reports/erc.rpt`;
- `manifest.json`: byte count and SHA-256 for every export.

Before each order, compare the generated manifest, review the Gerbers in an independent viewer, and recheck every LCSC stock code. Upload `assembly/jlc_bom.csv` and `assembly/jlc_cpl.csv` together; every SMT line has an exact MPN, footprint, and LCSC code. Source rows marked `JLC global source` before opening the PCBA order. The E73-2G4M08S1C is layout-locked as LCSC `C356849`; consignment is acceptable if JLC stock is unavailable, but substituting another radio module requires a PCB, pinout, and antenna review.

## 2. Place the supplier orders in this order

1. **JLCPCB PCBA:** upload `open-micro-gerbers.zip`, `assembly/jlc_bom.csv`, and `assembly/jlc_cpl.csv` from the same generated release. Order five assembled boards on JLC04161H-7628. Resolve every stock warning before payment; do not allow electrical or footprint substitutions.
2. **LCSC hand-parts cart:** use `fabrication/electronics/assembly/hand-assembly.csv` from the release, or `hardware/generated/hand-assembly.csv` in the source tree. Buy 20 hot-swap sockets, one encoder, one keyed JST board connector, and the listed spares. Buy the Tag-Connect cable from Tag-Connect or an authorized distributor; the DNP `J3` footprint is not a board-mounted connector.
3. **First keycap order:** submit exactly one `fabrication/mechanical/keycaps/fit-coupon.3mf` and one `fabrication/mechanical/keycaps/two-color/microphone-2u.3mf` from the release; the source-tree paths begin with `mechanical/generated/`. Preserve the latter's `microphone-2u-body` and `microphone-2u-legend` as two color/material objects. Do not order the remaining caps until the coupon selects a retaining stem size and the 2u trial passes stabilizer return and color-registration inspection. Record the approved cross and arm dimensions in `mechanical/keycaps/fit.json`, regenerate the mechanical release, and order the full set only from that regenerated output.
4. **Enclosure and plate:** after the PCBA outline and connector locations pass incoming inspection, order either `fabrication/mechanical/print/printed-bottom.3mf` or `fabrication/mechanical/cnc/cnc-bottom.step`, plus the plate DXF, RF window, touch puck, knob, and joystick cap from the same mechanical release. Never replace either polymer RF/touch window with metal.
5. **Commodity parts:** order the protected 503040 cell, twelve MX switches, plate-mount 2u stabilizer, M2 hardware, inserts for the printed enclosure, and feet from the exact dimensional requirements below.

Keep the five order confirmations with the generated manifests. A stock-driven substitution restarts the affected PCB, mechanical-fit, or keycap qualification; it is not an on-the-fly purchasing decision.

## 3. PCB/PCBA order notes

- Board: 91.5 × 91.5 mm, 1.6 mm, four layers, ENIG, JLC04161H-7628.
- Controlled USB geometry: 90 Ω differential target, 0.25 mm traces with a 0.15 mm edge gap on F.Cu over In1.Cu, and two 0.45/0.20 mm transition vias per net. Confirm the geometry in JLC's current impedance calculator before ordering; fabrication feedback overrides no source value without a reviewed regeneration.
- Keep the 13 × 3 mm on-board E73 antenna region free of copper on all four layers. It sits inside the 24 × 14 mm rear RF window; keep that full mechanical window free of tracks, parts, adhesive, labels, and metal hardware.
- Assembly is double-sided. The E73 module, reverse-mount RGB LEDs, USB connector, charger, boost converter, logic, protection, and passives are SMT.
- Do not place any BOM row marked `DNP` or `HAND` through JLC's automated placement step.
- The USB-C receptacle is at the rear opening. Confirm connector shell and board-edge orientation in the rendered Gerbers.
- Preserve test pads and the underside Tag-Connect/SWD and reset access.

## 4. Parts installed by hand

The SMT BOM includes the E73, Alps joystick (`C139794`), reset switch (`C79167`), thirteen reverse-mount RGB LEDs (`C5149201`), and all passives. They belong in the JLC assembly, not the hand-parts cart.

Order the remaining board parts directly from the generated BOM:

- 20 × Kailh `CPG151101S11-16` hot-swap sockets, LCSC `C5156480`; install 12 and retain spares;
- 1 × Bourns `PEC11R-4215F-S0024` push encoder, LCSC `C143790`;
- 1 × JST `S2B-PH-K-S(LF)(SN)` keyed battery connector, LCSC `C173752`;
- 1 × Tag-Connect `TC2030-IDC-NL` programming cable; `J3` is only its footprint and must remain DNP.

Required mechanical/commodity parts:

- Cherry-compatible plate-mount 2u stabilizer with 23.8 mm center-to-center auxiliary stems;
- twelve MX switches, including one switch below the 2u microphone key;
- protected 503040 single-cell LiPo, nominal 600 mAh, no larger than 42 × 32 × 5.5 mm, with verified JST polarity;
- four M2 screws, four printed heat-set inserts or CNC-tapped holes, and four 8 × 2 mm silicone feet;
- frosted polycarbonate plate, 24 × 14 mm RF window, touch puck, encoder knob, joystick cap, and keycaps.

Transparent or SMD-compatible MX housings give the strongest reverse-mount lighting. Opaque MX switches remain mechanically and electrically valid.

## 5. Enclosure fabrication

Generate and verify all models with the pinned Python environment:

```sh
python3.12 -m venv .venv-cad
.venv-cad/bin/pip install -r mechanical/requirements.txt
.venv-cad/bin/python mechanical/export.py --output mechanical/generated
```

### Printed bottom

- Use `print/printed-bottom.3mf` or `.stl`.
- Nominal walls are 1.8 mm; assembly clearance is 0.25 mm.
- Install M2 heat-set inserts square to the bosses. Stop before the insert reaches the battery cavity or board plane.
- Do not print over the RF or touch polymer windows with conductive or metal-filled filament.

### CNC bottom

- Machine `cnc/cnc-bottom.step` from 6061-T6.
- Minimum wall: 1.5 mm. General clearance: 0.10 mm.
- Break/deburr edges 0.2–0.4 mm. Internal faces are non-cosmetic as-machined; external faces receive 120-grit bead blast and clear or silver anodize.
- Tap M2 holes to at least 4.0 mm engagement. Mask threads during anodizing.
- The rear 24 × 14 mm RF opening and touch-floor opening must remain polymer. A closed aluminum wall over the E73 antenna is prohibited.

### Plate and controls

- Cut `plate/frosted-pc-plate.dxf` from 1.5 mm frosted polycarbonate. The four 4.2 mm holes are driver/head access for the PCB fasteners; they do not clamp the plate.
- Verify the Cherry plate cutouts and 2u stabilizer fit on scrap before the final plate.
- Print `keycaps/fit-coupon` first. Test the five encoded cross/arm pairs, enter the approved pair in `mechanical/keycaps/fit.json`, regenerate, and inspect the manifest dimensions before producing the full cap set.
- Press the knob onto the 6 mm D-shaft without loading the encoder bushing. Confirm at least 0.8 mm nominal keycap clearance.
- Confirm the joystick cap actuates all five positions and does not bottom on the plate; nominal down-travel clearance is 1.2 mm.

### Full product CAD and renders

Run `python3 mechanical/export.py --output mechanical/generated` with the pinned CAD environment. The complete source model is `mechanical/cad/full_assembly.py`; it reuses the same enclosure, plate, keycap, and layout parameters as the fabrication files.

- `assembly/full-assembly.step`: neutral multi-solid CAD for FreeCAD, Fusion, SolidWorks, Onshape, and supplier review.
- `assembly/full-assembly.glb`: named, colored product assembly for Blender, web viewers, and downstream rendering.
- `assembly/full-assembly.3mf`: multi-object mesh assembly preserving part names and colors.
- `assembly/full-assembly-spec.json`: part/material inventory, stack dimensions, measured clearances, and collision results.
- `renders/full-assembly-hero.png` and `renders/full-assembly-cutaway.png`: 2000 × 1500 reference renders generated from the same assembly geometry.

The exporter fails if controls, keycaps, or fasteners collide; the battery intersects the enclosure; the plate/PCB stack changes; screw engagement drops below 4.0 mm; or the exterior envelope departs from 96 × 96 mm. These checks are design verification, not a substitute for the unperformed physical first-article qualification.

## 6. Assembly order

1. ESD-safe inspect the bare PCBA under magnification. Do not fit the battery.
2. Flash the initial bootloader over SWD as described in `flashing.md`.
3. Perform continuity and current-limited USB checks from `inspection.md`.
4. Solder the keyed battery connector, encoder, and hot-swap sockets. The reset switch and joystick are SMT BOM parts and must already be present on the PCBA. Wash only with processes compatible with the encoder, sockets, and touch controller.
5. Fit the stabilizer into the plate, then install switches through the plate into the sockets. Support every socket from below during first insertion.
6. Fit the RF window and touch-floor polymer parts without conductive adhesive in either keepout.
7. Seat the PCB/plate/switch assembly in the bottom. Verify USB, slide-switch, reset-pinhole, battery, encoder, and joystick alignment.
8. Route the battery lead away from sharp edges, the encoder, switches, and screw bosses. Verify connector polarity at both ends before insertion.
9. Tighten four M2 × 6 mm socket-head screws through the plate access holes into the PCB bosses. The heads clamp the PCB below the plate; MX switch clips retain the plate. Fit feet and perform the mechanical checklist.
10. Only after the enclosure passes inspection, connect the protected battery and run the full qualification sequence.

## 7. Source links and substitutions

The complete editable sources are in `hardware/`, `mechanical/`, and `protocol/`. The E73 datasheet URL is recorded in `hardware/electronics.json`. Supplier inventory and package revisions are volatile: a value-compatible but footprint-incompatible substitution is not permitted. A pre-certified radio module does not certify the assembled DIY controller; regulatory, EMC, battery transport, and commercial product approvals are outside this first-article release.

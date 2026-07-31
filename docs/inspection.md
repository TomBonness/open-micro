# Open Micro first-article inspection checklist

Record board revision, serial numbers, instrument IDs, firmware hash, ambient conditions, measured values, and attached evidence for every checkbox. A checkmark without a trace, photograph, dimension, or measurement is not qualification evidence.

## A. Fabrication release

- [ ] `protocol/generate.py --check`, `hardware/generate.py --check`, `hardware/check.py`, and `firmware/check.py` pass from canonical sources.
- [ ] Top and sister jobs each have a complete Gerber/drill set, IPC-356 netlist, BOM, CPL, DRC report, source snapshot, and SHA-256 manifest.
- [ ] KiCad ERC and DRC report zero errors, zero warnings, and zero unconnected items for each board.
- [ ] Top and sister BOM/CPL reference sets are disjoint except for the intentional connector relationship; no reference is assigned to both boards.
- [ ] Top board is 96 × 96 × 1.6 mm, R11, matte black both sides, ENIG, and the exposed cosmetic surface has no rework damage.
- [ ] Sister board is 91 × 91 × 1.6 mm with its courtyard-derived rounded outline and four 5.0 mm fastener-axis clearances.
- [ ] `JTOP` and `JBOT` exact MPNs, side, rotation, pin numbering, and 4.0 mm mated height match the interconnect manifest.
- [ ] Sister fabrication metadata and `open-micro-sister-front-in1.drl` call out the `JBOT` pin 16 GND via as a 0.25/0.10 mm F.Cu-to-In1.Cu laser microvia, resin-filled and copper-capped before ENIG.

## B. Unpowered electrical inspection

- [ ] No short exists from VBUS, CHG_SYS, SYS_SW, VDD, 5V_LED, BAT, or any signal to GND.
- [ ] USB D+/D− continuity, pair polarity, ESD path, shield connection, and reference plane match the routed source.
- [ ] Every interconnect pin is continuous to its same-number mate; pin 5 is intentionally unconnected on both boards and every other pin, including pin 24 `VDD`, carries the declared net.
- [ ] Duplicated 5V_LED contacts provide at least 600 mA aggregate contact rating and neither board can backfeed an unpowered rail.
- [ ] Twelve MX inputs, encoder A/B/press, touch output, RGB data/return, charger mode/status, reset, SWDIO, and SWCLK reach their named endpoints.
- [ ] The eight perimeter emitters are chained after the thirteen logical emitters and retain the declared mirrored logical-source map.
- [ ] Battery connector polarity matches the protected 503040 pack at both ends.
- [ ] No fastener, copper, shield, battery foil, or aluminum feature enters the antenna keepout or Ø24 mm touch metal exclusion.

## C. Current-limited bring-up

- [ ] Power from a current-limited USB source with the battery disconnected. Record inrush, idle current, VBUS, CHG_SYS, SYS_SW, VDD, and 5V_LED.
- [ ] Confirm 3.3 V REGOUT0 configuration before allowing the E73 module to execute firmware.
- [ ] Confirm Q1/Q2 automatic USB power behavior and absence of VBUS backfeed at the receptacle.
- [ ] Exercise charger mode pins and record charge-current behavior with a protected instrumented cell.
- [ ] Verify LED rail disabled, enabled, and fault states before commanding white output.
- [ ] Connect the battery only after polarity and charger behavior pass. Record battery-only rail voltages and sleep current.

## D. Firmware, protocol, and controls

- [ ] Device and host report protocol 1.1; a packet or BLE identity with any major other than 1 is rejected as incompatible.
- [ ] INFO reports `control_count = 16`, `led_count = 13`, correct firmware version, capabilities, and current budgets.
- [ ] Control IDs are exactly 0–15: twelve MX/touch IDs 0–12 plus encoder CCW/CW/press IDs 13–15.
- [ ] Each MX/touch control reports bounded press/release events once per debounced transition.
- [ ] Encoder reports one signed rotate event per detent: CCW control 13/value −1 and CW control 14/value +1.
- [ ] With no subscribed host, encoder CCW/CW emits consumer volume down/up and encoder press emits consumer mute.
- [ ] With OMP subscribed, encoder rotation changes only the selected session's thinking level and clamps at `off`/`max`.
- [ ] Holding encoder press for five seconds during power-up clears all BLE bonds; a short normal press does not clear bonds.
- [ ] No control event above ID 15 passes packet, IPC, simulator, daemon, CLI, or OMP validation.
- [ ] Double-tap reset mounts `OPENMICRO`; CLI bootloader entry succeeds only over USB and is rejected over BLE.

## E. LEDs, power, BLE, and touch

- [ ] All thirteen logical channels display red, green, blue, white, off, solid, breathe, blink, pulse, and rainbow in correct order.
- [ ] All eight side emitters illuminate and mirror their declared logical sources; the host still reports only thirteen LED channels.
- [ ] Measured LED-rail current stays at or below 180 mA while USB charging, 250 mA on charged USB, and 120 mA on battery.
- [ ] Battery decorative lighting extinguishes after 30 seconds while active host leases remain visible.
- [ ] Disconnect clears volatile leases; no lease or host RGB state persists across reboot.
- [ ] Five BLE profiles pair, encrypt, bond, reconnect, and maintain GATT permissions; record the full host matrix.
- [ ] Touch activates reliably through the exposed PCB electrode without false triggers from the aluminum bottom, USB cable, or battery.

## F. Mechanical stack

- [ ] Aluminum bottom measures 96 × 96 × 3 mm with R11 corners, 0.6 mm registration pocket, dark-clear anodize, and a legible 0.45 mm-deep underside logo.
- [ ] Continuous side wall measures 95.6 × 95.6 mm outside and 12.4 mm nominal body height; lower and upper lips seat without interference.
- [ ] Sister PCB occupies z = 9.8–11.4 mm; top PCB occupies z = 15.4–17.0 mm; overall pre-keycap height is 17.0 mm and never exceeds 20.0 mm.
- [ ] Battery has 0.5 mm bottom clearance and 0.8 mm sister-board clearance; no rail or fastener abrades the pouch.
- [ ] Sister components have at least 1.0 mm clearance to the top PCB except the mated DF40 pair.
- [ ] Each side emitter has at least 0.85 mm wall clearance; no lens touches or locally melts the polycarbonate.
- [ ] Top PCB and sister PCB do not intersect the wall; registration overlap is zero.
- [ ] Four M2 × 6 mm screws provide at least 4.0 mm thread engagement without bottoming, bowing FR-4, touching the battery, or entering an RF/touch keepout.
- [ ] Screw heads sit above the PCB surface and do not occupy coincident PCB volume.
- [ ] Twelve five-pin PCB-mount switches insert and withdraw without unacceptable top-PCB deflection. Record peak force and deflection.
- [ ] PCB-mount 2U stabilizer returns freely. Eleven 1U and one 2U vendor caps have a uniform XDA/DSA profile.
- [ ] Encoder knob clears every adjacent keycap by at least 0.8 mm throughout rotation.
- [ ] USB-C, power switch, reset pinhole, encoder, touch electrode, SWD access, and battery connector remain usable after closure.
- [ ] Feet sit flat and the product does not rock or slide under normal switch force.

## G. Optical, RF, thermal, and endurance

- [ ] Hero and cutaway renders visibly show the dark anodized bottom, neutral-frosted illuminated wall, exposed matte-black top PCB, dark vendor caps, and no separate plate.
- [ ] In a dark room, wall-carried RGB is continuous and neutral with no opaque seam or unintended hot spot. Attach long-exposure and normal-exposure photographs.
- [ ] Rear-wall RF performance meets RSSI ≥ −65 dBm at 1 m line of sight in required orientations; attach scan data.
- [ ] Sustained worst-case LED plus charging remains within component, battery, PCB, and polycarbonate temperature limits.
- [ ] Switch insertion/withdrawal, encoder, stabilizer, connector mating, wall removal, screw torque, and transport drop/cycle tests meet the lot's declared acceptance criteria.

Transfer every result to `qualification.md` or a versioned evidence report. A failed electrical, RF, touch, thermal, optical, connector, or structural result requires source correction and a new first article; documentation cannot waive it.

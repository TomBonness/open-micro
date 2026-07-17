<!-- SPDX-FileCopyrightText: 2026 Open Micro Contributors -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# First-article inspection checklist

Record board serial number, PCB lot, PCBA lot, enclosure process, firmware hashes, instruments, ambient temperature, operator, date, measurements, and photos. Stop at the first failure. Correct the design/source and regenerate the full release rather than waiving a physical defect informally.

## A. Incoming fabrication

- [ ] Release archive and every extracted file match `release-manifest.json` and the internal manifest.
- [ ] Supplier stackup, thickness, finish, copper count, and controlled-impedance coupon/report match JLC04161H-7628 order notes.
- [ ] Board outline measures 91.5 × 91.5 mm; all four holes, USB edge, RF keepout, and plate registration match the fabrication drawing.
- [ ] Independent Gerber-to-board comparison shows no shifted/mirrored layer or missing mask/paste/drill file.
- [ ] E73 marking and orientation match `C356849`; its ceramic antenna faces the polymer RF opening.
- [ ] USB-C, charger, ESD array, boost converter, load switch, buffer, touch IC, LED, diode, polarized-capacitor, and crystal orientation match the assembly source.
- [ ] No copper, part, label, fastener, adhesive, coating, or conductive residue enters the 24 × 7 mm antenna keepout on either side.
- [ ] Reverse-mount LED windows and touch electrode/aperture are clean and undamaged.
- [ ] Solder joints pass magnified inspection; no tombstone, bridge, voided exposed pad, unsoldered castellated pad, lifted socket pad, or connector-shell defect is visible.

## B. Unpowered continuity and polarity

Battery disconnected; USB disconnected.

- [ ] VBUS-to-GND, BAT-to-GND, SYS-to-GND, VDD-to-GND, and 5V_LED-to-GND do not show a hard short. Record resistance and stabilization behavior in both slide positions.
- [ ] USB D+ and D− are not shorted to each other, VBUS, ground, connector shell, or adjacent module pads.
- [ ] JST pin 1 follows the PCB `BAT` marking and the selected protected 503040 pack's positive lead. Never infer polarity from wire color alone.
- [ ] SWD reference, ground, SWDIO, SWCLK, and reset continuity reaches the E73 pads without cross-short.
- [ ] All twelve sockets connect one terminal to the assigned GPIO and the other to ground only when a switch closes.
- [ ] Encoder, joystick, touch, RGB first/last-data, charger status/mode, and named test pads have continuity to their intended nets.
- [ ] Enclosure screws cannot contact a signal pad, battery pouch, USB pins, or the antenna/touch keepout.

## C. Initial current-limited power

Battery remains disconnected. Begin with slide off and a current-limited USB source. Use test pads; do not probe fine-pitch IC leads on the assembled unit.

- [ ] No abnormal inrush, oscillating current limit, odor, smoke, audible converter noise, or rapid local heating.
- [ ] `VBUS` is the applied USB voltage and has no reverse voltage when USB is removed.
- [ ] `VDD` measures 3.3 V ±3% after the E73 high-voltage regulator initializes.
- [ ] `5V_LED` remains disabled before firmware enables it; when enabled it measures 5.0 V ±5% under representative load.
- [ ] Charger starts in USB 100 mA mode before configuration and changes to USB 500 mA mode only after firmware/USB configuration.
- [ ] Initial SWD flash, UF2 enumeration, application copy, reset, keyboard HID, and vendor HID succeed.
- [ ] Slide off with USB attached still powers the USB operating path and permits charging; battery-only slide off produces true system-off behavior.

## D. Battery and charge path

Use a protected, polarity-verified 503040 cell with an inline current measurement method. Observe the cell manufacturer's limits.

- [ ] Open-circuit cell voltage is within its safe specified range before connection.
- [ ] Charge current is 250 mA ±10% maximum when input/system headroom allows.
- [ ] Dynamic power-path management reduces charge current before SYS droops under increasing system load.
- [ ] Charger status transitions, battery voltage, percentage, charging, USB-power, and charge-complete telemetry agree with instruments.
- [ ] Removing USB transfers to battery without reset when slide is on; reconnecting USB has no disconnect loop or VBUS backfeed.
- [ ] Slide-off charging works. Disconnecting USB while slide is off leaves the system off.
- [ ] No component or battery surface exceeds 55 °C at 25 °C ambient during the worst qualified charge/LED/host load.

## E. Inputs, lights, and firmware policy

- [ ] All twelve MX positions produce correct press and release events without ghosting or stuck state.
- [ ] Touch toggles the local profile and works through the installed 2 mm polymer puck without false proximity triggers.
- [ ] Encoder produces one bounded direction event per detent and its press works; fallback volume behavior works with no subscribed host.
- [ ] Joystick produces up/right/down/left/center without diagonal sticking; fallback arrows/Enter work with no subscribed host.
- [ ] All thirteen RGB channels display red, green, blue, white, off, solid, breathe, blink, pulse, and rainbow without wrong data order.
- [ ] Measured LED-rail current stays within 180 mA while USB charging, 250 mA on USB after charge complete, and 120 mA on battery.
- [ ] Battery decorative lights extinguish after 30 seconds while leased indicators remain visible.
- [ ] Host lease overrides local profile; 150 ms local key flash overrides only when no host lease; expiry/disconnect/reset/transport switch restores local state.
- [ ] Deep sleep occurs after 30 minutes only with no key down and no host lease; every intended control wakes reliably.
- [ ] Double-tap reset mounts `OPENMICRO`; CLI bootloader works over USB and is rejected over BLE/battery-only.
- [ ] Five BLE profiles pair and reconnect. Five-second joystick-center hold during power-up clears bonds.

## F. Mechanical and enclosure

Perform for both printed and CNC/polycarbonate first articles.

- [ ] Stem-fit coupon selected before the full keycap set; 1u and 2u caps retain without cracking or excessive force.
- [ ] Plate has no rattle or bow; switches latch; sockets do not flex or peel during insertion/removal.
- [ ] Stabilizer travels freely and the 2u microphone key returns consistently.
- [ ] Encoder knob clears adjacent keycap by nominal 0.8 mm throughout rotation; joystick cap retains 1.2 mm down-travel clearance.
- [ ] USB plug, slide switch, reset pinhole, touch puck, battery connector, and SWD access remain usable after closure.
- [ ] Four M2 × 6 mm PCB fasteners reach at least 4.0 mm engagement without bottoming, deforming bosses, or touching the battery; all heads remain below the plate.
- [ ] Feet sit flat; the unit does not rock or slide under normal key force.
- [ ] Battery can be replaced without desoldering and cannot be pinched, punctured, or abraded.
- [ ] CNC external finish, 0.2–0.4 mm edge breaks, anodize masking, threads, and polymer inserts meet drawing notes.

## G. RF and end-to-end behavior

- [ ] Closed CNC assembly achieves BLE RSSI at least −65 dBm at 1 m line of sight.
- [ ] Keyboard traffic and custom GATT remain reliable together over BLE; USB remains preferred when both transports are present.
- [ ] USB then BLE smoke: `open-microctl led set agent-1 --effect breathe --primary '#4D8DFF' --period 1400 --ttl 15` displays blue and returns to local state after expiry.
- [ ] Real OMP lifecycle shows blue → cyan → amber → cyan → green for thinking/tool/approval/tool/done.
- [ ] Agent selection, two encoder thinking-level changes, and one joystick prompt reach the selected OMP session.

Transfer every result to `qualification.md` or a versioned test report. A failing RF window, thermal result, polarity check, or power-path check requires a design correction and new revision; it is not a documentation-only exception.

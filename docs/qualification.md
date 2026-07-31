# Open Micro qualification gate

**Current status: UNQUALIFIED FIRST ARTICLE.** Repository checks and generated CAD are design evidence, not evidence that fabricated hardware works. Do not mark a row PASS without dated measurements, photographs or traces, instrument identity, tested revision/serial number, operator, and acceptance criteria.

## Evidence matrix

| Requirement | Status | Required evidence |
|---|---|---|
| Top PCB fabrication: 96 × 96 × 1.6 mm, R11, matte-black cosmetic surface, ENIG | UNPERFORMED | Incoming dimensions, finish photographs, coupon/stackup records, top DRC/ERC/netlist reports |
| Sister PCB fabrication: 91 × 91 × 1.6 mm courtyard-derived outline; one-step HDI with filled/capped 0.25/0.10 mm F.Cu–In1.Cu microvia at `JBOT` pin 16 | UNPERFORMED | Incoming dimensions, wall/fastener clearances, stackup and microsection/coupon records, laser drill file, via-fill/cap evidence, sister DRC/ERC/netlist reports |
| DF40 24-position interconnect polarity, retention, continuity, current, and 4.0 mm mated height | UNPERFORMED | Exact MPN records, placement photographs, pin-by-pin continuity, insertion/retention measurements |
| USB-C signal integrity, ESD, shield, and no-backfeed power path | UNPERFORMED | Oscilloscope/eye or equivalent evidence, continuity, fault tests, reverse-current measurements |
| Charger, protected 503040 battery, rail sequencing, limits, and thermal behavior | UNPERFORMED | Charge/discharge traces, polarity record, current limits, temperature data |
| Twelve five-pin PCB-mount switches and PCB-mount 2U stabilizer | UNPERFORMED | Functional matrix, insertion/withdrawal force, FR-4 deflection, cycle and return data |
| Encoder detents/press, consumer volume/mute fallback, and power-up bond clear | UNPERFORMED | Event traces, HID consumer reports, five-second boot-hold recovery evidence |
| Capacitive touch with 5.0 mm radial metal clearance | UNPERFORMED | Trigger margin, false-trigger tests, metal/battery/USB perturbation data |
| Protocol 1.1 and exact control IDs 0–15 | UNPERFORMED | USB/BLE captures, INFO version/count 16, incompatible-major rejection, IPC/simulator/OMP boundary logs |
| Thirteen logical RGB channels and all effects | UNPERFORMED | Per-channel color/effect video, chain-order record, host lease/local priority traces |
| Eight hidden wall emitters and thirteen-to-twenty-one physical mapping | UNPERFORMED | Per-emitter inspection, logical-source map verification, current measurements |
| Neutral-frosted continuous wall and light-carrying appearance | UNPERFORMED | Controlled-exposure photographs, color/hot-spot assessment, lens clearance measurements |
| 6061-T6 bottom, registration, battery rails, touch exclusion, and dark-clear anodize | UNPERFORMED | Dimensional report, finish cert/photos, logo depth, pocket/lip fit, abrasion inspection |
| Two-board z-stack and all mechanical clearances | UNPERFORMED | CMM or gauge report, collision report, battery 0.8 mm, component 1.0 mm, emitter 0.85 mm, knob 0.8 mm |
| Four M2 load paths with ≥4.0 mm engagement and noncoincident heads | UNPERFORMED | Thread depth/engagement measurements, torque test, FR-4 flatness, keepout inspection |
| Vendor uniform-profile 11 × 1U plus 1 × 2U dark PBT keycaps | UNPERFORMED | Supplier/MPN, profile and envelope measurements, stem/stabilizer fit, return test |
| BLE encryption, five profiles, reconnect, and RF through frosted rear wall | UNPERFORMED | Pair/reconnect matrix, security trace, RSSI ≥ −65 dBm at 1 m, orientation/range data |
| Firmware sleep, telemetry, bootloader, and volatile lease behavior | UNPERFORMED | Power trace, telemetry comparison, USB-only boot test, reboot/disconnect lease logs |
| Host daemon, CLI, simulator, and OMP lifecycle/encoder integration | UNPERFORMED | End-to-end logs for selection, thinking-level clamp, state colors, malformed-input rejection |
| Thermal, endurance, transport, and ESD robustness | UNPERFORMED | Worst-case temperature, switch/encoder/wall/connector cycles, drop/transport, ESD results |

## Mandatory numerical acceptance criteria

- Pre-keycap enclosure stack: nominal 17.0 mm, absolute maximum 20.0 mm.
- Battery to sister PCB: at least 0.8 mm; battery to aluminum bottom: at least 0.5 mm with nonconductive pad.
- Highest sister component to top PCB: at least 1.0 mm except the intentionally mated DF40 pair.
- Side-emitter lens to frosted wall: at least 0.85 mm.
- Encoder knob to any keycap: at least 0.8 mm.
- Touch electrode to aluminum, fastener, foil, or other metal in plan view: at least 5.0 mm radial clearance.
- M2 thread engagement: at least 4.0 mm without bottoming; nominal model is 4.4 mm.
- RF: RSSI at least −65 dBm at 1 m line of sight in the required orientations.
- RGB rail: at most 180 mA while USB charging, 250 mA on charged USB, and 120 mA on battery.
- Protocol: version 1.1, INFO control count 16, logical LED count 13, no accepted control above 15.
- Physical controls/caps: twelve MX switches, eleven 1U caps, one 2U cap, one push encoder, one touch electrode.
- Physical emitters: twenty-one total; only thirteen logical channels are host-addressable.

## Promotion rule

Promotion requires every applicable matrix row to be PASS and linked to immutable evidence for the exact electrical and mechanical revision. `python` checks, Rust/TypeScript tests, STEP collision checks, renders, and zero-error KiCad reports are necessary but not sufficient. Any source, component, supplier, process, stack, firmware, or connector change after testing invalidates the affected evidence and requires a new qualification run.

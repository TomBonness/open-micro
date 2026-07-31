# Open Micro two-board first-article assembly

Open Micro revision `1.0-two-board-exposed-pcb` is an unqualified first article. The exposed matte-black top control PCB is both the switch support and the finished top surface. There is no separate switch plate. Do not order volume hardware or represent the design as production-qualified until every item in `qualification.md` has measured evidence.

## Release artifacts

Generate the release from canonical sources before ordering:

```sh
python3 protocol/generate.py --check
python3 hardware/generate.py --check
python3 hardware/check.py
python3 hardware/export.py --output hardware/generated/fabrication-release
.venv-cad/bin/python mechanical/export.py --output mechanical/generated
```

The hardware release contains independent `top/` and `sister/` fabrication jobs. Keep each job's Gerbers, drill files, IPC-356 netlist, BOM, CPL, DRC report, and manifest together. Never merge the two BOM/CPL pairs.

The mechanical release contains:

- `enclosure/aluminum-bottom.step`: 96 × 96 × 3 mm CNC 6061-T6 bottom with registration pocket, battery rails, touch exclusion, and threaded load-path bosses;
- `enclosure/frosted-side-wall.step`: continuous removable neutral-frosted polycarbonate optical wall;
- `controls/encoder-knob.step`: sole volume-control knob;
- `reference/top-control-pcb-envelope.step` and `reference/sister-pcb-envelope.step`;
- `reference/vendor-keycap-fit-envelopes.step` and `vendor-keycap-procurement.json`; these are fit references, not printable keycaps;
- `assembly/full-assembly.step`, named/material GLB, multi-object 3MF, validation JSON, hero render, and cutaway render.

## Procurement split

### SMT job: top control PCB

Order the 96 × 96 mm, 1.6 mm, four-layer top board with matte-black solder mask on both sides, minimal white top silkscreen, and ENIG. Its PCBA owns:

- twelve Kailh hot-swap sockets for five-pin PCB-mount MX switches;
- thirteen reverse-mount SK6812MINI-E logical emitters;
- the exposed capacitive touch electrode;
- PEC11R push encoder through-hole pads;
- the `JTOP` Hirose DF40 24-position receptacle.

The encoder is hand-installed after SMT. The top PCB is not a plate substitute to be covered; its visible mask and silkscreen are cosmetic surfaces.

### SMT job: sister PCB

Order the 91 × 91 mm, 1.6 mm, four-layer sister board separately. Its PCBA owns the E73 nRF52840 module, USB-C and ESD protection, charger and power path, 5 V LED rail, touch controller, SWD/reset/power controls, `JBOT` DF40 header, and eight inward-facing side emitters `D14`–`D21`.

The sister fabrication is a one-step HDI job: `JBOT` pin 16 uses one 0.25 mm diameter, 0.10 mm laser-drilled F.Cu-to-In1.Cu GND microvia in the connector land. Require resin fill and copper cap before ENIG so the 0.4 mm-pitch connector sits on a flat, solderable pad. The sister drill package includes `open-micro-sister-front-in1.drl`; reject any quote that substitutes an open or mechanically drilled via.

The two Hirose parts are global-source items. Confirm exact MPN, 0.4 mm pitch, 24 positions, polarity, retention features, placement side, and 4.0 mm mated height before accepting either SMT quote.

### Mechanical and commodity parts

Procure:

- one CNC 6061-T6 bottom, 120-grit bead blasted and dark-clear anodized;
- one continuous neutral-frosted polycarbonate wall with uniform frost, no tint, and no metallic coating;
- twelve five-pin PCB-mount MX switches; three-pin plate-mount switches do not provide the required structural locating pins;
- one vendor-made uniform-profile XDA/DSA-compatible set: eleven 1U caps and one 2U cap, matte dark PBT, MX stems, 23.8 mm 2U stabilizer spacing;
- one PCB-mount 2U stabilizer, one protected 503040 600 mAh LiPo, four M2 × 6 mm screws, and four 8 × 2 mm silicone feet.

Repository CAD must not be used to print production keycaps. The historical `mechanical/keycaps/fit.json` data is non-production coupon evidence only.

## Incoming inspection

### Top board

1. Measure 96.00 × 96.00 × 1.60 mm and R11 corners.
2. Confirm matte-black mask on both faces, ENIG, minimal white top markings, and no scratches or exposed fiberglass on the visible surface.
3. Confirm twelve hot-swap sockets, thirteen reverse-emitter apertures, the touch electrode, encoder footprint, four M2 paths, and `JTOP` orientation.
4. Reject any board with an added plate outline, large switch plate cutouts, or copper inside the all-layer antenna keepout.

### Sister board

1. Measure 91.00 × 91.00 × 1.60 mm and the courtyard-derived rounded outline.
2. Confirm the four 5.0 mm fastener-axis clearances, at least 0.3 mm wall clearance, and no copper in the shared antenna keepout.
3. Inspect the E73 antenna end, USB-C shell, battery connector polarity, side-emitter aim, and `JBOT` orientation under magnification.
4. Mate only a sacrificial connector gauge until both connector heights and polarity pass inspection.

## Assembly sequence

1. Deburr and clean the aluminum bottom. Verify the 0.6 mm registration pocket, Ø24 mm touch metal exclusion, reset pinhole, logo depth, and at least 5.0 mm tap depth.
2. Fit a nonconductive battery pad between the aluminum and the protected pack. Seat the pack in the integral rails with 0.5 mm bottom clearance; do not connect it yet.
3. Place the sister board at z = 9.8–11.4 mm. The board clears every aluminum load-path boss; the pack-to-board gap is 0.8 mm.
4. Inspect the eight side emitters. Each lens faces its named wall and retains at least 0.85 mm optical clearance to the frosted wall.
5. Seat the wall's lower lip in the aluminum pocket. Confirm continuous contact without rocking, pinching, or interference at USB-C, power, E73 inner relief, or M2 boss reliefs.
6. Align `JTOP` and `JBOT` visually. Press the boards together normal to the connector until fully mated; do not use screws to draw misaligned connectors together.
7. Seat the top PCB at z = 15.4–17.0 mm on the wall's upper lip and aluminum bosses. Confirm at least 1.0 mm clearance to all sister-board components other than the intentionally mated DF40 connector.
8. Install the four M2 × 6 mm screws from the exposed top. Heads begin above the PCB rather than occupying coincident PCB volume; thread engagement is nominally 4.4 mm. Tighten in a cross pattern without bowing the FR-4.
9. Support the top PCB directly below each switch location during first insertion. Install all twelve five-pin switches into the PCB-mount holes and hot-swap sockets. If measured insertion or withdrawal deflection is unacceptable, stop and add hidden nonconductive supports tied to the aluminum bottom; never add a visible plate.
10. Install the PCB-mount 2U stabilizer and verify free return. Press the encoder knob onto the 6 mm D-shaft without loading the bushing.
11. Fit the eleven 1U and one 2U vendor caps. Confirm uniform profile and at least 0.8 mm encoder-knob clearance through a full revolution.
12. Route the battery lead away from sharp edges, switch pins, the encoder, DF40 connector, side emitters, and screw bosses. Verify polarity at both ends before connection.
13. Fit the four feet, connect the battery, and proceed directly to the current-limited checks in `inspection.md`.

## Optical and RF inspection

- The host sees thirteen logical LED channels. The assembled product contains twenty-one physical emitters: thirteen reverse-mount logical emitters plus eight hidden wall emitters.
- Confirm red, green, blue, and white from every physical lens. Side emitters mirror their mapped logical sources and must not appear as independent host controls.
- Inspect the wall in a dark room for continuous edge-carried light, neutral color, no opaque seams, and no bright lens contact marks.
- The frosted rear wall is the RF window. No metal insert, coating, fastener, copper pour, battery foil, or conductive adhesive may enter the shared antenna keepout.
- The exposed touch electrode requires 5.0 mm radial clearance to aluminum. Do not bridge the Ø24 mm bottom exclusion with foil, conductive tape, or a metal badge.

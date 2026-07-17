#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cadquery as cq

from common import LAYOUT, ROOT, export_3mf, export_dxf, export_pdf, export_projection, export_step, export_stl, rounded_box
from logo import engraving_tool

ENCLOSURE = LAYOUT["enclosure"]
FASTENERS = LAYOUT["fasteners"]
OPENINGS = LAYOUT["openings"]


def at(shape: cq.Workplane, x: float, y: float, z: float = 0.0) -> cq.Workplane:
    return shape.translate((x, y, z))


def shell(wall: float, clearance: float, cnc: bool) -> cq.Workplane:
    width = ENCLOSURE["width"]
    depth = ENCLOSURE["depth"]
    height = ENCLOSURE["base_height"]
    radius = ENCLOSURE["corner_radius"]
    floor = 2.0
    body = at(rounded_box(width, depth, height, radius), width / 2, depth / 2)
    cavity = at(
        rounded_box(width - 2 * wall, depth - 2 * wall, height - floor + 1.0, radius - wall),
        width / 2,
        depth / 2,
        floor,
    )
    body = body.cut(cavity)

    for name in ("usb_c", "power_switch", "rf_window"):
        opening = OPENINGS[name]
        if opening["wall"] in ("left", "right"):
            cut = cq.Workplane("XY").box(wall + 3.0, opening["size"][0] + 2 * clearance, opening["size"][1] + 2 * clearance)
        elif opening["wall"] in ("front", "rear"):
            cut = cq.Workplane("XY").box(opening["size"][0] + 2 * clearance, wall + 3.0, opening["size"][1] + 2 * clearance)
        else:
            raise ValueError(f"unsupported enclosure wall: {opening['wall']}")
        body = body.cut(at(cut, opening["center"][0], opening["center"][1], opening["center"][2]))

    reset = OPENINGS["reset_pinhole"]
    reset_cut = cq.Workplane("XY").circle(reset["diameter"] / 2 + clearance).extrude(floor + 2.0)
    body = body.cut(at(reset_cut, reset["center"][0], reset["center"][1], -1.0))

    touch = OPENINGS["touch_floor_window"]
    touch_cut = cq.Workplane("XY").circle(touch["diameter"] / 2 + clearance).extrude(floor + 2.0)
    body = body.cut(at(touch_cut, touch["center"][0], touch["center"][1], -1.0))

    boss_top = LAYOUT["pcb"]["origin"][2]
    boss_h = boss_top - floor
    boss_outer = 3.2 if cnc else 3.5
    bore = FASTENERS["cnc_tap_drill"] if cnc else FASTENERS["printed_insert_hole"]
    bore_depth = FASTENERS["cnc_tap_depth"] if cnc else FASTENERS["printed_insert_depth"]
    for x, y in FASTENERS["centers"]:
        boss = cq.Workplane("XY").circle(boss_outer).extrude(boss_h)
        body = body.union(at(boss, x, y, floor))
        hole = cq.Workplane("XY").circle(bore / 2).extrude(bore_depth + 0.1)
        body = body.cut(at(hole, x, y, boss_top - bore_depth))

    battery = LAYOUT["battery"]
    bx, by, _ = battery["cavity_center"]
    bw, bd, _ = battery["part_size"]
    rail = 1.2
    rail_h = 1.2
    # The rail inner faces sit one process allowance outside the maximum
    # protected-pack envelope; nominal-size cells are never a press fit.
    cavity_width = bw + 2 * clearance
    cavity_depth = bd + 2 * clearance
    for x, y, sx, sy in (
        (bx - cavity_width / 2 - rail / 2, by, rail, cavity_depth + 2 * rail),
        (bx + cavity_width / 2 + rail / 2, by, rail, cavity_depth + 2 * rail),
        (bx, by - cavity_depth / 2 - rail / 2, cavity_width, rail),
        (bx, by + cavity_depth / 2 + rail / 2, cavity_width, rail),
    ):
        body = body.union(at(cq.Workplane("XY").box(sx, sy, rail_h, centered=(True, True, False)), x, y, floor))

    logo = ENCLOSURE["underside_logo"]
    logo_tool = engraving_tool(
        ROOT / logo["source"],
        logo["width"],
        logo["depth"],
        tuple(logo["center"]),
    )
    body = body.cut(cq.Workplane(obj=logo_tool))

    return body


def plate() -> cq.Workplane:
    width = ENCLOSURE["width"]
    depth = ENCLOSURE["depth"]
    thickness = ENCLOSURE["plate_thickness"]
    result = at(rounded_box(width, depth, thickness, ENCLOSURE["corner_radius"]), width / 2, depth / 2)
    for control in LAYOUT["controls"]:
        x, y = control["center"]
        if control["kind"] in ("mx", "mx-2u"):
            result = result.cut(at(cq.Workplane("XY").box(14.0, 14.0, thickness + 2.0), x, y, thickness / 2))
            if control["kind"] == "mx-2u":
                spacing = control["stabilizer_spacing"] / 2
                for stabilizer_x in (x - spacing, x + spacing):
                    cut = cq.Workplane("XY").box(7.0, 14.0, thickness + 2.0)
                    result = result.cut(at(cut, stabilizer_x, y, thickness / 2))
        elif control["name"] == "touch":
            result = result.cut(at(cq.Workplane("XY").circle(7.15).extrude(thickness + 2.0), x, y, -1.0))
        elif control["name"] == "encoder":
            result = result.cut(at(cq.Workplane("XY").box(14.0, 14.0, thickness + 2.0), x, y, thickness / 2))
        elif control["name"] == "joystick":
            result = result.cut(at(cq.Workplane("XY").circle(4.5).extrude(thickness + 2.0), x, y, -1.0))
    hole_diameter = FASTENERS["plate_head_clearance"]
    for x, y in FASTENERS["centers"]:
        result = result.cut(at(cq.Workplane("XY").circle(hole_diameter / 2).extrude(thickness + 2.0), x, y, -1.0))
    return result


def encoder_knob() -> cq.Workplane:
    height = 12.0
    result = cq.Workplane("XY").polygon(36, 18.5).extrude(height)
    dish = cq.Workplane("XY").workplane(offset=height - 1.2).circle(2.0).workplane(offset=2.2).circle(8.0).loft(combine=True)
    result = result.cut(dish)
    socket_x = 2.059
    d_socket = (
        cq.Workplane("XY")
        .moveTo(-socket_x, 2.25)
        .threePointArc((0, -3.05), (socket_x, 2.25))
        .lineTo(-socket_x, 2.25)
        .close()
        .extrude(11.8)
        .translate((0, 0, -0.1))
    )
    bushing_counterbore = cq.Workplane("XY").circle(3.7).extrude(2.5).translate((0, 0, -0.1))
    return result.cut(d_socket.union(bushing_counterbore))


def joystick_cap() -> cq.Workplane:
    hub_height = 4.0
    cap_height = 5.5
    hub = cq.Workplane("XY").circle(4.2).extrude(hub_height)
    cap = cq.Workplane("XY").circle(7.5).extrude(cap_height).translate((0, 0, hub_height))
    result = hub.union(cap)
    dish = (
        cq.Workplane("XY")
        .workplane(offset=hub_height + cap_height - 1.0)
        .circle(1.5)
        .workplane(offset=2.0)
        .circle(6.5)
        .loft(combine=True)
    )
    result = result.cut(dish)
    socket = cq.Workplane("XY").rect(3.9, 3.9).extrude(4.4).translate((0, 0, -0.1))
    key = cq.Workplane("XY").rect(1.2, 5.0).extrude(4.4).translate((0, 0, -0.1))
    return result.cut(socket.union(key))


def touch_puck() -> cq.Workplane:
    return cq.Workplane("XY").circle(7.0).extrude(2.0).edges("%Circle").fillet(0.7)


def rf_window() -> cq.Workplane:
    width, height = OPENINGS["rf_window"]["size"]
    return cq.Workplane("XY").box(width, OPENINGS["rf_window"]["thickness"], height)

def touch_floor_window() -> cq.Workplane:
    return cq.Workplane("XY").circle(OPENINGS["touch_floor_window"]["diameter"] / 2).extrude(2.0)


def component_envelopes() -> cq.Compound:
    solids = []
    for envelope in LAYOUT["component_envelopes"]:
        x, y, z = envelope["center"]
        sx, sy, sz = envelope["size"]
        solids.append(cq.Workplane("XY").box(sx, sy, sz).translate((x, y, z)).val())
    return cq.Compound.makeCompound(solids)


def simple_keycaps() -> cq.Compound:
    solids = []
    z = ENCLOSURE["assembled_stack_height"]
    for control in LAYOUT["controls"]:
        if control["kind"] not in ("mx", "mx-2u"):
            continue
        x, y = control["center"]
        width, depth = control["cap"]
        cap = rounded_box(width, depth, 6.8, 2.0).translate((x, y, z)).val()
        solids.append(cap)
    return cq.Compound.makeCompound(solids)


def assembly(exploded: bool, cnc: bool = False) -> cq.Compound:
    wall_key = "cnc_wall" if cnc else "printed_wall"
    clearance_key = "cnc_clearance" if cnc else "printed_clearance"
    wall = ENCLOSURE[wall_key]
    bottom = shell(wall, ENCLOSURE[clearance_key], cnc).val()
    pcb_origin = LAYOUT["pcb"]["origin"]
    pcb_size = LAYOUT["pcb"]["size"]
    pcb_center = tuple(pcb_origin[index] + pcb_size[index] / 2 for index in range(3))
    board = cq.Workplane("XY").box(*pcb_size).translate(pcb_center).val()
    plate_z = ENCLOSURE["base_height"] + (20.0 if exploded else 0.0)
    cap_offset = 30.0 if exploded else 0.0
    pieces = [
        bottom,
        board,
        plate().translate((0, 0, plate_z)).val(),
        simple_keycaps().translate((0, 0, cap_offset)),
    ]
    rf = OPENINGS["rf_window"]
    rf_center = (rf["center"][0], rf["center"][1] - rf["thickness"] / 2, rf["center"][2])
    touch_floor = OPENINGS["touch_floor_window"]
    pieces.extend([
        rf_window().translate(rf_center).val(),
        touch_floor_window().translate(tuple(touch_floor["center"])).val(),
    ])
    encoder = next(control for control in LAYOUT["controls"] if control["name"] == "encoder")
    joystick = next(control for control in LAYOUT["controls"] if control["name"] == "joystick")
    touch = next(control for control in LAYOUT["controls"] if control["name"] == "touch")
    control_z = ENCLOSURE["assembled_stack_height"] + cap_offset
    pieces.extend([
        encoder_knob().translate((*encoder["center"], control_z)).val(),
        joystick_cap().translate((*joystick["center"], control_z + LAYOUT["clearance_checks"]["joystick_down_travel"])).val(),
        touch_puck().translate((*touch["center"], ENCLOSURE["base_height"] + cap_offset)).val(),
    ])
    return cq.Compound.makeCompound(pieces)


def dimensioned_drawing(path: Path) -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="210mm" viewBox="0 0 210 210">
<rect width="210" height="210" fill="white"/><g transform="translate(57 42)" fill="none" stroke="#111" stroke-width="0.5"><rect x="0" y="0" width="96" height="96" rx="11"/><path d="M0 -8v-8m96 8v-8M0 -12h96M0 -15l5 3-5 3M96 -15l-5 3 5 3"/><path d="M-8 0h-8m8 96h-8M-12 0v96M-15 0l3 5 3-5M-15 96l3-5 3 5"/></g>
<g font-family="sans-serif" font-size="4" fill="#111"><text x="102" y="25" text-anchor="middle">96.00 mm</text><text x="38" y="92" transform="rotate(-90 38 92)" text-anchor="middle">96.00 mm</text><text x="15" y="160">OPEN MICRO FIRST-ARTICLE ENCLOSURE</text><text x="15" y="168">R11 corners · assembled stack 17.50 · frosted PC plate 1.50</text><text x="15" y="176">FDM: 1.80 walls / 0.25 clearance / M2 heat-set inserts</text><text x="15" y="184">CNC: 6061-T6 / 1.50 min walls / 0.10 clearance / tapped M2</text><text x="15" y="192">Deburr 0.2–0.4 · 120-grit bead blast · clear/silver anodize</text><text x="15" y="200">Keep antenna and touch windows polymer; no metal across keepouts.</text></g></svg>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, newline="\n")
    export_pdf(svg, path.with_suffix(".pdf"))


def generate(output: Path) -> None:
    printed = shell(ENCLOSURE["printed_wall"], ENCLOSURE["printed_clearance"], False)
    cnc = shell(ENCLOSURE["cnc_wall"], ENCLOSURE["cnc_clearance"], True)
    top = plate()
    knob = encoder_knob()
    joy = joystick_cap()
    puck = touch_puck()
    rf = rf_window()
    touch_insert = touch_floor_window()
    assembled = assembly(False)
    exploded = assembly(True)

    for name, shape in (("printed-bottom", printed), ("encoder-knob", knob), ("joystick-cap", joy), ("touch-puck", puck), ("rf-window", rf), ("touch-floor-window", touch_insert)):
        export_step(shape, output / "print" / f"{name}.step")
        export_stl(shape, output / "print" / f"{name}.stl")
        export_3mf([(shape, name, "#E8E8E8FF")], output / "print" / f"{name}.3mf")
    export_step(cnc, output / "cnc" / "cnc-bottom.step")
    export_step(top, output / "plate" / "frosted-pc-plate.step")
    export_dxf(top, output / "plate" / "frosted-pc-plate.dxf")
    export_stl(top, output / "plate" / "frosted-pc-plate.stl")
    export_step(component_envelopes(), output / "reference" / "component-envelopes.step")
    export_step(assembled, output / "assembly" / "assembled.step")
    export_step(exploded, output / "assembly" / "exploded.step")
    export_projection(assembled, output / "renders" / "top.svg", (0.0, 0.0, 1.0))
    export_projection(assembled, output / "renders" / "bottom.svg", (0.0, 0.0, -1.0))
    export_projection(exploded, output / "renders" / "exploded.svg", (-1.0, -1.0, 0.8))
    export_projection(printed, output / "renders" / "printed.svg", (-1.0, -1.0, 0.8))
    export_projection(cnc, output / "renders" / "silver-anodized.svg", (-1.0, -1.0, 0.8))
    dimensioned_drawing(output / "drawings" / "enclosure-dimensions.svg")
    manufacturing = {
        "cnc_material": ENCLOSURE["cnc_material"],
        "cnc_finish": ENCLOSURE["cnc_finish"],
        "cosmetic_faces": ["top rim", "four exterior walls"],
        "internal_finish": "non-cosmetic as-machined",
        "edge_break_mm": [0.2, 0.4],
        "m2_tapped_depth_mm": FASTENERS["minimum_engagement"],
        "anodize_mask": ["M2 threads"],
        "polycarbonate_inserts": ["24x14 rear RF window", "24 mm touch floor window"],
    }
    (output / "cnc" / "manufacturing.json").write_text(json.dumps(manufacturing, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Open Micro enclosure, plate, controls, and drawings")
    parser.add_argument("--output", type=Path, default=ROOT / "mechanical/generated")
    args = parser.parse_args()
    generate(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

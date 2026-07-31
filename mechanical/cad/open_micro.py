#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""Canonical production solids for the two-board exposed-PCB enclosure."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cadquery as cq

from common import LAYOUT, ROOT, export_3mf, export_pdf, export_projection, export_step, export_stl, rounded_box
from logo import engraving_tool

ENCLOSURE = LAYOUT["enclosure"]
PARTS = ENCLOSURE["parts"]
BOARDS = LAYOUT["boards"]
FASTENERS = LAYOUT["fasteners"]
OPENINGS = LAYOUT["openings"]
Z_STACK = LAYOUT["z_stack"]


def at(shape: cq.Workplane, x: float, y: float, z: float = 0.0) -> cq.Workplane:
    return shape.translate((x, y, z))


def ring(outer_width: float, outer_depth: float, height: float, outer_radius: float, wall: float) -> cq.Workplane:
    outer = rounded_box(outer_width, outer_depth, height, outer_radius)
    inner = rounded_box(
        outer_width - 2.0 * wall,
        outer_depth - 2.0 * wall,
        height + 0.2,
        max(outer_radius - wall, 0.2),
    ).translate((0.0, 0.0, -0.1))
    return outer.cut(inner)


def aluminum_bottom() -> cq.Workplane:
    """Machined bottom slab, registration pocket, retention rails, and load-path bosses."""
    spec = PARTS["bottom"]
    width, depth, height = spec["size"]
    body = at(rounded_box(width, depth, height, spec["corner_radius"]), width / 2.0, depth / 2.0)

    wall = PARTS["side_wall"]
    pocket_depth = spec["registration_pocket_depth"]
    pocket_outer_width = wall["outer_size"][0]
    pocket_outer_depth = wall["outer_size"][1]
    pocket_wall = wall["wall_thickness"] + 1.0
    pocket = ring(
        pocket_outer_width,
        pocket_outer_depth,
        pocket_depth + 0.1,
        wall["corner_radius"] - 2.0 * wall["bottom_radial_clearance"],
        pocket_wall,
    )
    body = body.cut(at(pocket, width / 2.0, depth / 2.0, height - pocket_depth))

    reset = OPENINGS["reset_pinhole"]
    reset_cut = cq.Workplane("XY").circle(reset["diameter"] / 2.0).extrude(height + 0.2)
    body = body.cut(at(reset_cut, reset["center"][0], reset["center"][1], -0.1))

    touch = OPENINGS["touch_metal_exclusion"]
    touch_cut = cq.Workplane("XY").circle(touch["diameter"] / 2.0).extrude(height + 0.2)
    body = body.cut(at(touch_cut, touch["center"][0], touch["center"][1], -0.1))

    boss_top = Z_STACK["top_control_pcb"]["z_min"]
    for x, y in FASTENERS["centers"]:
        pass_through = cq.Workplane("XY").circle(2.25).extrude(boss_top - height - 1.0)
        support = cq.Workplane("XY").circle(3.25).extrude(1.0)
        body = body.union(at(pass_through, x, y, height))
        body = body.union(at(support, x, y, boss_top - 1.0))
        tap = cq.Workplane("XY").circle(FASTENERS["cnc_tap_drill"] / 2.0).extrude(FASTENERS["cnc_tap_depth"] + 0.1)
        body = body.cut(at(tap, x, y, boss_top - FASTENERS["cnc_tap_depth"]))

    battery = LAYOUT["battery"]
    bx, by, _ = battery["center"]
    bw, bd, _ = battery["part_size"]
    pad_clearance = 0.35
    rail_width = 1.2
    rail_height = 1.2
    cavity_width = bw + 2.0 * pad_clearance
    cavity_depth = bd + 2.0 * pad_clearance
    for x, y, sx, sy in (
        (bx - cavity_width / 2.0 - rail_width / 2.0, by, rail_width, cavity_depth + 2.0 * rail_width),
        (bx + cavity_width / 2.0 + rail_width / 2.0, by, rail_width, cavity_depth + 2.0 * rail_width),
        (bx, by - cavity_depth / 2.0 - rail_width / 2.0, cavity_width, rail_width),
        (bx, by + cavity_depth / 2.0 + rail_width / 2.0, cavity_width, rail_width),
    ):
        rail = cq.Workplane("XY").box(sx, sy, rail_height, centered=(True, True, False))
        body = body.union(at(rail, x, y, height))

    logo = spec["underside_logo"]
    logo_tool = engraving_tool(ROOT / logo["source"], logo["width"], logo["depth"], tuple(logo["center"]))
    return body.cut(cq.Workplane(obj=logo_tool))


def frosted_side_wall() -> cq.Workplane:
    """Continuous frosted optical wall with lower registration and upper PCB-seat lips."""
    spec = PARTS["side_wall"]
    outer_width, outer_depth = spec["outer_size"]
    origin_x, origin_y, origin_z = spec["origin"]
    center_x = origin_x + outer_width / 2.0
    center_y = origin_y + outer_depth / 2.0
    wall = spec["wall_thickness"]
    result = at(ring(outer_width, outer_depth, spec["height"], spec["corner_radius"], wall), center_x, center_y, origin_z)

    lower_height = spec["lower_lip_height"]
    lower_outer = outer_width - 2.0 * spec["bottom_radial_clearance"]
    lower_lip = ring(lower_outer, lower_outer, lower_height, spec["corner_radius"] - spec["bottom_radial_clearance"], wall + 0.6)
    result = result.union(at(lower_lip, center_x, center_y, origin_z - lower_height))

    upper_height = spec["upper_lip_height"]
    upper_lip = ring(outer_width, outer_depth, upper_height, spec["corner_radius"], wall + 1.0)
    result = result.union(at(upper_lip, center_x, center_y, origin_z + spec["height"] - upper_height))
    for x, y in FASTENERS["centers"]:
        boss_relief = cq.Workplane("XY").circle(3.6).extrude(upper_height + 0.6)
        result = result.cut(at(boss_relief, x, y, origin_z + spec["height"] - upper_height - 0.5))
    module = next(item for item in LAYOUT["component_envelopes"] if item["name"] == "E73 module")
    relief = cq.Workplane("XY").box(module["size"][0] + 1.0, 2.4, module["size"][2] + 0.6)
    result = result.cut(at(relief, module["center"][0], 93.8, module["center"][2]))

    for name in ("usb_c", "power_switch"):
        opening = OPENINGS[name]
        clearance = 0.25
        if opening["wall"] in ("left", "right"):
            cut = cq.Workplane("XY").box(wall + 3.0, opening["size"][0] + 2.0 * clearance, opening["size"][1] + 2.0 * clearance)
        else:
            cut = cq.Workplane("XY").box(opening["size"][0] + 2.0 * clearance, wall + 3.0, opening["size"][1] + 2.0 * clearance)
        result = result.cut(at(cut, opening["center"][0], opening["center"][1], opening["center"][2]))
    return result


def pcb_envelope(board_id: str) -> cq.Workplane:
    """Board outline envelope with real mounting and reverse-emitter apertures."""
    board = BOARDS[board_id]
    ox, oy, oz = board["origin"]
    width, depth, thickness = board["size"]
    radius = board["outline"]["corner_radius"]
    result = at(rounded_box(width, depth, thickness, radius), ox + width / 2.0, oy + depth / 2.0, oz)
    diameter = FASTENERS["top_pcb_head_clearance"] if board_id == "top" else FASTENERS["sister_path_clearance"]
    axes = board["mounting_axes"] if board_id == "top" else board["mounting_axis_clearances"]
    for x, y in axes:
        hole = cq.Workplane("XY").circle(diameter / 2.0).extrude(thickness + 0.2)
        result = result.cut(at(hole, x, y, oz - 0.1))
    if board_id == "top":
        for x, y in LAYOUT["rgb_led_centers"]:
            aperture = cq.Workplane("XY").box(3.8, 3.4, thickness + 0.2)
            result = result.cut(at(aperture, x, y, oz + thickness / 2.0))
    return result


def top_control_pcb() -> cq.Workplane:
    return pcb_envelope("top")


def sister_pcb() -> cq.Workplane:
    return pcb_envelope("sister")


def encoder_knob() -> cq.Workplane:
    height = 12.0
    result = cq.Workplane("XY").polygon(36, next(item for item in LAYOUT["controls"] if item["kind"] == "encoder")["knob_diameter"]).extrude(height)
    dish = cq.Workplane("XY").workplane(offset=height - 1.2).circle(2.0).workplane(offset=2.2).circle(8.0).loft(combine=True)
    result = result.cut(dish)
    socket_x = 2.059
    socket = (
        cq.Workplane("XY")
        .moveTo(-socket_x, 2.25)
        .threePointArc((0, -3.05), (socket_x, 2.25))
        .lineTo(-socket_x, 2.25)
        .close()
        .extrude(11.8)
        .translate((0.0, 0.0, -0.1))
    )
    counterbore = cq.Workplane("XY").circle(3.7).extrude(4.5).translate((0.0, 0.0, -0.1))
    return result.cut(socket.union(counterbore))


def supplier_keycap_envelopes() -> cq.Compound:
    """Non-proprietary XDA/DSA supplier fit envelopes; not printable keycap designs."""
    caps: list[cq.Shape] = []
    cap_height = LAYOUT["keycap_envelopes"]["height"]
    cap_bottom = BOARDS["top"]["origin"][2] + BOARDS["top"]["size"][2] + 4.0
    for control in LAYOUT["controls"]:
        if control["kind"] not in ("mx", "mx-2u"):
            continue
        width, depth = control["cap"]
        x, y = control["center"]
        caps.append(at(rounded_box(width, depth, cap_height, 1.8), x, y, cap_bottom).val())
    return cq.Compound.makeCompound(caps)


def component_envelopes(board_id: str | None = None) -> cq.Compound:
    solids: list[cq.Shape] = []
    for envelope in LAYOUT["component_envelopes"]:
        if board_id is not None and envelope.get("board") != board_id:
            continue
        x, y, z = envelope["center"]
        sx, sy, sz = envelope["size"]
        solids.append(cq.Workplane("XY").box(sx, sy, sz).translate((x, y, z)).val())
    return cq.Compound.makeCompound(solids)


def assembly(exploded: bool = False) -> cq.Compound:
    lift = 1.0 if exploded else 0.0
    pieces: list[cq.Shape] = [aluminum_bottom().val()]
    pieces.append(frosted_side_wall().translate((0.0, 0.0, 8.0 * lift)).val())
    pieces.append(sister_pcb().translate((0.0, 0.0, 16.0 * lift)).val())
    pieces.append(top_control_pcb().translate((0.0, 0.0, 28.0 * lift)).val())
    pieces.append(supplier_keycap_envelopes().translate((0.0, 0.0, 40.0 * lift)))
    encoder = next(control for control in LAYOUT["controls"] if control["kind"] == "encoder")
    knob_z = BOARDS["top"]["origin"][2] + BOARDS["top"]["size"][2]
    pieces.append(encoder_knob().translate((*encoder["center"], knob_z + 40.0 * lift)).val())
    battery = LAYOUT["battery"]
    pieces.append(cq.Workplane("XY").box(*battery["part_size"]).translate(tuple(battery["center"])).val())
    return cq.Compound.makeCompound(pieces)


def dimensioned_drawing(path: Path) -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="210mm" viewBox="0 0 210 210">
<rect width="210" height="210" fill="white"/><g transform="translate(57 42)" fill="none" stroke="#111" stroke-width="0.5"><rect x="0" y="0" width="96" height="96" rx="11"/><path d="M0 -8v-8m96 8v-8M0 -12h96M0 -15l5 3-5 3M96 -15l-5 3 5 3"/><path d="M-8 0h-8m8 96h-8M-12 0v96M-15 0l3 5 3-5M-15 96l3-5 3 5"/></g>
<g font-family="sans-serif" font-size="4" fill="#111"><text x="102" y="25" text-anchor="middle">96.00 mm</text><text x="38" y="92" transform="rotate(-90 38 92)" text-anchor="middle">96.00 mm</text><text x="15" y="160">OPEN MICRO TWO-BOARD EXPOSED-PCB ENCLOSURE</text><text x="15" y="168">3.00 mm 6061-T6 bottom · 12.40 mm frosted PC wall</text><text x="15" y="176">Top structural PCB: z 15.40–17.00 · matte black · no switch plate</text><text x="15" y="184">Sister PCB: z 9.80–11.40 · 0.80 mm battery clearance</text><text x="15" y="192">M2 load path terminates in aluminum bosses; minimum engagement 4.00</text><text x="15" y="200">Touch metal exclusion Ø24.00 · rear wall is the RF window.</text></g></svg>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, newline="\n")
    export_pdf(svg, path.with_suffix(".pdf"))


def generate(output: Path) -> None:
    bottom = aluminum_bottom()
    wall = frosted_side_wall()
    top = top_control_pcb()
    sister = sister_pcb()
    knob = encoder_knob()
    assembled = assembly(False)
    exploded = assembly(True)

    production = (
        ("enclosure/aluminum-bottom", bottom, "#3A3D40FF"),
        ("enclosure/frosted-side-wall", wall, "#D8E0E080"),
        ("controls/encoder-knob", knob, "#202124FF"),
    )
    for relative, shape, color in production:
        export_step(shape, output / f"{relative}.step")
        export_stl(shape, output / f"{relative}.stl")
        export_3mf([(shape, Path(relative).name, color)], output / f"{relative}.3mf")

    export_step(top, output / "reference/top-control-pcb-envelope.step")
    export_step(sister, output / "reference/sister-pcb-envelope.step")
    export_step(component_envelopes("top"), output / "reference/top-component-envelopes.step")
    export_step(component_envelopes("sister"), output / "reference/sister-component-envelopes.step")
    export_step(assembled, output / "assembly/enclosure-assembly.step")
    export_step(exploded, output / "assembly/enclosure-exploded.step")
    export_projection(assembled, output / "renders/top.svg", (0.0, 0.0, 1.0))
    export_projection(assembled, output / "renders/front.svg", (0.0, -1.0, 0.0))
    export_projection(assembled, output / "renders/right.svg", (1.0, 0.0, 0.0))
    dimensioned_drawing(output / "drawings/enclosure-dimensions.svg")

    manufacturing = {
        "revision": LAYOUT["revision"],
        "datum": LAYOUT["coordinate_system"],
        "overall_before_keycaps_mm": ENCLOSURE["computed_overall_height_before_keycaps"],
        "parts": {
            "aluminum_bottom": PARTS["bottom"],
            "frosted_side_wall": PARTS["side_wall"],
            "top_surface": BOARDS["top"],
            "sister_board": BOARDS["sister"],
        },
        "fasteners": FASTENERS,
        "touch_metal_exclusion": OPENINGS["touch_metal_exclusion"],
        "notes": [
            "The matte-black top control PCB is the exposed structural top; do not add a plate.",
            "The continuous neutral-frosted side wall carries light from eight inward-mounted side emitters.",
            "Vendor-made uniform XDA/DSA MX keycaps are procurement items; CAD includes fit envelopes only.",
        ],
    }
    (output / "cnc").mkdir(parents=True, exist_ok=True)
    (output / "cnc/manufacturing.json").write_text(json.dumps(manufacturing, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "mechanical/generated")
    args = parser.parse_args()
    generate(args.output.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

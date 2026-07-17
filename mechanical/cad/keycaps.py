#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import cadquery as cq
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.ops import unary_union
from svgpathtools import svg2paths2

from common import ROOT, export_3mf, export_projection, export_step, export_stl, rounded_box

KEYCAP_ROOT = ROOT / "mechanical/keycaps"
FIT = json.loads((KEYCAP_ROOT / "fit.json").read_text())
ICON_SCALE = 0.36
ICON_STROKE = 0.60
LEGEND_HEIGHT = 0.45
CAP_HEIGHT = 8.2
STEM_CROSS = FIT["selected_stem"]["cross_mm"]
STEM_ARM = FIT["selected_stem"]["arm_mm"]


def lofted_cap(width: float, depth: float) -> cq.Workplane:
    result = (
        cq.Workplane("XY")
        .rect(width, depth)
        .workplane(offset=6.5)
        .rect(width - 2.0, depth - 2.0)
        .workplane(offset=1.7)
        .rect(width - 2.8, depth - 2.8)
        .loft(combine=True)
    )
    dish = cq.Workplane("XY").workplane(offset=CAP_HEIGHT - 0.75).circle(2.5).workplane(offset=2.0).circle(7.0).loft(combine=True)
    result = result.cut(dish)
    cavity = rounded_box(width - 3.0, depth - 3.0, 6.7, 0.8).translate((0, 0, -0.1))
    return result.cut(cavity)


def stem_socket(x: float = 0.0, y: float = 0.0, cross: float = STEM_CROSS, arm: float = STEM_ARM) -> tuple[cq.Workplane, cq.Workplane]:
    boss = cq.Workplane("XY").circle(3.25).extrude(4.2).translate((x, y, 2.8))
    horizontal = cq.Workplane("XY").rect(cross, arm).extrude(4.6).translate((x, y, 1.8))
    vertical = cq.Workplane("XY").rect(arm, cross).extrude(4.6).translate((x, y, 1.8))
    return boss, horizontal.union(vertical)


def keycap(units: float = 1.0, stem_cross: float = STEM_CROSS, stem_arm: float = STEM_ARM) -> cq.Workplane:
    width = 18.0 if units == 1.0 else 37.0
    result = lofted_cap(width, 18.0)
    spacing = FIT["stabilizer_spacing_mm"] / 2
    locations = [(0.0, 0.0)] if units == 1.0 else [(0.0, 0.0), (-spacing, 0.0), (spacing, 0.0)]
    for x, y in locations:
        boss, socket = stem_socket(x, y, stem_cross, stem_arm)
        result = result.union(boss).cut(socket)
    for x in (-1, 1):
        rib = cq.Workplane("XY").box(4.5, 0.8, 3.5, centered=(True, True, False)).translate((x * 4.8, 0, 2.8))
        result = result.union(rib)
    return result


def sampled_lines(icon_path: Path) -> list[LineString]:
    paths, _, _ = svg2paths2(str(icon_path))
    lines = []
    for path in paths:
        for segment in path:
            samples = max(2, math.ceil(segment.length(error=1e-4) / 0.8) + 1)
            points = []
            for index in range(samples):
                value = segment.point(index / (samples - 1))
                points.append(((value.real - 12.0) * ICON_SCALE, (12.0 - value.imag) * ICON_SCALE))
            if len(set(points)) > 1:
                lines.append(LineString(points))
    if not lines:
        raise RuntimeError(f"icon has no drawable paths: {icon_path.name}")
    return lines


def icon_geometry(name: str) -> Polygon | MultiPolygon:
    geometry = unary_union(sampled_lines(KEYCAP_ROOT / "icons" / "src" / f"{name}.svg")).buffer(
        ICON_STROKE / 2,
        quad_segs=8,
        cap_style="round",
        join_style="round",
    )
    if geometry.is_empty or not geometry.is_valid:
        raise RuntimeError(f"invalid normalized icon geometry: {name}")
    return geometry


def polygon_solid(geometry: Polygon | MultiPolygon, z: float, height: float) -> cq.Compound:
    polygons = [geometry] if isinstance(geometry, Polygon) else list(geometry.geoms)
    solids = []
    for polygon in polygons:
        outer_points = [cq.Vector(x, y, 0) for x, y in polygon.exterior.coords]
        outer = cq.Wire.makePolygon(outer_points, close=True)
        holes = []
        for ring in polygon.interiors:
            holes.append(cq.Wire.makePolygon([cq.Vector(x, y, 0) for x, y in ring.coords], close=True))
        solid = cq.Solid.extrudeLinear(outer, holes, cq.Vector(0, 0, height)).translate((0, 0, z))
        solids.append(solid)
    return cq.Compound.makeCompound(solids)


def normalized_svg(name: str, geometry: Polygon | MultiPolygon, path: Path) -> None:
    polygons = [geometry] if isinstance(geometry, Polygon) else list(geometry.geoms)
    path_data = []
    for polygon in polygons:
        for ring in [polygon.exterior, *polygon.interiors]:
            points = list(ring.coords)
            path_data.append("M" + " ".join(f"{x + 6:.4f},{6 - y:.4f}" for x, y in points) + "Z")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12">'
        f'<path d="{" ".join(path_data)}" fill="black" fill-rule="evenodd"/>'
        "</svg>\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, newline="\n")


def fit_coupon() -> cq.Workplane:
    result = rounded_box(72.0, 26.0, 2.0, 2.0)
    crosses = FIT["coupon_candidates_mm"]
    for index, (cross, arm) in enumerate(crosses):
        x = -28.0 + index * 14.0
        boss = cq.Workplane("XY").circle(3.25).extrude(5.0).translate((x, 0.0, 2.0))
        horizontal = cq.Workplane("XY").rect(cross, arm).extrude(4.5).translate((x, 0.0, 2.6))
        vertical = cq.Workplane("XY").rect(arm, cross).extrude(4.5).translate((x, 0.0, 2.6))
        result = result.union(boss).cut(horizontal.union(vertical))
    for index, gap in enumerate(FIT["clearance_slots_mm"]):
        x = -22.5 + index * 15.0
        slot = cq.Workplane("XY").box(gap, 5.0, 2.2).translate((x, 9.5, 1.0))
        result = result.cut(slot)
    return result


def generate(output: Path) -> None:
    lock = json.loads((KEYCAP_ROOT / "icons" / "icons.lock.json").read_text())
    blank = keycap()
    blank_2u = keycap(2.0)
    coupon = fit_coupon()
    export_step(blank, output / "keycaps" / "blank-1u.step")
    export_stl(blank, output / "keycaps" / "blank-1u.stl")
    export_3mf([(blank, "blank-1u", "#E8E8E8FF")], output / "keycaps" / "blank-1u.3mf")
    export_step(blank_2u, output / "keycaps" / "blank-2u.step")
    export_stl(blank_2u, output / "keycaps" / "blank-2u.stl")
    export_3mf([(blank_2u, "blank-2u", "#E8E8E8FF")], output / "keycaps" / "blank-2u.3mf")
    export_step(coupon, output / "keycaps" / "fit-coupon.step")
    export_stl(coupon, output / "keycaps" / "fit-coupon.stl")
    export_3mf([(coupon, "fit-coupon", "#E8E8E8FF")], output / "keycaps" / "fit-coupon.3mf")

    generated_icons = []
    for record in lock["icons"]:
        name = record["name"]
        geometry = icon_geometry(name)
        legend = polygon_solid(geometry, CAP_HEIGHT - 0.78, LEGEND_HEIGHT + 0.45)
        raised = blank.union(cq.Workplane(obj=legend))
        engraving_tool = polygon_solid(geometry, CAP_HEIGHT - 1.05, 1.2)
        engraved = blank.cut(cq.Workplane(obj=engraving_tool))
        export_step(raised, output / "keycaps" / "raised" / f"{name}.step")
        export_stl(raised, output / "keycaps" / "raised" / f"{name}.stl")
        export_step(engraved, output / "keycaps" / "engraved" / f"{name}.step")
        export_stl(engraved, output / "keycaps" / "engraved" / f"{name}.stl")
        export_3mf(
            [(blank, f"{name}-body", "#E8E8E8FF"), (legend, f"{name}-legend", "#1A1A1AFF")],
            output / "keycaps" / "two-color" / f"{name}.3mf",
        )
        normalized_svg(name, geometry, output / "keycaps" / "icons" / f"{name}.svg")
        generated_icons.append({**record, "normalized_stroke_mm": ICON_STROKE})

    microphone_geometry = icon_geometry("mic")
    microphone_legend = polygon_solid(microphone_geometry, CAP_HEIGHT - 0.78, LEGEND_HEIGHT + 0.45)
    microphone_raised = blank_2u.union(cq.Workplane(obj=microphone_legend))
    microphone_engraving = polygon_solid(microphone_geometry, CAP_HEIGHT - 1.05, 1.2)
    microphone_engraved = blank_2u.cut(cq.Workplane(obj=microphone_engraving))
    export_step(microphone_raised, output / "keycaps" / "raised" / "microphone-2u.step")
    export_stl(microphone_raised, output / "keycaps" / "raised" / "microphone-2u.stl")
    export_step(microphone_engraved, output / "keycaps" / "engraved" / "microphone-2u.step")
    export_stl(microphone_engraved, output / "keycaps" / "engraved" / "microphone-2u.stl")
    export_3mf(
        [
            (blank_2u.cut(cq.Workplane(obj=microphone_legend)), "microphone-2u-body", "#E8E8E8FF"),
            (microphone_legend, "microphone-2u-legend", "#1A1A1AFF"),
        ],
        output / "keycaps" / "two-color" / "microphone-2u.3mf",
    )

    terminal = blank.union(cq.Workplane(obj=polygon_solid(icon_geometry("terminal"), CAP_HEIGHT - 0.78, LEGEND_HEIGHT + 0.45)))
    engraved_terminal = blank.cut(cq.Workplane(obj=polygon_solid(icon_geometry("terminal"), CAP_HEIGHT - 1.05, 1.2)))
    test_set = cq.Compound.makeCompound([
        blank.translate((-21.0, 0.0, 0.0)).val(),
        terminal.val(),
        engraved_terminal.translate((21.0, 0.0, 0.0)).val(),
    ])
    export_step(test_set, output / "keycaps" / "test-cap-set.step")
    export_stl(test_set, output / "keycaps" / "test-cap-set.stl")
    export_projection(test_set, output / "renders" / "keycap-test-set.svg", (-1.0, -1.0, 0.8))

    manifest = {
        "profile": "Open Micro sculpted uniform profile",
        "compatibility": "Cherry MX cruciform; CPG151101S11 hot-swap switches",
        "units": ["1u", "2u"],
        "cap_height_mm": CAP_HEIGHT,
        "stem_cross_mm": STEM_CROSS,
        "stem_arm_mm": STEM_ARM,
        "legend_height_mm": LEGEND_HEIGHT,
        "minimum_normalized_stroke_mm": ICON_STROKE,
        "fit_coupon_crosses_mm": FIT["coupon_candidates_mm"],
        "fit_configuration": "mechanical/keycaps/fit.json",
        "stabilizer_spacing_mm": FIT["stabilizer_spacing_mm"],
        "icons": generated_icons,
        "microphone_2u": {
            "artifact": "keycaps/two-color/microphone-2u.3mf",
            "units": 2.0,
            "legend": "mic",
            "objects": ["microphone-2u-body", "microphone-2u-legend"],
            "stabilizer_spacing_mm": FIT["stabilizer_spacing_mm"],
        },
        "first_keycap_order": {
            "gate": "Approve one stem-fit coupon before ordering the full keycap set.",
            "artifacts": [
                {
                    "artifact": "keycaps/fit-coupon.3mf",
                    "quantity": 1,
                    "purpose": "select the retaining cross and verify process clearance",
                },
                {
                    "artifact": "keycaps/two-color/microphone-2u.3mf",
                    "quantity": 1,
                    "purpose": "verify 2u fit, stabilizer return, and two-object color registration",
                },
            ],
        },
    }
    (output / "keycaps" / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Open Micro Cherry MX keycaps and icon legends")
    parser.add_argument("--output", type=Path, default=ROOT / "mechanical/generated")
    args = parser.parse_args()
    generate(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

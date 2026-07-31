#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""Validate two-board mechanical contracts and exported production artifacts."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LAYOUT = json.loads((ROOT / "mechanical/layout.json").read_text())


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def close(first: float, second: float, tolerance: float = 1e-6) -> bool:
    return abs(first - second) <= tolerance


def validate_source() -> dict[str, object]:
    require(LAYOUT["units"] == "mm", "mechanical dimensions must be millimeters")
    require(LAYOUT["revision"] == "1.0-two-board-exposed-pcb", "mechanical revision differs")
    enclosure = LAYOUT["enclosure"]
    parts = enclosure["parts"]
    require(set(parts) == {"bottom", "side_wall", "top_surface"}, "enclosure must contain exactly three source parts")
    require(parts["top_surface"]["part"] == "top_control_pcb", "top surface must be the control PCB")
    require(parts["bottom"]["size"] == [96.0, 96.0, 3.0], "aluminum bottom dimensions differ")
    require(parts["bottom"]["material"] == "6061-T6 aluminum", "bottom alloy differs")
    require(parts["side_wall"]["material"] == "neutral frosted polycarbonate", "side-wall material differs")
    require(parts["side_wall"]["height"] == enclosure["computed_wall_height"] == 12.4, "side-wall height differs")
    require(parts["side_wall"]["removable"] and parts["side_wall"]["rf_transparent"], "side wall must be removable and RF transparent")
    require(enclosure["computed_overall_height_before_keycaps"] <= enclosure["maximum_overall_height_before_keycaps"], "pre-keycap stack exceeds 20 mm")

    boards = LAYOUT["boards"]
    require(set(boards) == {"top", "sister"}, "mechanical source must define top and sister boards")
    top = boards["top"]
    sister = boards["sister"]
    require(top["size"] == [96.0, 96.0, 1.6] and top["origin"] == [0.0, 0.0, 15.4], "top PCB envelope differs")
    require(top["structural_top_surface"] and not top["separate_switch_plate"], "top PCB must replace the separate plate")
    require(top["solder_mask"] == "matte black both sides" and top["surface_finish"] == "ENIG", "top PCB finish differs")
    require(sister["origin"] == [2.5, 2.5, 9.8] and sister["size"] == [91.0, 91.0, 1.6], "sister PCB envelope differs")
    require(sister["outline"]["kind"] == "courtyard-derived-rounded-rectangle", "sister outline must be courtyard-derived")
    require(sister["side_wall_minimum_clearance"] >= 0.3, "sister-to-wall clearance is below 0.3 mm")

    z = LAYOUT["z_stack"]
    require(close(z["battery"]["z_min"] - z["bottom"]["z_max"], LAYOUT["clearance_checks"]["battery_to_bottom"]), "battery-bottom clearance differs")
    require(close(z["sister_pcb"]["z_min"] - z["battery"]["z_max"], LAYOUT["clearance_checks"]["battery_to_sister_pcb"]), "battery-sister clearance differs")
    require(close(z["top_control_pcb"]["z_min"] - z["highest_sister_component_z"], LAYOUT["clearance_checks"]["sister_component_to_top_pcb"]), "sister-component-top clearance differs")
    require(close(z["top_control_pcb"]["z_max"], enclosure["computed_overall_height_before_keycaps"]), "top PCB does not terminate the enclosure stack")

    controls = LAYOUT["controls"]
    mx_controls = [item for item in controls if item["kind"] in ("mx", "mx-2u")]
    touch = next(item for item in controls if item["kind"] == "capacitive")
    encoder = next(item for item in controls if item["kind"] == "encoder")
    require(len(mx_controls) == 12 and sum(item["kind"] == "mx-2u" for item in mx_controls) == 1, "MX control count differs")
    require({item["id"] for item in controls if "id" in item} == set(range(13)), "logical control IDs must be exactly 0 through 12")
    require(encoder["control_ids"] == [13, 14, 15] and encoder["name"] == "volume-encoder", "encoder control IDs differ")
    require(encoder["knob_diameter"] == 18.0, "encoder knob diameter must preserve 0.8 mm keycap clearance")
    require("joystick" not in json.dumps(LAYOUT).lower(), "obsolete joystick remains in mechanical source")

    caps = LAYOUT["keycap_envelopes"]
    require(caps["profile"] == "uniform XDA/DSA supplier envelope", "vendor keycap profile differs")
    require(caps["one_u"]["count"] == 11 and caps["two_u"]["count"] == 1, "vendor keycap quantities differ")
    require(caps["one_u"]["size"] == [18.5, 18.5] and caps["two_u"]["size"] == [37.5, 18.5], "vendor keycap fit envelopes differ")
    require(caps["two_u"]["stabilizer_spacing"] == 23.8, "2U stabilizer spacing differs")

    require(len(LAYOUT["rgb_led_centers"]) == 13, "logical reverse-emitter count differs")
    side_emitters = LAYOUT["side_emitters"]
    require(len(side_emitters) == 8 and len({item["reference"] for item in side_emitters}) == 8, "side-emitter count or references differ")
    require({item["side"] for item in side_emitters} == {"front", "right", "rear", "left"}, "side emitters must cover all four walls")
    require(all(0 <= item["logical_source"] <= 12 for item in side_emitters), "side emitter maps outside logical LED range")

    interconnect = next(item for item in LAYOUT["component_envelopes"] if item["name"] == "board interconnect")
    require(interconnect["center"] == [76.575, 19.425, 13.4] and interconnect["size"][2] == z["board_interconnect_mated_height"], "board interconnect envelope differs")
    require(interconnect["boards"] == ["top", "sister"], "board interconnect must span both PCBs")

    fasteners = LAYOUT["fasteners"]
    engagement = fasteners["screw_length"] - top["size"][2]
    require(engagement >= fasteners["minimum_engagement"], "M2 thread engagement is below 4.0 mm")
    require(top["mounting_axes"] == fasteners["centers"] == sister["mounting_axis_clearances"], "mounting axes differ across load path")
    antenna = LAYOUT["antenna_keepout"]
    ax0, ay0, _ = antenna["origin"]
    aw, ad, _ = antenna["size"]
    require(all(not (ax0 <= x <= ax0 + aw and ay0 <= y <= ay0 + ad) for x, y in fasteners["centers"]), "fastener enters antenna keepout")

    exclusion = LAYOUT["openings"]["touch_metal_exclusion"]
    touch_to_metal = exclusion["diameter"] / 2.0 - touch["diameter"] / 2.0
    require(touch["center"] == exclusion["center"][:2], "touch and metal exclusion centers differ")
    require(touch_to_metal >= LAYOUT["clearance_checks"]["touch_to_metal"], "touch-to-metal radial clearance is below 5.0 mm")
    require(parts["bottom"]["registration_pocket_depth"] == parts["side_wall"]["lower_lip_height"], "lower registration lip depth differs")
    require(parts["side_wall"]["upper_lip_height"] == 0.6, "upper PCB-seat lip differs")

    return {
        "revision": LAYOUT["revision"],
        "overall_before_keycaps_mm": enclosure["computed_overall_height_before_keycaps"],
        "boards": sorted(boards),
        "logical_controls": 16,
        "mx_switches": len(mx_controls),
        "physical_rgb_emitters": len(LAYOUT["rgb_led_centers"]) + len(side_emitters),
        "vendor_keycaps": caps["one_u"]["count"] + caps["two_u"]["count"],
        "screw_thread_engagement_mm": engagement,
        "touch_to_metal_radial_clearance_mm": touch_to_metal,
    }


def step_bounds(path: Path) -> list[float]:
    import cadquery as cq

    bounds = cq.importers.importStep(str(path)).val().BoundingBox()
    return [bounds.xlen, bounds.ylen, bounds.zlen]


def validate_output(output: Path) -> dict[str, object]:
    required = {
        "enclosure/aluminum-bottom.step",
        "enclosure/aluminum-bottom.stl",
        "enclosure/aluminum-bottom.3mf",
        "enclosure/frosted-side-wall.step",
        "enclosure/frosted-side-wall.stl",
        "enclosure/frosted-side-wall.3mf",
        "controls/encoder-knob.step",
        "controls/encoder-knob.stl",
        "controls/encoder-knob.3mf",
        "reference/top-control-pcb-envelope.step",
        "reference/sister-pcb-envelope.step",
        "reference/top-component-envelopes.step",
        "reference/sister-component-envelopes.step",
        "reference/vendor-keycap-fit-envelopes.step",
        "reference/vendor-keycap-procurement.json",
        "assembly/enclosure-assembly.step",
        "assembly/enclosure-exploded.step",
        "assembly/full-assembly.step",
        "assembly/full-assembly.glb",
        "assembly/full-assembly.3mf",
        "assembly/full-assembly-spec.json",
        "renders/top.svg",
        "renders/front.svg",
        "renders/right.svg",
        "renders/full-assembly-hero.png",
        "renders/full-assembly-cutaway.png",
        "drawings/enclosure-dimensions.svg",
        "drawings/enclosure-dimensions.pdf",
        "cnc/manufacturing.json",
    }
    files = {str(path.relative_to(output)) for path in output.rglob("*") if path.is_file()}
    missing = sorted(required - files)
    require(not missing, f"mechanical export is missing required artifacts: {missing}")
    require(all((output / relative).stat().st_size > 0 for relative in required), "mechanical export contains an empty required artifact")

    obsolete_names = [
        relative
        for relative in files
        if "joystick" in relative.lower()
        or "frosted-pc-plate" in relative.lower()
        or relative.startswith("keycaps/")
        or "legend" in relative.lower()
        or "fit-coupon" in relative.lower()
    ]
    require(not obsolete_names, f"obsolete plate, joystick, or custom-keycap artifacts remain: {obsolete_names}")

    bottom_bounds = step_bounds(output / "enclosure/aluminum-bottom.step")
    wall_bounds = step_bounds(output / "enclosure/frosted-side-wall.step")
    top_bounds = step_bounds(output / "reference/top-control-pcb-envelope.step")
    sister_bounds = step_bounds(output / "reference/sister-pcb-envelope.step")
    require(all(close(value, expected, 0.02) for value, expected in zip(bottom_bounds[:2], [96.0, 96.0])), f"aluminum bottom STEP bounds differ: {bottom_bounds}")
    require(all(close(value, expected, 0.02) for value, expected in zip(wall_bounds[:2], [95.6, 95.6])), f"side-wall STEP bounds differ: {wall_bounds}")
    require(all(close(value, expected, 0.02) for value, expected in zip(top_bounds, [96.0, 96.0, 1.6])), f"top PCB STEP bounds differ: {top_bounds}")
    require(all(close(value, expected, 0.02) for value, expected in zip(sister_bounds, [91.0, 91.0, 1.6])), f"sister PCB STEP bounds differ: {sister_bounds}")

    assembly = json.loads((output / "assembly/full-assembly-spec.json").read_text())
    validation = assembly["validation"]
    require(validation["passed"], "full assembly validation did not pass")
    require(validation["prohibited_collision_pairs"] == [], "full assembly contains prohibited collisions")
    require(validation["wall_board_overlaps"] == {} and validation["registration_overlap_mm3"] == 0.0, "wall registration intersects another solid")
    require(validation["battery_to_sister_pcb_clearance_mm"] >= 0.8, "exported battery-to-sister clearance is below 0.8 mm")
    require(validation["minimum_sister_component_to_top_pcb_clearance_mm"] >= 1.0, "exported component-to-top clearance is below 1.0 mm")
    require(validation["minimum_side_emitter_to_wall_clearance_mm"] >= 0.85, "exported emitter-to-wall clearance is below 0.85 mm")
    require(validation["encoder_knob_to_keycap_clearance_mm"] >= 0.8, "exported knob-to-keycap clearance is below 0.8 mm")
    require(validation["touch_electrode_to_metal_radial_clearance_mm"] >= 5.0, "exported touch-to-metal clearance is below 5.0 mm")
    require(validation["antenna_keepout_metal_overlaps"] == {}, "exported metal enters antenna keepout")
    require(validation["screw_thread_engagement_mm"] >= 4.0 and validation["screw_head_pcb_overlaps"] == [], "exported M2 load path differs")
    require(validation["counts"] == {
        "fasteners": 4,
        "one_u_keycaps": 11,
        "physical_rgb_emitters": 21,
        "reverse_rgb_emitters": 13,
        "side_rgb_emitters": 8,
        "two_u_keycaps": 1,
        "vendor_keycaps": 12,
    }, "full assembly part counts differ")
    require(assembly["materials"]["pcb"]["color"] == "#111315", "PCB render material is not matte black")
    require(assembly["materials"]["frosted_pc"]["opacity"] < 0.6, "side-wall render material is not translucent")
    require(assembly["materials"]["pbt"]["material"] == "matte dark PBT vendor keycap", "vendor keycap material differs")

    procurement = json.loads((output / "reference/vendor-keycap-procurement.json").read_text())
    require(procurement["production_geometry"] is False, "vendor envelope was mislabeled as production keycap geometry")
    require(procurement["requirements"]["total_count"] == 12, "vendor keycap procurement count differs")

    from PIL import Image

    image_sizes = {}
    for name in ("full-assembly-hero.png", "full-assembly-cutaway.png"):
        with Image.open(output / "renders" / name) as image:
            image_sizes[name] = list(image.size)
            require(image.width >= 2000 and image.height >= 1500, f"{name} is below 2000 × 1500")

    import trimesh

    scene = trimesh.load(output / "assembly/full-assembly.glb", force="scene")
    require(len(scene.geometry) >= 60, "full-assembly GLB does not contain the expected detailed part set")
    require(all(math.isfinite(value) for value in scene.bounds.reshape(-1)), "full-assembly GLB has invalid bounds")

    generated_text = "\n".join(
        path.read_text(errors="ignore")
        for path in output.rglob("*")
        if path.is_file() and path.suffix.lower() in {".json", ".svg"}
    ).lower()
    require("joystick" not in generated_text, "obsolete joystick remains in generated mechanical metadata")
    require("custom keycap" not in generated_text and "custom-keycap" not in generated_text, "custom keycap production language remains")

    return {
        "required_artifacts": len(required),
        "step_bounds_mm": {
            "aluminum_bottom": [round(value, 3) for value in bottom_bounds],
            "frosted_side_wall": [round(value, 3) for value in wall_bounds],
            "top_control_pcb": [round(value, 3) for value in top_bounds],
            "sister_pcb": [round(value, 3) for value in sister_bounds],
        },
        "render_sizes_px": image_sizes,
        "glb_geometries": len(scene.geometry),
        "assembly_validation": validation,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report: dict[str, object] = {"source": validate_source()}
    if args.output is not None:
        require(args.output.is_dir(), f"mechanical output directory not found: {args.output}")
        report["artifacts"] = validate_output(args.output.resolve())
        report_path = args.output.resolve() / "reports/mechanical-check.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("mechanical two-board source and artifact checks: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

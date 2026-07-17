#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0

from __future__ import annotations

import argparse
import hashlib
import json
import math
import zipfile
import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

import trimesh
from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description="Verify Open Micro mechanical fabrication artifacts")
parser.add_argument("--output", type=Path, default=ROOT / "mechanical/generated")
OUTPUT = parser.parse_args().output.resolve()
LAYOUT = json.loads((ROOT / "mechanical/layout.json").read_text())
KEYCAP_FIT = json.loads((ROOT / "mechanical/keycaps/fit.json").read_text())


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def close(left: float, right: float, tolerance: float = 0.001) -> bool:
    return abs(left - right) <= tolerance


def rectangle_gap(first: tuple[float, float, float, float], second: tuple[float, float, float, float]) -> float:
    x1, y1, width1, depth1 = first
    x2, y2, width2, depth2 = second
    dx = max(abs(x1 - x2) - (width1 + width2) / 2, 0.0)
    dy = max(abs(y1 - y2) - (depth1 + depth2) / 2, 0.0)
    return math.hypot(dx, dy)


def circle_rectangle_gap(center: tuple[float, float], radius: float, rectangle: tuple[float, float, float, float]) -> float:
    x, y, width, depth = rectangle
    dx = max(abs(center[0] - x) - width / 2, 0.0)
    dy = max(abs(center[1] - y) - depth / 2, 0.0)
    return math.hypot(dx, dy) - radius


def box_gap(first: dict[str, object], second: dict[str, object]) -> float:
    separations = []
    for axis in range(3):
        center_gap = abs(first["center"][axis] - second["center"][axis])
        half_sizes = (first["size"][axis] + second["size"][axis]) / 2
        separations.append(max(center_gap - half_sizes, 0.0))
    return math.sqrt(sum(value * value for value in separations))
def boxes_overlap(first: dict[str, object], second: dict[str, object]) -> bool:
    return all(
        abs(first["center"][axis] - second["center"][axis])
        < (first["size"][axis] + second["size"][axis]) / 2
        for axis in range(3)
    )




def load_mesh(path: Path) -> trimesh.Trimesh:
    loaded = trimesh.load_mesh(path, force="mesh", process=True)
    if isinstance(loaded, trimesh.Scene):
        loaded = loaded.to_geometry()
    require(isinstance(loaded, trimesh.Trimesh), f"not a triangle mesh: {path}")
    return loaded


def verify_mesh(path: Path) -> trimesh.Trimesh:
    value = load_mesh(path)
    require(len(value.faces) >= 12, f"mesh has too few faces: {path}")
    require(value.is_watertight, f"mesh is not watertight: {path}")
    require(value.is_winding_consistent, f"mesh winding is inconsistent: {path}")
    require(value.volume > 0.1, f"mesh has no positive volume: {path}")
    require(all(math.isfinite(number) for number in value.bounds.flatten()), f"mesh bounds invalid: {path}")
    return value


def verify_3mf(path: Path, object_count: int) -> None:
    with zipfile.ZipFile(path) as archive:
        require(archive.testzip() is None, f"corrupt 3MF archive: {path}")
        require(
            set(archive.namelist()) == {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"},
            f"unexpected 3MF entries: {path}",
        )
        model = ET.fromstring(archive.read("3D/3dmodel.model"))
    namespace = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
    objects = model.findall("m:resources/m:object", namespace)
    items = model.findall("m:build/m:item", namespace)
    materials = model.findall("m:resources/m:basematerials/m:base", namespace)
    require(len(objects) == object_count and len(items) == object_count, f"3MF object count differs: {path}")
    require(len(materials) == object_count, f"3MF materials differ: {path}")
    for item in objects:
        vertex_nodes = item.findall("m:mesh/m:vertices/m:vertex", namespace)
        triangle_nodes = item.findall("m:mesh/m:triangles/m:triangle", namespace)
        require(len(vertex_nodes) >= 4 and len(triangle_nodes) >= 4, f"3MF mesh is empty: {path}")
        vertices = [[float(node.attrib[axis]) for axis in ("x", "y", "z")] for node in vertex_nodes]
        triangles = [[int(node.attrib[axis]) for axis in ("v1", "v2", "v3")] for node in triangle_nodes]
        value = trimesh.Trimesh(vertices=vertices, faces=triangles, process=True)
        require(value.is_watertight and value.is_winding_consistent, f"3MF mesh is not manifold: {path}")
        require(abs(value.volume) > 0.01, f"3MF mesh has no volume: {path}")


def expected_artifacts(icon_names: list[str]) -> set[str]:
    expected: set[str] = set()
    for name in ("printed-bottom", "encoder-knob", "joystick-cap", "touch-puck", "rf-window", "touch-floor-window"):
        for suffix in ("step", "stl", "3mf"):
            expected.add(f"print/{name}.{suffix}")
    expected.update(
        {
            "cnc/cnc-bottom.step",
            "cnc/manufacturing.json",
            "plate/frosted-pc-plate.step",
            "plate/frosted-pc-plate.stl",
            "plate/frosted-pc-plate.dxf",
            "reference/component-envelopes.step",
            "assembly/assembled.step",
            "assembly/exploded.step",
            "assembly/full-assembly.step",
            "assembly/full-assembly.glb",
            "assembly/full-assembly.3mf",
            "assembly/full-assembly-spec.json",
            "drawings/enclosure-dimensions.svg",
            "drawings/enclosure-dimensions.pdf",
        }
    )
    for name in ("top", "bottom", "exploded", "printed", "silver-anodized", "keycap-test-set"):
        expected.add(f"renders/{name}.svg")
        expected.add(f"renders/{name}.png")
    for name in ("full-assembly-hero", "full-assembly-cutaway"):
        expected.add(f"renders/{name}.png")
    for name in ("blank-1u", "blank-2u", "fit-coupon"):
        for suffix in ("step", "stl", "3mf"):
            expected.add(f"keycaps/{name}.{suffix}")
    expected.update({"keycaps/test-cap-set.step", "keycaps/test-cap-set.stl", "keycaps/manifest.json"})
    expected.update(
        {
            "keycaps/raised/microphone-2u.step",
            "keycaps/raised/microphone-2u.stl",
            "keycaps/engraved/microphone-2u.step",
            "keycaps/engraved/microphone-2u.stl",
            "keycaps/two-color/microphone-2u.3mf",
        }
    )
    for name in icon_names:
        expected.update(
            {
                f"keycaps/icons/{name}.svg",
                f"keycaps/raised/{name}.step",
                f"keycaps/raised/{name}.stl",
                f"keycaps/engraved/{name}.step",
                f"keycaps/engraved/{name}.stl",
                f"keycaps/two-color/{name}.3mf",
            }
        )
    return expected


def require_extents(mesh: trimesh.Trimesh, expected: tuple[float, float, float], label: str, tolerance: float = 0.12) -> None:
    for actual, target in zip(mesh.extents, expected, strict=True):
        require(abs(actual - target) <= tolerance, f"{label} extent {actual:.3f} mm differs from {target:.3f} mm")


def section_loops(mesh: trimesh.Trimesh, z: float, label: str) -> list[tuple[float, float, float, float]]:
    section = mesh.section(plane_origin=(0.0, 0.0, z), plane_normal=(0.0, 0.0, 1.0))
    require(section is not None, f"{label} section is empty")
    loops = []
    for entity in section.entities:
        points = section.vertices[entity.points]
        minimum = points[:, :2].min(axis=0)
        maximum = points[:, :2].max(axis=0)
        center = (minimum + maximum) / 2
        size = maximum - minimum
        loops.append((float(center[0]), float(center[1]), float(size[0]), float(size[1])))
    return loops


def require_section_opening(
    loops: list[tuple[float, float, float, float]],
    center: tuple[float, float],
    size: tuple[float, float],
    label: str,
) -> None:
    matches = [
        loop
        for loop in loops
        if math.hypot(loop[0] - center[0], loop[1] - center[1]) <= 0.08
        and abs(loop[2] - size[0]) <= 0.15
        and abs(loop[3] - size[1]) <= 0.15
    ]
    require(len(matches) == 1, f"section opening differs: {label}")


# Source-local layout, fit, keepout, and component-envelope contracts.
require(LAYOUT["units"] == "mm", "mechanical layout units must be millimeters")
enclosure = LAYOUT["enclosure"]
require(enclosure["assembled_stack_height"] == enclosure["base_height"] + enclosure["plate_thickness"], "assembled stack differs")
require(enclosure["printed_wall"] >= 1.8 and enclosure["cnc_wall"] >= 1.5, "enclosure wall is below minimum")
require(enclosure["printed_clearance"] >= 0.25 and enclosure["cnc_clearance"] >= 0.10, "fabrication clearance is below minimum")
logo = enclosure["underside_logo"]
require(
    logo == {
        "source": "logo.png",
        "sha256": "517b1a1cd7484142b92612106747dcdd06d4436571b4d28f4e5a47c34ed72e71",
        "center": [48.0, 48.0],
        "width": 34.0,
        "depth": 0.45,
    },
    "underside logo configuration differs",
)
logo_path = ROOT / logo["source"]
require(logo_path.is_file(), "underside logo source is missing")
require(hashlib.sha256(logo_path.read_bytes()).hexdigest() == logo["sha256"], "underside logo source digest differs")
with Image.open(logo_path) as logo_image:
    require(logo_image.size == (1254, 1254), "underside logo source dimensions differ")
require(2.0 - logo["depth"] >= 1.5, "underside logo leaves insufficient enclosure floor thickness")
require(
    logo["width"] < enclosure["width"] - 2 * enclosure["corner_radius"]
    and logo["center"] == [enclosure["width"] / 2, enclosure["depth"] / 2],
    "underside logo does not fit the enclosure floor",
)

controls = {control["name"]: control for control in LAYOUT["controls"]}
require(len(controls) == len(LAYOUT["controls"]) == 15, "physical control inventory differs")
require(len({control["id"] for control in LAYOUT["controls"]}) == 15, "physical control IDs are not unique")
require(set(control["id"] for control in LAYOUT["controls"]) == {*range(13), 15, 20}, "physical control IDs differ")
for control in LAYOUT["controls"]:
    require(control["center"] == control["pcb_center"], f"control coordinate offset reintroduced: {control['name']}")
require(
    KEYCAP_FIT["stabilizer_spacing_mm"] == controls["microphone"]["stabilizer_spacing"],
    "2u keycap and plate stabilizer spacing differ",
)
require(
    [KEYCAP_FIT["selected_stem"]["cross_mm"], KEYCAP_FIT["selected_stem"]["arm_mm"]]
    in KEYCAP_FIT["coupon_candidates_mm"],
    "selected stem fit is not represented on the coupon",
)
mx_controls = [control for control in LAYOUT["controls"] if control["kind"] in ("mx", "mx-2u")]
require(len(mx_controls) == 12, "expected twelve MX controls")
require(sum(control["kind"] == "mx-2u" for control in mx_controls) == 1, "expected one 2u MX control")

pcb = LAYOUT["pcb"]
pcb_center = [pcb["origin"][axis] + pcb["size"][axis] / 2 for axis in range(3)]
require(all(close(value, 48.0) for value in pcb_center[:2]), "PCB is not centered in enclosure")
require(close(pcb["origin"][0], (enclosure["width"] - pcb["size"][0]) / 2), "PCB side clearance differs")
require(close(pcb["origin"][1], (enclosure["depth"] - pcb["size"][1]) / 2), "PCB front/rear clearance differs")
require(close(pcb["corner_radius"], 8.75), "PCB corner radius differs")

component_envelopes = {item["name"]: item for item in LAYOUT["component_envelopes"]}
expected_envelopes = {
    "PCB": ([48.0, 48.0, 11.7], [91.5, 91.5, 1.6]),
    "E73 module": ([66.25, 85.75, 9.7], [13.0, 18.0, 2.4]),
    "USB-C receptacle": ([48.0, 92.5, 9.2], [9.0, 7.0, 3.4]),
    "power switch": ([8.0, 88.0, 9.9], [7.7, 5.0, 2.0]),
    "bottom reset switch": ([6.0, 31.0, 9.65], [4.7, 4.7, 2.5]),
    "battery connector": ([89.5, 47.5, 8.4], [8.0, 5.0, 5.0]),
    "USB ESD array": ([43.0, 83.0, 10.3], [3.0, 3.0, 1.2]),
    "boost output capacitor": ([89.0, 90.0, 13.3], [3.2, 1.6, 1.6]),
}
for name, (center, size) in expected_envelopes.items():
    require(component_envelopes[name]["center"] == center and component_envelopes[name]["size"] == size, f"component envelope differs: {name}")
require(all(close(component_envelopes["PCB"]["center"][axis], pcb_center[axis]) for axis in range(3)), "PCB envelope center differs")
require(component_envelopes["PCB"]["size"] == pcb["size"], "PCB envelope size differs")
battery_envelope = component_envelopes["battery"]
require(battery_envelope["center"] == LAYOUT["battery"]["cavity_center"], "battery envelope center differs")
require(battery_envelope["size"] == LAYOUT["battery"]["part_size"], "battery envelope size differs")
for process in ("printed", "cnc"):
    process_clearance = enclosure[f"{process}_clearance"]
    cavity_size = [size + 2 * process_clearance for size in LAYOUT["battery"]["part_size"][:2]]
    require(all(cavity > part for cavity, part in zip(cavity_size, LAYOUT["battery"]["part_size"][:2])), f"{process} battery cavity has no insertion clearance")
minimum_gap = LAYOUT["clearance_checks"]["general_printed"]
mx_socket = LAYOUT["mx_socket"]
require(
    mx_socket["body_size"] == [16.05, 5.89]
    and mx_socket["body_offset"] == [0.61, -3.805]
    and close(mx_socket["body_corner_radius"], 1.2)
    and close(mx_socket["height"], 1.8),
    "MX socket envelope differs",
)
module = component_envelopes["E73 module"]
module_rectangle = (*module["center"][:2], *module["size"][:2])
socket_margins = {}
for control in mx_controls:
    rotation = math.radians(-control.get("socket_rotation_deg", 0))
    offset_x, offset_y = mx_socket["body_offset"]
    center_x = control["center"][0] + offset_x * math.cos(rotation) - offset_y * math.sin(rotation)
    center_y = control["center"][1] + offset_x * math.sin(rotation) + offset_y * math.cos(rotation)
    socket_width, socket_depth = mx_socket["body_size"]
    if int(control.get("socket_rotation_deg", 0)) % 180 == 90:
        socket_width, socket_depth = socket_depth, socket_width
    socket_margins[control["name"]] = rectangle_gap(
        module_rectangle,
        (center_x, center_y, socket_width, socket_depth),
    )
module_socket_margin = min(socket_margins.values())
require(module_socket_margin >= 1.0, f"E73-to-MX-socket edge clearance is {module_socket_margin:.3f} mm")
for name, envelope in component_envelopes.items():
    if name not in ("battery", "PCB"):
        require(box_gap(envelope, battery_envelope) >= minimum_gap - 1e-6, f"battery collides with {name}")
battery_width, battery_depth, _ = LAYOUT["battery"]["part_size"]
battery_rail = {
    "center": LAYOUT["battery"]["cavity_center"],
    "size": [
        battery_width + 2 * enclosure["printed_clearance"] + 2.4,
        battery_depth + 2 * enclosure["printed_clearance"] + 2.4,
        1.2,
    ],
}
for x, y in LAYOUT["fasteners"]["centers"]:
    rail_gap = circle_rectangle_gap((x, y), 3.5, (*battery_rail["center"][:2], *battery_rail["size"][:2]))
    require(rail_gap >= minimum_gap, f"battery retention rail collides with M2 boss at {x},{y}")

knob_gap = circle_rectangle_gap(
    tuple(controls["encoder"]["center"]),
    controls["encoder"]["knob_diameter"] / 2,
    (*controls["agent-1"]["center"], *controls["agent-1"]["cap"]),
)
require(knob_gap >= LAYOUT["clearance_checks"]["knob_to_keycap"] - 1e-6, f"knob-to-keycap clearance is {knob_gap:.3f} mm")
joystick_gap = circle_rectangle_gap(
    tuple(controls["joystick"]["center"]),
    controls["joystick"]["cap_diameter"] / 2,
    (*controls["agent-2"]["center"], *controls["agent-2"]["cap"]),
)
require(joystick_gap >= minimum_gap, f"joystick-to-keycap clearance is {joystick_gap:.3f} mm")
require(
    rectangle_gap((*controls["microphone"]["center"], *controls["microphone"]["cap"]), (*controls["command-6"]["center"], *controls["command-6"]["cap"])) >= minimum_gap,
    "2u keycap collides with command-6",
)
require(LAYOUT["clearance_checks"]["joystick_down_travel"] >= 1.2, "joystick down-travel clearance is insufficient")
touch_window = LAYOUT["openings"]["touch_floor_window"]
require(close((touch_window["diameter"] - controls["touch"]["diameter"]) / 2, LAYOUT["clearance_checks"]["touch_to_metal"]), "touch-to-metal clearance differs")
pcb_bottom = pcb["origin"][2]
pcb_top = pcb_bottom + pcb["size"][2]
require(
    close(enclosure["base_height"] - pcb_top, LAYOUT["clearance_checks"]["plate_bottom_to_pcb_top"]),
    "plate-bottom-to-PCB-top gap differs",
)
require(
    close(enclosure["assembled_stack_height"] - pcb_top, LAYOUT["clearance_checks"]["plate_top_to_pcb_top"]),
    "plate-top-to-PCB-top stack differs",
)
battery_top = LAYOUT["battery"]["cavity_center"][2] + LAYOUT["battery"]["part_size"][2] / 2
require(pcb_bottom - battery_top >= minimum_gap, "battery cavity collides with PCB")
screw_engagement = LAYOUT["fasteners"]["screw_length"] - pcb["size"][2]
require(screw_engagement >= LAYOUT["fasteners"]["minimum_engagement"], "M2 screw engagement is insufficient")
require(LAYOUT["fasteners"]["printed_insert_depth"] >= screw_engagement, "printed insert bore is too shallow")
require(LAYOUT["fasteners"]["cnc_tap_depth"] >= screw_engagement, "CNC tap depth is too shallow")
require(LAYOUT["fasteners"]["plate_head_clearance"] >= LAYOUT["fasteners"]["screw_head_diameter"] + 0.4, "plate access hole does not clear M2 head")
require(pcb_top + LAYOUT["fasteners"]["screw_head_height"] < enclosure["base_height"], "M2 screw head reaches plate")
for x, y in LAYOUT["fasteners"]["centers"]:
    require(pcb["origin"][0] < x < pcb["origin"][0] + pcb["size"][0], f"fastener x outside PCB: {x}")
    require(pcb["origin"][1] < y < pcb["origin"][1] + pcb["size"][1], f"fastener y outside PCB: {y}")
    boss_to_touch_window = math.hypot(x - touch_window["center"][0], y - touch_window["center"][1]) - (
        3.2 + touch_window["diameter"] / 2 + enclosure["cnc_clearance"]
    )
    require(boss_to_touch_window >= enclosure["cnc_clearance"], f"M2 boss intersects touch window at {x},{y}")
pcb_source = (ROOT / "hardware/kicad/open-micro.kicad_pcb").read_text()
hole_diameter = pcb["mounting_hole_diameter"]
for index, (x, y) in enumerate(LAYOUT["fasteners"]["centers"], 1):
    position = f'(footprint "MountingHole:MountingHole_{hole_diameter:g}mm_M2" (layer "F.Cu") (at {x:g} {y:g})'
    require(position in pcb_source, f"PCB mounting hole H{index} is absent or misaligned")
    require(
        re.search(
            rf'\(property "Reference" "H{index}".*?\(pad "" np_thru_hole circle .*?'
            rf'\(size {hole_diameter:g} {hole_diameter:g}\) \(drill {hole_diameter:g}\)',
            pcb_source[pcb_source.index(position):],
            re.DOTALL,
        )
        is not None,
        f"PCB mounting hole H{index} diameter differs",
    )

openings = LAYOUT["openings"]
require(openings["usb_c"]["wall"] == "rear" and openings["usb_c"]["center"] == [48.0, 96.0, 9.2], "USB-C opening anchor differs")
require(openings["power_switch"]["wall"] == "left" and openings["power_switch"]["center"][:2] == [0.0, 88.0], "power-switch opening anchor differs")
require(openings["reset_pinhole"]["center"] == [6.0, 31.0, 0.0], "reset-pinhole anchor differs")
antenna = pcb["antenna_keepout"]
rf_window = openings["rf_window"]
require(antenna == {"origin": [54.0, 87.0, 0.0], "size": [24.0, 9.0, 17.5]}, "antenna keepout differs")
require(rf_window["wall"] == "rear" and close(rf_window["center"][1], enclosure["depth"]), "RF window is not on rear wall")
require(close(rf_window["center"][0] - rf_window["size"][0] / 2, antenna["origin"][0]), "RF window left edge differs from antenna keepout")
require(close(rf_window["center"][0] + rf_window["size"][0] / 2, antenna["origin"][0] + antenna["size"][0]), "RF window right edge differs from antenna keepout")
require(close(antenna["origin"][1] + antenna["size"][1], enclosure["depth"]), "antenna keepout does not reach rear wall")
require(close(rf_window["center"][2] + rf_window["size"][1] / 2, enclosure["base_height"]), "RF window does not reach enclosure rim")
require(rf_window["center"][0] + rf_window["size"][0] / 2 <= enclosure["width"] - enclosure["corner_radius"], "RF window enters corner radius")
antenna_box = {
    "center": [antenna["origin"][axis] + antenna["size"][axis] / 2 for axis in range(3)],
    "size": antenna["size"],
}
for name, envelope in component_envelopes.items():
    if name not in {"PCB", "E73 module"}:
        require(not boxes_overlap(antenna_box, envelope), f"antenna keepout intersects {name}")
rf_insert = {
    "center": [rf_window["center"][0], rf_window["center"][1] - rf_window["thickness"] / 2, rf_window["center"][2]],
    "size": [rf_window["size"][0], rf_window["thickness"], rf_window["size"][1]],
}
require(
    close(box_gap(component_envelopes["E73 module"], rf_insert), rf_window["minimum_component_gap"]),
    "rear RF insert clearance from E73 module differs",
)

# Icon provenance and the exact generated artifact inventory.
lock = json.loads((ROOT / "mechanical/keycaps/icons/icons.lock.json").read_text())
icon_names = [item["name"] for item in lock["icons"]]
require(len(icon_names) == len(set(icon_names)) == 32, "expected 32 unique Lucide icons")
require(lock["project"] == "Lucide" and len(lock["commit"]) == 40, "Lucide attribution or pin differs")
license_path = ROOT / "mechanical/keycaps/icons/LICENSE-ISC.txt"
require(hashlib.sha256(license_path.read_bytes()).hexdigest() == lock["license_sha256"], "Lucide license digest differs")
source_names = {path.stem for path in (ROOT / "mechanical/keycaps/icons/src").glob("*.svg")}
require(source_names == set(icon_names), "pinned Lucide source inventory differs")
for item in lock["icons"]:
    source = ROOT / "mechanical/keycaps/icons/src" / f"{item['name']}.svg"
    require(hashlib.sha256(source.read_bytes()).hexdigest() == item["sha256"], f"Lucide source digest differs: {item['name']}")
    require(item["source"].endswith(f"/{lock['commit']}/icons/{item['source_name']}.svg"), f"Lucide source URL differs: {item['name']}")

expected = expected_artifacts(icon_names)
actual = {path.relative_to(OUTPUT).as_posix() for path in OUTPUT.rglob("*") if path.is_file()}
root_manifest = OUTPUT / "manifest.json"
if root_manifest.is_file():
    release_manifest = json.loads(root_manifest.read_text())
    records = release_manifest["files"]
    require(release_manifest["format"] == "open-micro-mechanical-release-v1", "mechanical manifest format differs")
    require({record["path"] for record in records} == expected - {"keycaps/manifest.json"}, "mechanical manifest inventory differs")
    for record in records:
        path = OUTPUT / record["path"]
        require(record["bytes"] == path.stat().st_size, f"mechanical manifest size differs: {record['path']}")
        require(record["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest(), f"mechanical manifest digest differs: {record['path']}")
    expected.add("manifest.json")
require(actual == expected, f"mechanical artifact inventory differs; missing={sorted(expected - actual)}, extra={sorted(actual - expected)}")
require(all((OUTPUT / relative).stat().st_size > 0 for relative in expected), "mechanical artifact is empty")
counts = Counter(Path(relative).suffix for relative in expected)
required_counts = {".step": 82, ".stl": 77, ".3mf": 43, ".glb": 1, ".svg": 39, ".png": 8, ".dxf": 1, ".pdf": 1, ".json": 3 + int(root_manifest.is_file())}
require(counts == required_counts, f"mechanical artifact counts differ: {dict(sorted(counts.items()))}")
assembly_spec = json.loads((OUTPUT / "assembly/full-assembly-spec.json").read_text())
require(assembly_spec["format"] == "open-micro-full-assembly-v2", "full assembly specification format differs")
require(assembly_spec["validation"]["passed"], "full assembly fit validation failed")
require(assembly_spec["counts"] == {"fasteners": 4, "feet": 4, "mx_switches": 12, "parts": 139, "rgb_leds": 13}, "full assembly part inventory differs")
require(assembly_spec["validation"]["prohibited_collision_pairs"] == [], "full assembly contains prohibited solid intersections")
require(assembly_spec["validation"]["mounting_path_failures"] == [], "full assembly mounting paths do not align")
require(assembly_spec["validation"]["mounting_hole_axis_max_offset_mm"] == 0.0, "full assembly mounting axes differ")
require(close(assembly_spec["validation"]["plate_bottom_to_pcb_top_gap_mm"], LAYOUT["clearance_checks"]["plate_bottom_to_pcb_top"]), "full assembly plate-bottom gap differs")
require(close(assembly_spec["validation"]["plate_top_to_pcb_top_mm"], LAYOUT["clearance_checks"]["plate_top_to_pcb_top"]), "full assembly plate stack differs")
require(assembly_spec["validation"]["boost_output_capacitor_to_plate_gap_mm"] >= LAYOUT["clearance_checks"]["general_cnc"], "front-side boost capacitor touches plate")
require(assembly_spec["validation"]["minimum_socket_to_led_clearance_mm"] >= LAYOUT["clearance_checks"]["general_printed"], "hot-swap socket clearance to RGB LED differs")
require(assembly_spec["validation"]["joystick_down_clearance_mm"] >= LAYOUT["clearance_checks"]["joystick_down_travel"], "full assembly joystick travel clearance differs")
require(assembly_spec["validation"]["screw_thread_engagement_mm"] >= LAYOUT["fasteners"]["minimum_engagement"], "full assembly screw engagement differs")
logo_validation = assembly_spec["validation"]["underside_logo"]
require(
    logo_validation == {
        "center_mm": logo["center"],
        "width_mm": logo["width"],
        "depth_mm": logo["depth"],
        "source_sha256": logo["sha256"],
        "traced_component_count": 4,
        "engraved_area_mm2": 582.339,
        "residual_floor_thickness_mm": 1.55,
    },
    "full assembly underside logo engraving differs",
)
require((OUTPUT / "assembly/full-assembly.glb").read_bytes()[:4] == b"glTF", "full assembly GLB is invalid")
require((OUTPUT / "assembly/full-assembly.step").read_text(errors="strict").startswith("ISO-10303-21;"), "full assembly STEP is invalid")

manifest = json.loads((OUTPUT / "keycaps/manifest.json").read_text())
require([item["name"] for item in manifest["icons"]] == icon_names, "generated icon inventory differs")
require(manifest["minimum_normalized_stroke_mm"] >= lock["minimum_normalized_stroke_mm"], "legend stroke is below printable minimum")
require(
    manifest["stem_cross_mm"] == KEYCAP_FIT["selected_stem"]["cross_mm"]
    and manifest["stem_arm_mm"] == KEYCAP_FIT["selected_stem"]["arm_mm"],
    "selected Cherry MX stem fit differs from mechanical/keycaps/fit.json",
)
require(manifest["fit_coupon_crosses_mm"] == KEYCAP_FIT["coupon_candidates_mm"], "stem-fit coupon inventory differs")
require(manifest["fit_configuration"] == "mechanical/keycaps/fit.json", "stem-fit configuration source differs")
require(manifest["stabilizer_spacing_mm"] == KEYCAP_FIT["stabilizer_spacing_mm"], "2u stabilizer spacing differs")
require(
    manifest["microphone_2u"]
    == {
        "artifact": "keycaps/two-color/microphone-2u.3mf",
        "units": 2.0,
        "legend": "mic",
        "objects": ["microphone-2u-body", "microphone-2u-legend"],
        "stabilizer_spacing_mm": KEYCAP_FIT["stabilizer_spacing_mm"],
    },
    "two-color 2u microphone keycap metadata differs",
)
require(
    manifest["first_keycap_order"]
    == {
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
    "first keycap order does not include the fit coupon and two-color 2u trial",
)


meshes: dict[str, trimesh.Trimesh] = {}
for relative in sorted(path for path in expected if path.endswith(".stl")):
    meshes[relative] = verify_mesh(OUTPUT / relative)
for relative in sorted(path for path in expected if path.endswith(".3mf")):
    object_count = 139 if relative == "assembly/full-assembly.3mf" else 2 if relative.startswith("keycaps/two-color/") else 1
    verify_3mf(OUTPUT / relative, object_count)
for relative in sorted(path for path in expected if path.endswith(".step")):
    path = OUTPUT / relative
    require(path.stat().st_size > 1024 and "2026-07-15T00:00:00" in path.read_text(errors="strict")[:1000], f"STEP normalization differs: {path}")

require_extents(meshes["print/printed-bottom.stl"], (96.0, 96.0, 16.0), "printed enclosure")
require_extents(meshes["plate/frosted-pc-plate.stl"], (96.0, 96.0, 1.5), "switch plate")
require_extents(meshes["print/encoder-knob.stl"], (18.5, 18.5, 12.0), "encoder knob")
require_extents(meshes["print/joystick-cap.stl"], (15.0, 15.0, 9.5), "joystick cap")
require_extents(meshes["print/touch-puck.stl"], (14.0, 14.0, 2.0), "touch puck")
require_extents(meshes["print/rf-window.stl"], (24.0, rf_window["thickness"], 14.0), "RF window")
require_extents(meshes["print/touch-floor-window.stl"], (24.0, 24.0, 2.0), "touch floor window")
require_extents(meshes["keycaps/blank-1u.stl"], (18.0, 18.0, 8.2), "blank 1u keycap")
require_extents(meshes["keycaps/blank-2u.stl"], (37.0, 18.0, 8.2), "blank 2u keycap")
require_extents(meshes["keycaps/raised/microphone-2u.stl"], (37.0, 18.0, 8.32), "raised 2u microphone keycap")
require_extents(meshes["keycaps/engraved/microphone-2u.stl"], (37.0, 18.0, 8.2), "engraved 2u microphone keycap")
floor_loops = section_loops(meshes["print/printed-bottom.stl"], 1.0, "printed enclosure floor")
require(len(floor_loops) == 3, f"printed enclosure floor loop count differs: {len(floor_loops)}")
require_section_opening(
    floor_loops,
    tuple(touch_window["center"][:2]),
    (touch_window["diameter"] + 2 * enclosure["printed_clearance"],) * 2,
    "printed touch-floor clearance",
)
reset = openings["reset_pinhole"]
require_section_opening(
    floor_loops,
    tuple(reset["center"][:2]),
    (reset["diameter"] + 2 * enclosure["printed_clearance"],) * 2,
    "printed reset-pinhole clearance",
)


plate_loops = section_loops(meshes["plate/frosted-pc-plate.stl"], enclosure["plate_thickness"] / 2, "plate")
require(len(plate_loops) == 22, f"plate section loop count differs: {len(plate_loops)}")
for control in mx_controls:
    require_section_opening(plate_loops, tuple(control["center"]), (14.0, 14.0), control["name"])
    if control["kind"] == "mx-2u":
        half_spacing = control["stabilizer_spacing"] / 2
        for direction in (-1, 1):
            require_section_opening(plate_loops, (control["center"][0] + direction * half_spacing, control["center"][1]), (7.0, 14.0), f"{control['name']} stabilizer")
require_section_opening(plate_loops, tuple(controls["touch"]["center"]), (14.3, 14.3), "touch")
require_section_opening(plate_loops, tuple(controls["encoder"]["center"]), (14.0, 14.0), "encoder")
require_section_opening(plate_loops, tuple(controls["joystick"]["center"]), (9.0, 9.0), "joystick")
for index, center in enumerate(LAYOUT["fasteners"]["centers"], 1):
    require_section_opening(plate_loops, tuple(center), (LAYOUT["fasteners"]["plate_head_clearance"],) * 2, f"M2 head access H{index}")

coupon_cross_loops = section_loops(meshes["keycaps/fit-coupon.stl"], 4.0, "fit coupon stems")
require(len(coupon_cross_loops) == 10, f"fit-coupon stem section loop count differs: {len(coupon_cross_loops)}")
for index, dimensions in enumerate(manifest["fit_coupon_crosses_mm"]):
    require_section_opening(coupon_cross_loops, (-28.0 + index * 14.0, 0.0), (dimensions[0], dimensions[0]), f"fit-coupon cross {index + 1}")
coupon_base_loops = section_loops(meshes["keycaps/fit-coupon.stl"], 1.0, "fit coupon base")
require(len(coupon_base_loops) == 5, f"fit-coupon base section loop count differs: {len(coupon_base_loops)}")
for index, gap in enumerate(KEYCAP_FIT["clearance_slots_mm"]):
    require_section_opening(coupon_base_loops, (-22.5 + index * 15.0, 9.5), (gap, 5.0), f"fit-coupon clearance slot {index + 1}")

for relative in sorted(path for path in expected if path.endswith(".svg")):
    root = ET.fromstring((OUTPUT / relative).read_bytes())
    require(root.tag.endswith("svg") and any(node.tag.endswith("path") for node in root.iter()), f"SVG geometry is empty: {relative}")
for relative in sorted(path for path in expected if path.endswith(".png")):
    image = Image.open(OUTPUT / relative).convert("L")
    require(image.width >= 1000 and ImageStat.Stat(image).extrema[0][0] < 240, f"render is blank or undersized: {relative}")
require((OUTPUT / "plate/frosted-pc-plate.dxf").stat().st_size > 4096 and "SECTION" in (OUTPUT / "plate/frosted-pc-plate.dxf").read_text(errors="strict")[:1000], "plate DXF is empty")
require((OUTPUT / "drawings/enclosure-dimensions.pdf").read_bytes().startswith(b"%PDF-"), "dimensioned PDF is invalid")

print(
    "mechanical source, fit, keepout, mesh, 3MF, render, and inventory checks: ok "
    f"({len(expected)} files; 32 icons; {counts['.step']} STEP; {counts['.stl']} STL; "
    f"{counts['.3mf']} 3MF; {counts['.dxf']} DXF; {counts['.svg']} SVG; {counts['.png']} PNG)"
    f"; E73/socket margin {module_socket_margin:.3f} mm"
)

#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""Build, validate, and render the complete two-board Open Micro assembly."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import struct
from typing import Iterable

import cadquery as cq

from common import LAYOUT, export_3mf, export_step, rounded_box
from open_micro import aluminum_bottom, encoder_knob, frosted_side_wall, sister_pcb, top_control_pcb

BOARDS = LAYOUT["boards"]
ENCLOSURE = LAYOUT["enclosure"]
TOP_Z = BOARDS["top"]["origin"][2] + BOARDS["top"]["size"][2]
SISTER_TOP_Z = BOARDS["sister"]["origin"][2] + BOARDS["sister"]["size"][2]
KEYCAP_BOTTOM_Z = TOP_Z + 7.0
KEYCAP_HEIGHT = LAYOUT["keycap_envelopes"]["height"]
ENCODER_KNOB_BOTTOM_Z = TOP_Z + 6.5


@dataclass(frozen=True)
class Finish:
    color: str
    material: str
    opacity: float = 1.0
    roughness: float = 0.65
    metallic: float = 0.0
    emissive: bool = False


@dataclass(frozen=True)
class Part:
    name: str
    group: str
    finish: Finish
    shape: cq.Shape


FINISHES = {
    "aluminum": Finish("#34383C", "120-grit bead-blasted dark-clear-anodized 6061-T6", roughness=0.42, metallic=0.92),
    "frosted_pc": Finish("#D6DDE0", "neutral uniformly frosted polycarbonate", opacity=0.48, roughness=0.78),
    "pcb": Finish("#111315", "matte-black four-layer ENIG FR-4", roughness=0.9),
    "pbt": Finish("#181A1D", "matte dark PBT vendor keycap", roughness=0.88),
    "copper": Finish("#C79642", "ENIG-plated copper", roughness=0.28, metallic=0.88),
    "steel": Finish("#737980", "black-oxide steel", roughness=0.38, metallic=0.82),
    "black": Finish("#202327", "black engineering polymer", roughness=0.82),
    "dark": Finish("#30343A", "dark gray engineering polymer", roughness=0.72),
    "battery": Finish("#343A3D", "protected 503040 lithium-polymer pouch", roughness=0.74),
    "silver": Finish("#B9C0C6", "tin-plated copper alloy", roughness=0.32, metallic=0.9),
    "gold": Finish("#D4A632", "gold-plated board-to-board contacts", roughness=0.22, metallic=0.9),
    "led": Finish("#63E9FF", "SK6812 Mini-E optical lens", opacity=0.82, roughness=0.24, emissive=True),
    "blue": Finish("#1E4D72", "shielded radio module", roughness=0.55),
    "white": Finish("#E7E4DC", "ceramic or molded package", roughness=0.65),
    "rubber": Finish("#202225", "self-adhesive silicone rubber", roughness=0.96),
}


def as_shape(value: cq.Workplane | cq.Shape) -> cq.Shape:
    return value.val() if isinstance(value, cq.Workplane) else value


def translated_box(size: tuple[float, float, float] | list[float], center: tuple[float, float, float] | list[float]) -> cq.Shape:
    sx, sy, sz = size
    x, y, z = center
    return as_shape(cq.Workplane("XY").box(sx, sy, sz).translate((x, y, z)))


def rounded_part(size: tuple[float, float, float] | list[float], center: tuple[float, float, float] | list[float], radius: float) -> cq.Shape:
    sx, sy, sz = size
    x, y, z = center
    return as_shape(rounded_box(sx, sy, sz, radius).translate((x, y, z - sz / 2.0)))


def cylinder(diameter: float, height: float, center: tuple[float, float, float]) -> cq.Shape:
    x, y, z = center
    return as_shape(cq.Workplane("XY").circle(diameter / 2.0).extrude(height).translate((x, y, z - height / 2.0)))


def envelope(name: str) -> dict[str, object]:
    return next(item for item in LAYOUT["component_envelopes"] if item["name"] == name)


def add(parts: list[Part], name: str, group: str, finish: str, shape: cq.Workplane | cq.Shape) -> None:
    parts.append(Part(name, group, FINISHES[finish], as_shape(shape)))


def mx_socket(control: dict[str, object]) -> cq.Shape:
    x, y = control["center"]
    rotation = float(control.get("socket_rotation_deg", 0.0))
    sx, sy = LAYOUT["mx_socket"]["body_size"]
    offset_x, offset_y = LAYOUT["mx_socket"]["body_offset"]
    height = LAYOUT["mx_socket"]["height"]
    result = rounded_box(sx, sy, height, LAYOUT["mx_socket"]["body_corner_radius"]).translate((offset_x, offset_y, 0.0))
    result = result.rotate((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), -rotation)
    return as_shape(result.translate((x, y, BOARDS["top"]["origin"][2] - height)))


def mx_switch(control: dict[str, object]) -> list[tuple[str, str, cq.Shape]]:
    x, y = control["center"]
    body = rounded_part((13.8, 13.8, 5.0), (x, y, TOP_Z + 2.5), 0.8)
    stem = as_shape(
        cq.Workplane("XY")
        .rect(4.0, 1.15)
        .extrude(3.0)
        .union(cq.Workplane("XY").rect(1.15, 4.0).extrude(3.0))
        .translate((x, y, TOP_Z + 5.0))
    )
    return [("housing", "dark", body), ("stem", "black", stem)]


def supplier_keycap(control: dict[str, object]) -> cq.Shape:
    width, depth = control["cap"]
    x, y = control["center"]
    lower = rounded_box(width, depth, KEYCAP_HEIGHT * 0.55, 1.8)
    upper = rounded_box(width - 1.2, depth - 1.2, KEYCAP_HEIGHT * 0.45, 1.6).translate((0.0, 0.0, KEYCAP_HEIGHT * 0.55))
    return as_shape(lower.union(upper).translate((x, y, KEYCAP_BOTTOM_Z)))


def encoder_model() -> list[tuple[str, str, cq.Shape]]:
    control = next(item for item in LAYOUT["controls"] if item["kind"] == "encoder")
    x, y = control["center"]
    body_height = 6.5
    body = rounded_part((12.0, 13.4, body_height), (x, y, TOP_Z + body_height / 2.0), 0.8)
    bushing = as_shape(cq.Workplane("XY").circle(3.5).circle(3.1).extrude(4.0).translate((x, y, TOP_Z + body_height)))
    shaft = cq.Workplane("XY").circle(3.0).extrude(12.0)
    shaft = shaft.cut(cq.Workplane("XY").box(8.0, 2.0, 12.2, centered=(True, True, False)).translate((0.0, 3.25, -0.1)))
    shaft_shape = as_shape(shaft.translate((x, y, TOP_Z + body_height)))
    knob = as_shape(encoder_knob().translate((x, y, ENCODER_KNOB_BOTTOM_Z)))
    return [("body", "silver", body), ("bushing", "steel", bushing), ("shaft", "steel", shaft_shape), ("knob", "aluminum", knob)]


def stabilizer_parts() -> list[tuple[str, str, cq.Shape]]:
    control = next(item for item in LAYOUT["controls"] if item["kind"] == "mx-2u")
    x, y = control["center"]
    spacing = control["stabilizer_spacing"] / 2.0
    parts: list[tuple[str, str, cq.Shape]] = []
    for side, sx in (("left", x - spacing), ("right", x + spacing)):
        housing = rounded_part((6.6, 12.3, 4.0), (sx, y, TOP_Z + 2.0), 0.6)
        stem = as_shape(
            cq.Workplane("XY")
            .rect(3.95, 1.15)
            .extrude(3.0)
            .union(cq.Workplane("XY").rect(1.15, 3.95).extrude(3.0))
            .translate((sx, y, TOP_Z + 4.0))
        )
        parts.extend(((f"housing-{side}", "black", housing), (f"stem-{side}", "black", stem)))
    return parts


def fastener(x: float, y: float) -> cq.Shape:
    screw_length = LAYOUT["fasteners"]["screw_length"]
    head_height = LAYOUT["fasteners"]["screw_head_height"]
    shank = cq.Workplane("XY").circle(1.0).extrude(screw_length).translate((x, y, TOP_Z - screw_length))
    head = cq.Workplane("XY").circle(LAYOUT["fasteners"]["screw_head_diameter"] / 2.0).extrude(head_height).translate((x, y, TOP_Z))
    socket = cq.Workplane("XY").polygon(6, 0.8).extrude(0.7).translate((x, y, TOP_Z + head_height - 0.7))
    return as_shape(shank.union(head.cut(socket)))


def full_assembly() -> list[Part]:
    parts: list[Part] = []
    add(parts, "aluminum-bottom", "enclosure", "aluminum", aluminum_bottom())
    add(parts, "frosted-side-wall", "enclosure", "frosted_pc", frosted_side_wall())
    add(parts, "sister-pcb", "electronics", "pcb", sister_pcb())
    add(parts, "top-control-pcb", "electronics", "pcb", top_control_pcb())

    battery = LAYOUT["battery"]
    add(parts, "battery", "electronics", "battery", rounded_part(battery["part_size"], battery["center"], 2.0))

    ignored_envelopes = {"top control PCB", "sister PCB", "board interconnect", "encoder body and travel", "battery"}
    finish_by_envelope = {
        "E73 module": "blue",
        "USB-C receptacle": "silver",
        "power switch": "black",
        "bottom reset switch": "black",
        "USB ESD array": "black",
        "battery connector": "white",
        "boost output capacitor": "white",
    }
    for item in LAYOUT["component_envelopes"]:
        if item["name"] in ignored_envelopes:
            continue
        name = item["name"].lower().replace(" ", "-")
        add(parts, name, "sister-components", finish_by_envelope[item["name"]], rounded_part(item["size"], item["center"], min(item["size"]) * 0.12))

    connector = envelope("board interconnect")
    cx, cy, _ = connector["center"]
    cw, cd, _ = connector["size"]
    add(parts, "df40-sister-header", "sister-components", "gold", rounded_part((cw, cd, 2.0), (cx, cy, SISTER_TOP_Z + 1.0), 0.4))
    add(parts, "df40-top-receptacle", "top-components", "black", rounded_part((cw, cd, 2.0), (cx, cy, BOARDS["top"]["origin"][2] - 1.0), 0.4))

    mx_controls = [item for item in LAYOUT["controls"] if item["kind"] in ("mx", "mx-2u")]
    for index, control in enumerate(mx_controls, start=1):
        add(parts, f"hot-swap-socket-{index:02d}", "top-components", "black", mx_socket(control))
        for suffix, finish, shape in mx_switch(control):
            add(parts, f"mx-switch-{index:02d}-{suffix}", "controls", finish, shape)
        add(parts, f"vendor-keycap-{index:02d}", "keycaps", "pbt", supplier_keycap(control))

    for index, (x, y) in enumerate(LAYOUT["rgb_led_centers"], start=1):
        add(parts, f"reverse-rgb-emitter-{index:02d}", "top-components", "led", rounded_part((3.5, 3.0, 1.2), (x, y, 15.4), 0.3))

    for item in LAYOUT["side_emitters"]:
        x, y, _ = item["center"]
        add(parts, f"side-rgb-emitter-{item['reference'].lower()}", "sister-components", "led", rounded_part((3.4, 3.0, 1.4), (x, y, SISTER_TOP_Z + 0.7), 0.3))

    for suffix, finish, shape in encoder_model():
        add(parts, f"encoder-{suffix}", "controls", finish, shape)
    for suffix, finish, shape in stabilizer_parts():
        add(parts, f"stabilizer-{suffix}", "controls", finish, shape)

    touch = next(item for item in LAYOUT["controls"] if item["kind"] == "capacitive")
    tx, ty = touch["center"]
    add(parts, "touch-electrode", "top-components", "copper", cylinder(touch["diameter"], 0.08, (tx, ty, TOP_Z + 0.04)))

    for index, (x, y) in enumerate(LAYOUT["fasteners"]["centers"], start=1):
        add(parts, f"m2-fastener-{index}", "fasteners", "steel", fastener(x, y))
    for index, (x, y) in enumerate(LAYOUT["feet"]["centers"], start=1):
        add(parts, f"rubber-foot-{index}", "enclosure", "rubber", cylinder(LAYOUT["feet"]["diameter"], LAYOUT["feet"]["height"], (x, y, -LAYOUT["feet"]["height"] / 2.0)))
    return parts


def color(value: str, opacity: float) -> cq.Color:
    value = value.removeprefix("#")
    return cq.Color(int(value[0:2], 16) / 255.0, int(value[2:4], 16) / 255.0, int(value[4:6], 16) / 255.0, opacity)


def cadquery_assembly(parts: Iterable[Part]) -> cq.Assembly:
    assembly = cq.Assembly(name="Open Micro two-board full assembly")
    for part in parts:
        assembly.add(part.shape, name=part.name, color=color(part.finish.color, part.finish.opacity))
    return assembly


def apply_glb_finishes(path: Path, parts: Iterable[Part]) -> None:
    """Restore PBR properties that CadQuery's GLB exporter omits."""
    raw = path.read_bytes()
    magic, version, declared_length = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF" or version != 2 or declared_length != len(raw):
        raise RuntimeError(f"invalid GLB header: {path}")

    chunks: list[tuple[int, bytes]] = []
    offset = 12
    while offset < len(raw):
        chunk_length, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        chunks.append((chunk_type, raw[offset:offset + chunk_length]))
        offset += chunk_length
    json_indexes = [index for index, (chunk_type, _) in enumerate(chunks) if chunk_type == 0x4E4F534A]
    if len(json_indexes) != 1:
        raise RuntimeError(f"GLB must contain exactly one JSON chunk: {path}")

    json_index = json_indexes[0]
    document = json.loads(chunks[json_index][1].decode("utf-8").rstrip("\x00 "))
    parts_by_name = {part.name: part for part in parts}
    material_finishes: dict[int, Finish] = {}
    for node in document.get("nodes", []):
        part = parts_by_name.get(node.get("name"))
        mesh_index = node.get("mesh")
        if part is None or mesh_index is None:
            continue
        for primitive in document["meshes"][mesh_index].get("primitives", []):
            material_index = primitive.get("material")
            if material_index is None:
                continue
            previous = material_finishes.setdefault(material_index, part.finish)
            if previous != part.finish:
                raise RuntimeError(f"GLB material {material_index} is shared by incompatible finishes")

    finish_names = {finish: name for name, finish in FINISHES.items()}
    for material_index, finish in material_finishes.items():
        material = document["materials"][material_index]
        material["name"] = finish_names[finish]
        pbr = material.setdefault("pbrMetallicRoughness", {})
        pbr["metallicFactor"] = finish.metallic
        pbr["roughnessFactor"] = finish.roughness
        base_color = pbr.setdefault("baseColorFactor", [1.0, 1.0, 1.0, finish.opacity])
        base_color[3] = finish.opacity
        if finish.opacity < 1.0:
            material["alphaMode"] = "BLEND"
            material["doubleSided"] = True
        else:
            material.pop("alphaMode", None)
            material.pop("doubleSided", None)
        if finish.emissive:
            material["emissiveFactor"] = base_color[:3]
        else:
            material.pop("emissiveFactor", None)

    encoded = json.dumps(document, separators=(",", ":"), sort_keys=True).encode("utf-8")
    encoded += b" " * (-len(encoded) % 4)
    chunks[json_index] = (0x4E4F534A, encoded)
    payload = b"".join(struct.pack("<II", len(chunk), chunk_type) + chunk for chunk_type, chunk in chunks)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(payload)) + payload)


def bounding_boxes_overlap(first: cq.BoundBox, second: cq.BoundBox) -> bool:
    return (
        min(first.xmax, second.xmax) - max(first.xmin, second.xmin) > 1e-6
        and min(first.ymax, second.ymax) - max(first.ymin, second.ymin) > 1e-6
        and min(first.zmax, second.zmax) - max(first.zmin, second.zmin) > 1e-6
    )


def expected_mating_reason(first: Part, second: Part) -> str | None:
    pair = {first.name, second.name}
    if "aluminum-bottom" in pair and any(name.startswith("m2-fastener-") for name in pair):
        return "M2 shank engages the tapped aluminum boss"
    if "top-control-pcb" in pair and ({first.group, second.group} & {"top-components", "controls"}):
        return "component is mounted to the top control PCB"
    if "sister-pcb" in pair and ({first.group, second.group} & {"sister-components"}):
        return "component is mounted to the sister PCB"
    if any(name.startswith("vendor-keycap-") for name in pair) and any("stem" in name for name in pair):
        return "MX stem engages the vendor keycap socket"
    if pair == {"encoder-knob", "encoder-shaft"}:
        return "encoder shaft engages the knob socket"
    if pair == {"df40-sister-header", "df40-top-receptacle"}:
        return "mated board-to-board connector engagement"
    return None


def validate(parts: list[Part]) -> dict[str, object]:
    names = [part.name for part in parts]
    if len(names) != len(set(names)):
        raise RuntimeError("full assembly contains duplicate part names")
    by_name = {part.name: part for part in parts}
    required = {"aluminum-bottom", "frosted-side-wall", "sister-pcb", "top-control-pcb", "battery", "encoder-knob", "touch-electrode"}
    missing = required - by_name.keys()
    if missing:
        raise RuntimeError(f"full assembly is missing required parts: {sorted(missing)}")

    expected_collisions: list[dict[str, object]] = []
    prohibited_collisions: list[dict[str, object]] = []
    for index, first in enumerate(parts):
        first_bounds = first.shape.BoundingBox()
        for second in parts[index + 1 :]:
            if not bounding_boxes_overlap(first_bounds, second.shape.BoundingBox()):
                continue
            volume = first.shape.intersect(second.shape).Volume()
            if volume <= 1e-4:
                continue
            record: dict[str, object] = {"parts": [first.name, second.name], "volume_mm3": round(volume, 6)}
            reason = expected_mating_reason(first, second)
            if reason is None:
                prohibited_collisions.append(record)
            else:
                record["reason"] = reason
                expected_collisions.append(record)

    wall = by_name["frosted-side-wall"].shape
    top = by_name["top-control-pcb"].shape
    sister = by_name["sister-pcb"].shape
    bottom = by_name["aluminum-bottom"].shape
    battery = by_name["battery"].shape
    side_emitters = [part for part in parts if part.name.startswith("side-rgb-emitter-")]
    sister_components = [part for part in parts if part.group == "sister-components" and not part.name.startswith("df40-")]
    keycaps = [part for part in parts if part.name.startswith("vendor-keycap-")]
    screws = [part for part in parts if part.group == "fasteners"]

    battery_to_sister = battery.distance(sister)
    sister_component_to_top = min(part.shape.distance(top) for part in sister_components)
    side_emitter_to_wall = min(part.shape.distance(wall) for part in side_emitters)
    encoder_to_keycap = min(by_name["encoder-knob"].shape.distance(part.shape) for part in keycaps)
    touch = next(item for item in LAYOUT["controls"] if item["kind"] == "capacitive")
    exclusion = LAYOUT["openings"]["touch_metal_exclusion"]
    touch_to_metal = exclusion["diameter"] / 2.0 - touch["diameter"] / 2.0
    antenna = LAYOUT["antenna_keepout"]
    antenna_probe = translated_box(antenna["size"], [antenna["origin"][i] + antenna["size"][i] / 2.0 for i in range(3)])
    antenna_metal_overlaps = {
        part.name: round(part.shape.intersect(antenna_probe).Volume(), 6)
        for part in [by_name["aluminum-bottom"], *screws]
        if part.shape.intersect(antenna_probe).Volume() > 1e-4
    }
    screw_engagement = LAYOUT["fasteners"]["screw_length"] - BOARDS["top"]["size"][2]
    screw_head_board_overlaps = [
        screw.name for screw in screws if screw.shape.intersect(top).Volume() > 1e-4
    ]
    wall_board_overlaps = {
        board_name: round(wall.intersect(by_name[board_name].shape).Volume(), 6)
        for board_name in ("top-control-pcb", "sister-pcb")
        if wall.intersect(by_name[board_name].shape).Volume() > 1e-4
    }
    registration_overlap = bottom.intersect(wall).Volume()
    compound_bounds = cq.Compound.makeCompound([part.shape for part in parts]).BoundingBox()

    checks = {
        "raw_collision_pair_count": len(expected_collisions) + len(prohibited_collisions),
        "expected_mating_collision_pairs": expected_collisions,
        "prohibited_collision_pairs": prohibited_collisions,
        "wall_board_overlaps": wall_board_overlaps,
        "registration_overlap_mm3": round(registration_overlap, 6),
        "battery_to_sister_pcb_clearance_mm": round(battery_to_sister, 3),
        "minimum_sister_component_to_top_pcb_clearance_mm": round(sister_component_to_top, 3),
        "minimum_side_emitter_to_wall_clearance_mm": round(side_emitter_to_wall, 3),
        "encoder_knob_to_keycap_clearance_mm": round(encoder_to_keycap, 3),
        "touch_electrode_to_metal_radial_clearance_mm": round(touch_to_metal, 3),
        "antenna_keepout_metal_overlaps": antenna_metal_overlaps,
        "screw_thread_engagement_mm": round(screw_engagement, 3),
        "screw_head_pcb_overlaps": screw_head_board_overlaps,
        "wall_registration": {
            "lower_lip_height_mm": ENCLOSURE["parts"]["side_wall"]["lower_lip_height"],
            "upper_lip_height_mm": ENCLOSURE["parts"]["side_wall"]["upper_lip_height"],
            "radial_clearance_mm": ENCLOSURE["parts"]["bottom"]["registration_radial_clearance"],
        },
        "counts": {
            "physical_rgb_emitters": len([part for part in parts if "rgb-emitter-" in part.name]),
            "reverse_rgb_emitters": len([part for part in parts if part.name.startswith("reverse-rgb-emitter-")]),
            "side_rgb_emitters": len(side_emitters),
            "vendor_keycaps": len(keycaps),
            "one_u_keycaps": sum(1 for control in LAYOUT["controls"] if control["kind"] == "mx"),
            "two_u_keycaps": sum(1 for control in LAYOUT["controls"] if control["kind"] == "mx-2u"),
            "fasteners": len(screws),
        },
        "overall_bounds_mm": {
            "minimum": [round(compound_bounds.xmin, 3), round(compound_bounds.ymin, 3), round(compound_bounds.zmin, 3)],
            "maximum": [round(compound_bounds.xmax, 3), round(compound_bounds.ymax, 3), round(compound_bounds.zmax, 3)],
        },
    }

    failures: list[str] = []
    if prohibited_collisions:
        failures.append(f"prohibited solid intersections: {prohibited_collisions}")
    if wall_board_overlaps or registration_overlap > 1e-4:
        failures.append("wall registration intersects a board or the aluminum pocket")
    if battery_to_sister + 1e-6 < LAYOUT["clearance_checks"]["battery_to_sister_pcb"]:
        failures.append(f"battery-to-sister clearance is {battery_to_sister:.3f} mm")
    if sister_component_to_top + 1e-6 < LAYOUT["clearance_checks"]["sister_component_to_top_pcb"]:
        failures.append(f"sister-component-to-top clearance is {sister_component_to_top:.3f} mm")
    if side_emitter_to_wall + 1e-6 < LAYOUT["clearance_checks"]["side_emitter_to_wall"]:
        failures.append(f"side-emitter-to-wall clearance is {side_emitter_to_wall:.3f} mm")
    if encoder_to_keycap + 1e-6 < LAYOUT["clearance_checks"]["knob_to_keycap"]:
        failures.append(f"encoder-to-keycap clearance is {encoder_to_keycap:.3f} mm")
    if touch_to_metal + 1e-6 < LAYOUT["clearance_checks"]["touch_to_metal"]:
        failures.append(f"touch-to-metal radial clearance is {touch_to_metal:.3f} mm")
    if antenna_metal_overlaps:
        failures.append(f"metal enters antenna keepout: {antenna_metal_overlaps}")
    if screw_engagement + 1e-6 < LAYOUT["fasteners"]["minimum_engagement"]:
        failures.append(f"M2 thread engagement is {screw_engagement:.3f} mm")
    if screw_head_board_overlaps:
        failures.append(f"screw heads are coincident with PCB solids: {screw_head_board_overlaps}")
    counts = checks["counts"]
    expected_counts = {"physical_rgb_emitters": 21, "reverse_rgb_emitters": 13, "side_rgb_emitters": 8, "vendor_keycaps": 12, "one_u_keycaps": 11, "two_u_keycaps": 1, "fasteners": 4}
    for name, expected in expected_counts.items():
        if counts[name] != expected:
            failures.append(f"{name} count is {counts[name]}, expected {expected}")
    if abs(compound_bounds.xlen - ENCLOSURE["width"]) > 0.02 or abs(compound_bounds.ylen - ENCLOSURE["depth"]) > 0.02:
        failures.append("full assembly XY envelope differs from 96 × 96 mm")
    if failures:
        raise RuntimeError("full assembly validation failed: " + "; ".join(failures))
    return {"passed": True, **checks}


def render(parts: list[Part], output: Path, cutaway: bool = False) -> None:
    import numpy as np
    from vtkmodules.util.numpy_support import numpy_to_vtk
    import vtk

    renderer = vtk.vtkRenderer()
    renderer.SetBackground(0.018, 0.022, 0.028)
    renderer.SetBackground2(0.20, 0.22, 0.25)
    renderer.GradientBackgroundOn()
    renderer.SetUseDepthPeeling(True)
    renderer.SetMaximumNumberOfPeels(64)
    renderer.SetOcclusionRatio(0.03)

    for part in parts:
        vertices, triangles = part.shape.tessellate(0.10, 0.22)
        points = np.asarray([(point.x, point.y, point.z) for point in vertices], dtype=np.float32)
        faces = np.asarray([(3, *face) for face in triangles], dtype=np.int64).ravel()
        vtk_points = vtk.vtkPoints()
        vtk_points.SetData(numpy_to_vtk(points, deep=True))
        cells = vtk.vtkCellArray()
        cells.SetCells(len(triangles), numpy_to_vtk(faces, deep=True, array_type=vtk.VTK_ID_TYPE))
        mesh = vtk.vtkPolyData()
        mesh.SetPoints(vtk_points)
        mesh.SetPolys(cells)
        normals = vtk.vtkPolyDataNormals()
        normals.SetInputData(mesh)
        normals.SplittingOff()
        normals.ConsistencyOn()
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputConnection(normals.GetOutputPort())
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        rgb = tuple(int(part.finish.color.removeprefix("#")[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
        actor.GetProperty().SetColor(*rgb)
        opacity = part.finish.opacity
        if cutaway and part.name == "frosted-side-wall":
            opacity = 0.16
        if cutaway and part.name == "top-control-pcb":
            opacity = 0.22
        actor.GetProperty().SetOpacity(opacity)
        actor.GetProperty().SetInterpolationToPhong()
        actor.GetProperty().SetSpecular(max(0.05, 0.72 * (1.0 - part.finish.roughness)))
        actor.GetProperty().SetSpecularPower(8.0 + 70.0 * (1.0 - part.finish.roughness))
        if part.finish.emissive:
            actor.GetProperty().SetAmbient(0.85)
            actor.GetProperty().SetDiffuse(0.7)
        renderer.AddActor(actor)

    for position, intensity in (((-120, -140, 180), 1.0), ((190, -20, 100), 0.68), ((25, 200, 150), 0.86)):
        light = vtk.vtkLight()
        light.SetPosition(*position)
        light.SetFocalPoint(48, 48, 10)
        light.SetIntensity(intensity)
        renderer.AddLight(light)

    camera = renderer.GetActiveCamera()
    camera.SetPosition(174, -170, 142 if not cutaway else 126)
    camera.SetFocalPoint(48, 48, 11)
    camera.SetViewUp(0, 0, 1)
    camera.SetParallelProjection(True)
    camera.SetParallelScale(78)

    output.parent.mkdir(parents=True, exist_ok=True)
    window = vtk.vtkRenderWindow()
    window.SetOffScreenRendering(1)
    window.SetSize(2200, 1600)
    window.SetMultiSamples(8)
    window.AddRenderer(renderer)
    window.Render()
    image = vtk.vtkWindowToImageFilter()
    image.SetInput(window)
    image.ReadFrontBufferOff()
    image.Update()
    writer = vtk.vtkPNGWriter()
    writer.SetFileName(str(output))
    writer.SetInputConnection(image.GetOutputPort())
    writer.Write()
    window.Finalize()


def report(parts: list[Part], validation: dict[str, object]) -> dict[str, object]:
    return {
        "format": "open-micro-full-assembly-v3-two-board-exposed-pcb",
        "coordinate_system": LAYOUT["coordinate_system"],
        "validation": validation,
        "stack": {
            "bottom_z_mm": [0.0, 3.0],
            "battery_z_mm": [LAYOUT["z_stack"]["battery"]["z_min"], LAYOUT["z_stack"]["battery"]["z_max"]],
            "sister_pcb_z_mm": [BOARDS["sister"]["origin"][2], SISTER_TOP_Z],
            "top_control_pcb_z_mm": [BOARDS["top"]["origin"][2], TOP_Z],
            "overall_before_keycaps_mm": ENCLOSURE["computed_overall_height_before_keycaps"],
            "vendor_keycap_z_mm": [KEYCAP_BOTTOM_Z, KEYCAP_BOTTOM_Z + KEYCAP_HEIGHT],
            "encoder_knob_z_mm": [ENCODER_KNOB_BOTTOM_Z, ENCODER_KNOB_BOTTOM_Z + 12.0],
        },
        "materials": {name: finish.__dict__ for name, finish in FINISHES.items()},
        "parts": [
            {"name": part.name, "group": part.group, "material": part.finish.material, "color": part.finish.color, "opacity": part.finish.opacity}
            for part in parts
        ],
    }


def generate(output: Path) -> None:
    assembly_dir = output / "assembly"
    render_dir = output / "renders"
    assembly_dir.mkdir(parents=True, exist_ok=True)
    render_dir.mkdir(parents=True, exist_ok=True)
    parts = full_assembly()
    validation = validate(parts)
    assembly = cadquery_assembly(parts)
    export_step(cq.Compound.makeCompound([part.shape for part in parts]), assembly_dir / "full-assembly.step")
    glb_path = assembly_dir / "full-assembly.glb"
    assembly.export(str(glb_path), exportType="GLTF")
    apply_glb_finishes(glb_path, parts)
    export_3mf([(part.shape, part.name, part.finish.color) for part in parts], assembly_dir / "full-assembly.3mf")
    (assembly_dir / "full-assembly-spec.json").write_text(json.dumps(report(parts, validation), indent=2, sort_keys=True) + "\n")
    render(parts, render_dir / "full-assembly-hero.png")
    render(parts, render_dir / "full-assembly-cutaway.png", cutaway=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "generated")
    args = parser.parse_args()
    generate(args.output.resolve())
    print(f"full two-board product assembly export: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

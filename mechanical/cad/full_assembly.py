#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0

"""Build the complete Open Micro product assembly and presentation assets."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys
from typing import Iterable

import cadquery as cq

from common import LAYOUT, export_3mf, export_step, rounded_box
from keycaps import CAP_HEIGHT, LEGEND_HEIGHT, icon_geometry, keycap, polygon_solid
from open_micro import ENCLOSURE, plate, shell


@dataclass(frozen=True)
class Finish:
    color: str
    material: str
    opacity: float = 1.0


@dataclass(frozen=True)
class Part:
    name: str
    group: str
    finish: Finish
    shape: cq.Shape


FINISHES = {
    "aluminum": Finish("#AEB4BA", "bead-blasted clear-anodized 6061-T6 aluminum"),
    "polycarbonate": Finish("#DDEFFF", "1.5 mm frosted polycarbonate", 0.72),
    "pcb": Finish("#173F35", "four-layer ENIG FR-4"),
    "copper": Finish("#B87333", "copper alloy"),
    "steel": Finish("#646B72", "zinc-plated steel"),
    "black": Finish("#17191C", "black engineering polymer"),
    "dark": Finish("#30343A", "dark gray engineering polymer"),
    "cyan": Finish("#15C7D9", "cyan MJF nylon"),
    "cyan_translucent": Finish("#16E0EE", "translucent cyan polycarbonate", 0.72),
    "ivory": Finish("#E8E1D3", "natural POM"),
    "battery": Finish("#2C3436", "protected 503040 lithium-polymer pouch"),
    "silver": Finish("#C5CBD0", "tin-plated copper"),
    "gold": Finish("#D6A72B", "ENIG-plated copper"),
    "led": Finish("#A7F7FF", "SK6812 Mini-E lens", 0.68),
    "blue": Finish("#1E5AA8", "E73 module solder mask"),
    "white": Finish("#EEEDE7", "ceramic / molded package"),
    "red": Finish("#C83C3C", "positive battery lead"),
    "rubber": Finish("#26282B", "self-adhesive silicone rubber"),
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
    return as_shape(rounded_box(sx, sy, sz, radius).translate((x, y, z - sz / 2)))


def cylinder(diameter: float, height: float, center: tuple[float, float, float]) -> cq.Shape:
    x, y, z = center
    return as_shape(cq.Workplane("XY").circle(diameter / 2).extrude(height).translate((x, y, z - height / 2)))


def envelope(name: str) -> dict[str, object]:
    return next(item for item in LAYOUT["component_envelopes"] if item["name"] == name)


def add(parts: list[Part], name: str, group: str, finish: str, shape: cq.Workplane | cq.Shape) -> None:
    parts.append(Part(name, group, FINISHES[finish], as_shape(shape)))


def board() -> cq.Shape:
    item = envelope("PCB")
    sx, sy, sz = item["size"]
    x, y, z = item["center"]
    result = rounded_box(sx, sy, sz, 1.0).translate((x, y, z - sz / 2))
    for fx, fy in LAYOUT["fasteners"]["centers"]:
        result = result.cut(cq.Workplane("XY").circle(1.2).extrude(sz + 2).translate((fx, fy, z - sz / 2 - 1)))
    return as_shape(result)


def mx_socket(control: dict[str, object]) -> cq.Shape:
    x, y = control["center"]
    rotation = float(control.get("rotation", 0.0))
    result = rounded_box(15.6, 5.6, 1.8, 0.7)
    result = result.rotate((0, 0, 0), (0, 0, 1), rotation)
    return as_shape(result.translate((x, y, 8.2)))


def mx_switch(control: dict[str, object]) -> list[tuple[str, str, cq.Shape]]:
    x, y = control["center"]
    lower = rounded_part((13.7, 13.7, 5.0), (x, y, 13.5), 0.8)
    flange = rounded_part((15.6, 15.6, 1.2), (x, y, 16.6), 0.8)
    upper = rounded_part((13.4, 13.4, 4.2), (x, y, 18.8), 0.8)
    stem = as_shape(cq.Workplane("XY").rect(4.1, 1.3).extrude(3.5).union(cq.Workplane("XY").rect(1.3, 4.1).extrude(3.5)).translate((x, y, 20.9)))
    return [("lower", "black", lower), ("flange", "dark", flange), ("upper", "dark", upper), ("stem", "cyan", stem)]


def encoder_model() -> list[tuple[str, str, cq.Shape]]:
    x, y = next(item for item in LAYOUT["controls"] if item["kind"] == "encoder")["center"]
    body = translated_box((16.0, 17.5, 7.0), (x, y, 13.0))
    bushing = cylinder(7.0, 6.5, (x, y, 19.25))
    shaft = cylinder(6.0, 9.0, (x, y, 25.0))
    knob = as_shape(cq.Workplane("XY").polygon(24, 8.9).extrude(12.0).edges("|Z").fillet(0.8).translate((x, y, 17.5)))
    return [("body", "silver", body), ("bushing", "steel", bushing), ("shaft", "steel", shaft), ("knob", "aluminum", knob)]


def joystick_model() -> list[tuple[str, str, cq.Shape]]:
    item = envelope("joystick body and travel")
    x, y, z = item["center"]
    body = rounded_part(item["size"], item["center"], 1.0)
    neck = cylinder(5.0, 6.0, (x, y, 18.3))
    cap = as_shape(cq.Workplane("XY").circle(7.5).workplane(offset=2.5).circle(7.1).workplane(offset=2.5).circle(5.7).loft(combine=True).translate((x, y, 17.5)))
    return [("body", "dark", body), ("neck", "black", neck), ("cap", "cyan", cap)]


def stabilizer_parts() -> list[tuple[str, str, cq.Shape]]:
    control = next(item for item in LAYOUT["controls"] if item["kind"] == "mx-2u")
    x, y = control["center"]
    spacing = 23.8 / 2
    parts: list[tuple[str, str, cq.Shape]] = []
    for side, sx in (("left", x - spacing), ("right", x + spacing)):
        housing = rounded_part((6.6, 12.3, 5.0), (sx, y, 13.4), 0.6)
        stem = as_shape(cq.Workplane("XY").rect(4.1, 1.3).extrude(5.0).union(cq.Workplane("XY").rect(1.3, 4.1).extrude(5.0)).translate((sx, y, 16.0)))
        parts.extend(((f"housing-{side}", "black", housing), (f"stem-{side}", "cyan", stem)))
    wire_shapes = [
        as_shape(cq.Workplane("YZ").circle(0.6).extrude(2 * spacing).translate((x - spacing, y + 4.8, 14.0))),
        as_shape(cq.Workplane("XZ").circle(0.6).extrude(-4.8).translate((x - spacing, y, 14.0))),
        as_shape(cq.Workplane("XZ").circle(0.6).extrude(-4.8).translate((x + spacing, y, 14.0))),
    ]
    wire = cq.Compound.makeCompound(wire_shapes)
    parts.append(("wire", "steel", wire))
    return parts


def fastener(fx: float, fy: float) -> cq.Shape:
    pcb_top = LAYOUT["pcb"]["origin"][2] + LAYOUT["pcb"]["size"][2]
    screw_length = LAYOUT["fasteners"]["screw_length"]
    head_height = LAYOUT["fasteners"]["screw_head_height"]
    shank = cq.Workplane("XY").circle(1.0).extrude(screw_length).translate((fx, fy, pcb_top - screw_length))
    head = cq.Workplane("XY").circle(LAYOUT["fasteners"]["screw_head_diameter"] / 2).extrude(head_height).translate((fx, fy, pcb_top))
    hex_socket = cq.Workplane("XY").polygon(6, 0.8).extrude(0.7).translate((fx, fy, pcb_top + head_height - 0.7))
    return as_shape(shank.union(head.cut(hex_socket)))


def full_assembly() -> list[Part]:
    parts: list[Part] = []
    add(parts, "lower-enclosure", "enclosure", "aluminum", shell(ENCLOSURE["cnc_wall"], ENCLOSURE["cnc_clearance"], True))
    add(parts, "top-plate", "enclosure", "polycarbonate", plate().translate((0, 0, ENCLOSURE["base_height"])))
    add(parts, "main-pcb", "electronics", "pcb", board())

    battery = LAYOUT["battery"]
    add(parts, "battery", "electronics", "battery", rounded_part(battery["part_size"], battery["cavity_center"], 2.0))
    add(parts, "battery-positive-wire", "electronics", "red", cq.Workplane("YZ").circle(0.5).extrude(16.0).translate((68.5, 53.2, 6.9)))
    add(parts, "battery-negative-wire", "electronics", "black", cq.Workplane("YZ").circle(0.5).extrude(16.0).translate((68.5, 50.8, 6.9)))

    component_models = {
        "E73 module": ("blue", envelope("E73 module")["size"], envelope("E73 module")["center"]),
        "USB-C receptacle": ("silver", envelope("USB-C receptacle")["size"], envelope("USB-C receptacle")["center"]),
        "power switch": ("black", envelope("power switch")["size"], envelope("power switch")["center"]),
        "bottom reset switch": ("black", envelope("bottom reset switch")["size"], envelope("bottom reset switch")["center"]),
        "USB ESD array": ("black", envelope("USB ESD array")["size"], envelope("USB ESD array")["center"]),
        "BQ24074 charger": ("black", (3.0, 3.0, 0.8), (67.0, 48.0, 9.0)),
        "TPS61023 boost": ("black", (1.6, 1.2, 0.6), (83.0, 87.0, 9.1)),
        "5 V load switch": ("black", (2.0, 1.25, 0.8), (89.0, 42.0, 9.0)),
        "battery connector": ("white", (8.0, 5.0, 5.0), (88.5, 52.0, 6.9)),
        "Tag-Connect pads": ("gold", (8.0, 5.0, 0.08), (88.0, 72.0, 9.36)),
        "touch controller": ("black", (3.0, 3.0, 1.1), (6.5, 69.5, 8.85)),
        "boost inductor": ("white", (2.5, 2.5, 1.2), (88.0, 87.0, 8.8)),
    }
    for name, (finish, size, center) in component_models.items():
        add(parts, name.lower().replace(" ", "-"), "electronics", finish, rounded_part(size, center, min(size) * 0.12))

    for index, control in enumerate(
        (item for item in LAYOUT["controls"] if item["kind"] in ("mx", "mx-2u")),
        start=1,
    ):
        add(parts, f"hot-swap-socket-{index:02d}", "electronics", "black", mx_socket(control))
        for suffix, finish, shape in mx_switch(control):
            add(parts, f"mx-switch-{index:02d}-{suffix}", "controls", finish, shape)
        x, y = control["center"]
        add(parts, f"rgb-led-{index:02d}", "electronics", "led", rounded_part((3.5, 3.5, 1.1), (x, y, 9.1), 0.35))
        units = 2.0 if control["kind"] == "mx-2u" else 1.0
        icon_names = ("terminal", "code-xml", "git-branch", "git-commit-horizontal", "git-pull-request", "git-merge", "file-diff", "bug", "wrench", "flask-conical", "mic", "rocket")
        cap_finish = "cyan" if control["id"] == 10 else "black"
        legend_finish = "black" if control["id"] == 10 else "cyan"
        add(parts, f"keycap-{control['id']:02d}", "keycaps", cap_finish, keycap(units).translate((x, y, ENCLOSURE["assembled_stack_height"])))
        legend = polygon_solid(icon_geometry(icon_names[control["id"]]), CAP_HEIGHT - 0.78, LEGEND_HEIGHT + 0.45)
        add(parts, f"keycap-{control['id']:02d}-legend", "keycaps", legend_finish, legend.translate((x, y, ENCLOSURE["assembled_stack_height"])))

    for suffix, finish, shape in encoder_model():
        add(parts, f"encoder-{suffix}", "controls", finish, shape)
    for suffix, finish, shape in joystick_model():
        add(parts, f"joystick-{suffix}", "controls", finish, shape)
    for suffix, finish, shape in stabilizer_parts():
        add(parts, f"stabilizer-{suffix}", "controls", finish, shape)

    touch = next(item for item in LAYOUT["controls"] if item["kind"] == "capacitive")
    tx, ty = touch["center"]
    add(parts, "touch-electrode", "controls", "copper", cylinder(12.0, 0.15, (tx, ty, 11.075)))
    add(parts, "touch-puck", "controls", "cyan_translucent", cylinder(14.0, 2.0, (tx, ty, 17.0)))
    add(parts, "touch-rgb-led", "electronics", "led", rounded_part((3.5, 3.5, 1.1), (tx, ty, 9.1), 0.35))

    for index, (fx, fy) in enumerate(LAYOUT["fasteners"]["centers"], start=1):
        add(parts, f"m2-fastener-{index}", "fasteners", "steel", fastener(fx, fy))
    for index, (fx, fy) in enumerate(LAYOUT["feet"]["centers"], start=1):
        add(parts, f"rubber-foot-{index}", "enclosure", "rubber", cylinder(LAYOUT["feet"]["diameter"], LAYOUT["feet"]["height"], (fx, fy, -LAYOUT["feet"]["height"] / 2)))

    rf = LAYOUT["openings"]["rf_window"]
    add(parts, "rf-window", "enclosure", "polycarbonate", rounded_part((rf["size"][0], rf["thickness"], rf["size"][1]), (rf["center"][0], ENCLOSURE["depth"] - rf["thickness"] / 2, rf["center"][2]), 0.35))
    return parts


def color(value: str, opacity: float) -> cq.Color:
    value = value.removeprefix("#")
    return cq.Color(int(value[0:2], 16) / 255, int(value[2:4], 16) / 255, int(value[4:6], 16) / 255, opacity)


def cadquery_assembly(parts: Iterable[Part]) -> cq.Assembly:
    assembly = cq.Assembly(name="Open Micro full assembly")
    for part in parts:
        assembly.add(part.shape, name=part.name, color=color(part.finish.color, part.finish.opacity))
    return assembly


def render(parts: list[Part], output: Path, cutaway: bool = False) -> None:
    import numpy as np
    from vtkmodules.util.numpy_support import numpy_to_vtk
    import vtk

    renderer = vtk.vtkRenderer()
    renderer.SetBackground(0.025, 0.035, 0.05)
    renderer.SetBackground2(0.22, 0.26, 0.31)
    renderer.GradientBackgroundOn()
    renderer.SetUseDepthPeeling(True)
    renderer.SetMaximumNumberOfPeels(48)
    renderer.SetOcclusionRatio(0.05)

    for part in parts:
        vertices, triangles = part.shape.tessellate(0.12, 0.25)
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
        rgb = tuple(int(part.finish.color.removeprefix("#")[index:index + 2], 16) / 255 for index in (0, 2, 4))
        actor.GetProperty().SetColor(*rgb)
        opacity = part.finish.opacity
        if cutaway and part.group in {"enclosure", "keycaps"}:
            opacity = min(opacity, 0.20 if part.group == "enclosure" else 0.32)
        if cutaway and part.name == "main-pcb":
            opacity = 0.24
        actor.GetProperty().SetOpacity(opacity)
        actor.GetProperty().SetInterpolationToPhong()
        if part.finish.material.startswith("bead-blasted") or part.finish.material.startswith("zinc"):
            actor.GetProperty().SetSpecular(0.62)
            actor.GetProperty().SetSpecularPower(48)
        elif part.finish.material.endswith("polycarbonate"):
            actor.GetProperty().SetSpecular(0.34)
            actor.GetProperty().SetSpecularPower(24)
        else:
            actor.GetProperty().SetSpecular(0.16)
            actor.GetProperty().SetSpecularPower(18)
        renderer.AddActor(actor)

    key = vtk.vtkLight()
    key.SetPosition(-110, -130, 170)
    key.SetFocalPoint(48, 48, 8)
    key.SetIntensity(1.1)
    renderer.AddLight(key)
    fill = vtk.vtkLight()
    fill.SetPosition(180, -30, 90)
    fill.SetFocalPoint(48, 48, 10)
    fill.SetIntensity(0.72)
    renderer.AddLight(fill)
    rim = vtk.vtkLight()
    rim.SetPosition(30, 190, 140)
    rim.SetFocalPoint(48, 48, 8)
    rim.SetIntensity(0.9)
    renderer.AddLight(rim)

    camera = renderer.GetActiveCamera()
    camera.SetPosition(170, -165, 150 if not cutaway else 126)
    camera.SetFocalPoint(48, 48, 8)
    camera.SetViewUp(0, 0, 1)
    camera.SetParallelProjection(True)
    camera.SetParallelScale(80)

    window = vtk.vtkRenderWindow()
    window.SetOffScreenRendering(1)
    window.SetSize(2000, 1500)
    window.SetMultiSamples(8)
    window.AddRenderer(renderer)
    window.Render()
    window.SetWindowName("Open Micro full assembly")
    image = vtk.vtkWindowToImageFilter()
    image.SetInput(window)
    image.SetScale(1)
    image.ReadFrontBufferOff()
    image.Update()
    writer = vtk.vtkPNGWriter()
    writer.SetFileName(str(output))
    writer.SetInputConnection(image.GetOutputPort())
    writer.Write()
    window.Finalize()


def validate(parts: list[Part]) -> dict[str, object]:
    names = [part.name for part in parts]
    if len(names) != len(set(names)):
        raise RuntimeError("full assembly contains duplicate part names")

    by_name = {part.name: part for part in parts}
    required = {"lower-enclosure", "top-plate", "main-pcb", "battery", "encoder-knob", "joystick-cap", "touch-puck"}
    missing = required - by_name.keys()
    if missing:
        raise RuntimeError(f"full assembly is missing required parts: {sorted(missing)}")

    external = [
        part
        for part in parts
        if (part.name.startswith("keycap-") and not part.name.endswith("-legend"))
        or part.name in {"encoder-knob", "joystick-cap", "touch-puck"}
    ]
    fasteners = [part for part in parts if part.group == "fasteners"]

    external_collisions: list[str] = []
    for index, first in enumerate(external):
        for second in external[index + 1 :]:
            if first.shape.intersect(second.shape).Volume() > 1e-4:
                external_collisions.append(f"{first.name}:{second.name}")

    fastener_external_collisions: list[str] = []
    for screw in fasteners:
        for part in external:
            if screw.shape.intersect(part.shape).Volume() > 1e-4:
                fastener_external_collisions.append(f"{screw.name}:{part.name}")

    plate = by_name["top-plate"].shape
    pcb = by_name["main-pcb"].shape
    fastener_plate_collisions = [screw.name for screw in fasteners if screw.shape.intersect(plate).Volume() > 1e-4]
    fastener_pcb_collisions = [screw.name for screw in fasteners if screw.shape.intersect(pcb).Volume() > 1e-4]
    battery_shell_overlap = by_name["battery"].shape.intersect(by_name["lower-enclosure"].shape).Volume()

    plate_bounds = plate.BoundingBox()
    pcb_bounds = pcb.BoundingBox()
    battery_bounds = by_name["battery"].shape.BoundingBox()
    plate_to_pcb_gap = plate_bounds.zmin - pcb_bounds.zmax
    battery_to_pcb_gap = pcb_bounds.zmin - battery_bounds.zmax
    screw_engagement = LAYOUT["fasteners"]["screw_length"] - LAYOUT["pcb"]["size"][2]
    head_radial_clearance = (
        LAYOUT["fasteners"]["plate_head_clearance"] - LAYOUT["fasteners"]["screw_head_diameter"]
    ) / 2
    touch = LAYOUT["openings"]["touch_floor_window"]
    boss_to_touch_window = min(
        math.hypot(x - touch["center"][0], y - touch["center"][1])
        - (3.2 + touch["diameter"] / 2 + ENCLOSURE["cnc_clearance"])
        for x, y in LAYOUT["fasteners"]["centers"]
    )

    compound_bounds = cq.Compound.makeCompound([part.shape for part in parts]).BoundingBox()
    checks = {
        "external_collision_pairs": external_collisions,
        "fastener_external_collision_pairs": fastener_external_collisions,
        "fastener_plate_collisions": fastener_plate_collisions,
        "fastener_pcb_collisions": fastener_pcb_collisions,
        "battery_shell_overlap_mm3": round(battery_shell_overlap, 6),
        "plate_to_pcb_gap_mm": round(plate_to_pcb_gap, 3),
        "battery_to_pcb_gap_mm": round(battery_to_pcb_gap, 3),
        "screw_thread_engagement_mm": round(screw_engagement, 3),
        "screw_head_radial_access_clearance_mm": round(head_radial_clearance, 3),
        "minimum_boss_to_touch_window_gap_mm": round(boss_to_touch_window, 3),
    }

    failures = []
    if len(parts) != 138:
        failures.append(f"expected 138 assembly parts, found {len(parts)}")
    if external_collisions:
        failures.append(f"external controls collide: {external_collisions}")
    if fastener_external_collisions or fastener_plate_collisions or fastener_pcb_collisions:
        failures.append("M2 fastener path intersects a control, plate, or PCB")
    if battery_shell_overlap > 1e-4:
        failures.append(f"battery intersects enclosure by {battery_shell_overlap:.4f} mm3")
    if abs(plate_to_pcb_gap - LAYOUT["clearance_checks"]["plate_to_pcb"]) > 1e-3:
        failures.append(f"plate-to-PCB gap is {plate_to_pcb_gap:.3f} mm")
    if battery_to_pcb_gap < LAYOUT["clearance_checks"]["general_cnc"]:
        failures.append(f"battery-to-PCB gap is {battery_to_pcb_gap:.3f} mm")
    if screw_engagement < LAYOUT["fasteners"]["minimum_engagement"]:
        failures.append(f"M2 thread engagement is {screw_engagement:.3f} mm")
    if head_radial_clearance < 0.2 - 1e-6:
        failures.append(f"M2 head radial access clearance is {head_radial_clearance:.3f} mm")
    if boss_to_touch_window < ENCLOSURE["cnc_clearance"]:
        failures.append(f"M2 boss-to-touch-window gap is {boss_to_touch_window:.3f} mm")
    if abs(plate_bounds.zmin - ENCLOSURE["base_height"]) > 1e-3 or abs(plate_bounds.zmax - ENCLOSURE["assembled_stack_height"]) > 1e-3:
        failures.append("plate is not seated on the enclosure stack")
    if abs(compound_bounds.xlen - ENCLOSURE["width"]) > 0.02 or abs(compound_bounds.ylen - ENCLOSURE["depth"]) > 0.02:
        failures.append("full assembly XY envelope differs from enclosure")
    if abs(compound_bounds.zmin + LAYOUT["feet"]["height"]) > 0.02 or abs(compound_bounds.zmax - 29.5) > 0.02:
        failures.append("full assembly Z envelope differs from control and foot stack")
    if failures:
        raise RuntimeError("full assembly validation failed: " + "; ".join(failures))
    return {"passed": True, **checks}


def report(parts: list[Part], validation: dict[str, object]) -> dict[str, object]:
    compound = cq.Compound.makeCompound([part.shape for part in parts])
    bounds = compound.BoundingBox()
    controls = [item for item in LAYOUT["controls"] if item["kind"] in ("mx", "mx-2u")]
    return {
        "format": "open-micro-full-assembly-v1",
        "coordinate_system": "millimeters; origin at lower enclosure front-left floor; +X right, +Y rear, +Z up",
        "validation": validation,
        "overall_bounds_mm": {
            "minimum": [round(bounds.xmin, 3), round(bounds.ymin, 3), round(bounds.zmin, 3)],
            "maximum": [round(bounds.xmax, 3), round(bounds.ymax, 3), round(bounds.zmax, 3)],
            "size": [round(bounds.xlen, 3), round(bounds.ylen, 3), round(bounds.zlen, 3)],
        },
        "stack": {
            "lower_enclosure_top_z_mm": ENCLOSURE["base_height"],
            "plate_top_z_mm": ENCLOSURE["assembled_stack_height"],
            "pcb_center_z_mm": envelope("PCB")["center"][2],
            "pcb_thickness_mm": envelope("PCB")["size"][2],
            "mx_keycap_top_z_mm": ENCLOSURE["assembled_stack_height"] + 8.2,
            "encoder_knob_top_z_mm": 29.5,
        },
        "counts": {
            "parts": len(parts),
            "mx_switches": len(controls),
            "rgb_leds": len(controls) + 1,
            "fasteners": len(LAYOUT["fasteners"]["centers"]),
            "feet": len(LAYOUT["feet"]["centers"]),
        },
        "parts": [
            {"name": part.name, "group": part.group, "material": part.finish.material, "color": part.finish.color}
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
    assembly.export(str(assembly_dir / "full-assembly.glb"), exportType="GLTF")
    export_3mf([(part.shape, part.name, part.finish.color) for part in parts], assembly_dir / "full-assembly.3mf")
    (assembly_dir / "full-assembly-spec.json").write_text(json.dumps(report(parts, validation), indent=2, sort_keys=True) + "\n")
    render(parts, render_dir / "full-assembly-hero.png")
    render(parts, render_dir / "full-assembly-cutaway.png", cutaway=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export the complete Open Micro product assembly")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "generated")
    args = parser.parse_args()
    generate(args.output.resolve())
    print(f"full product assembly export: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

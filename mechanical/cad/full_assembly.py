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

from common import LAYOUT, ROOT, export_3mf, export_step, rounded_box
from keycaps import CAP_HEIGHT, LEGEND_HEIGHT, icon_geometry, keycap, polygon_solid
from logo import logo_geometry
from open_micro import ENCLOSURE, encoder_knob, joystick_cap, plate, shell, touch_puck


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

KEYCAP_BOTTOM_Z = 19.0
ENCODER_KNOB_BOTTOM_Z = 22.0
JOYSTICK_CAP_BOTTOM_Z = 14.7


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
    pcb_bottom = z - sz / 2
    result = rounded_box(sx, sy, sz, LAYOUT["pcb"]["corner_radius"]).translate((x, y, pcb_bottom))
    mounting_hole_radius = LAYOUT["pcb"]["mounting_hole_diameter"] / 2
    for fx, fy in LAYOUT["fasteners"]["centers"]:
        hole = cq.Workplane("XY").circle(mounting_hole_radius).extrude(sz + 2).translate((fx, fy, pcb_bottom - 1))
        result = result.cut(hole)
    for led_x, led_y in LAYOUT["rgb_led_centers"]:
        aperture = cq.Workplane("XY").box(3.4, 3.0, sz + 2).translate((led_x, led_y, z))
        result = result.cut(aperture)
    return as_shape(result)


def mx_socket(control: dict[str, object]) -> cq.Shape:
    x, y = control["center"]
    rotation = float(control.get("socket_rotation_deg", 0.0))
    sx, sy = LAYOUT["mx_socket"]["body_size"]
    offset_x, offset_y = LAYOUT["mx_socket"]["body_offset"]
    height = LAYOUT["mx_socket"]["height"]
    result = rounded_box(sx, sy, height, LAYOUT["mx_socket"]["body_corner_radius"]).translate((offset_x, offset_y, 0))
    result = result.rotate((0, 0, 0), (0, 0, 1), -rotation)
    return as_shape(result.translate((x, y, LAYOUT["pcb"]["origin"][2] - height)))


def mx_switch(control: dict[str, object]) -> list[tuple[str, str, cq.Shape]]:
    x, y = control["center"]
    pcb_top = LAYOUT["pcb"]["origin"][2] + LAYOUT["pcb"]["size"][2]
    plate_top = ENCLOSURE["assembled_stack_height"]
    lower = rounded_part((13.7, 13.7, plate_top - pcb_top), (x, y, (pcb_top + plate_top) / 2), 0.8)
    flange = rounded_part((15.6, 15.6, 1.2), (x, y, plate_top + 0.6), 0.8)
    upper = rounded_part((13.4, 13.4, 3.0), (x, y, plate_top + 2.7), 0.8)
    stem = as_shape(
        cq.Workplane("XY")
        .rect(4.0, 1.15)
        .extrude(3.5)
        .union(cq.Workplane("XY").rect(1.15, 4.0).extrude(3.5))
        .translate((x, y, plate_top + 4.2))
    )
    return [("lower", "black", lower), ("flange", "dark", flange), ("upper", "dark", upper), ("stem", "cyan", stem)]


def encoder_model() -> list[tuple[str, str, cq.Shape]]:
    x, y = next(item for item in LAYOUT["controls"] if item["kind"] == "encoder")["center"]
    pcb_top = LAYOUT["pcb"]["origin"][2] + LAYOUT["pcb"]["size"][2]
    body_top = pcb_top + 6.5
    body = rounded_part((12.0, 13.4, 6.5), (x, y, (pcb_top + body_top) / 2), 0.8)
    bushing = as_shape(
        cq.Workplane("XY").circle(3.5).circle(3.1).extrude(5.0).translate((x, y, body_top))
    )
    shaft = cq.Workplane("XY").circle(3.0).extrude(14.6)
    shaft = shaft.cut(cq.Workplane("XY").box(8.0, 2.0, 15.0, centered=(True, True, False)).translate((0, 3.25, 0)))
    shaft_shape = as_shape(shaft.translate((x, y, body_top)))
    knob = as_shape(encoder_knob().translate((x, y, ENCODER_KNOB_BOTTOM_Z)))
    return [("body", "silver", body), ("bushing", "steel", bushing), ("shaft", "steel", shaft_shape), ("knob", "aluminum", knob)]


def joystick_model() -> list[tuple[str, str, cq.Shape]]:
    item = envelope("joystick body and travel")
    x, y, _ = item["center"]
    pcb_top = LAYOUT["pcb"]["origin"][2] + LAYOUT["pcb"]["size"][2]
    body_height = 1.85
    body = rounded_part((7.5, 7.5, body_height), (x, y, pcb_top + body_height / 2), 0.7)
    actuator = as_shape(
        cq.Workplane("XY")
        .rect(3.6, 3.6)
        .extrude(ENCLOSURE["assembled_stack_height"] - pcb_top - body_height)
        .translate((x, y, pcb_top + body_height))
    )
    cap = as_shape(joystick_cap().translate((x, y, JOYSTICK_CAP_BOTTOM_Z)))
    return [("body", "dark", body), ("neck", "black", actuator), ("cap", "cyan", cap)]


def stabilizer_parts() -> list[tuple[str, str, cq.Shape]]:
    control = next(item for item in LAYOUT["controls"] if item["kind"] == "mx-2u")
    x, y = control["center"]
    spacing = control["stabilizer_spacing"] / 2
    pcb_top = LAYOUT["pcb"]["origin"][2] + LAYOUT["pcb"]["size"][2]
    parts: list[tuple[str, str, cq.Shape]] = []
    for side, sx in (("left", x - spacing), ("right", x + spacing)):
        housing_height = ENCLOSURE["base_height"] - pcb_top
        housing = rounded_part((6.6, 12.3, housing_height), (sx, y, pcb_top + housing_height / 2), 0.6)
        stem = as_shape(
            cq.Workplane("XY")
            .rect(3.95, 1.15)
            .extrude(9.2)
            .union(cq.Workplane("XY").rect(1.15, 3.95).extrude(9.2))
            .translate((sx, y, ENCLOSURE["base_height"]))
        )
        parts.extend(((f"housing-{side}", "black", housing), (f"stem-{side}", "cyan", stem)))
    wire_offset = 8.0
    wire_z = pcb_top + 1.0
    wire_shapes = [
        as_shape(cq.Workplane("YZ").circle(0.6).extrude(2 * spacing).translate((x - spacing, y + wire_offset, wire_z))),
        as_shape(cq.Workplane("XZ").circle(0.6).extrude(-wire_offset).translate((x - spacing, y, wire_z))),
        as_shape(cq.Workplane("XZ").circle(0.6).extrude(-wire_offset).translate((x + spacing, y, wire_z))),
    ]
    parts.append(("wire", "steel", cq.Compound.makeCompound(wire_shapes)))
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
        "BQ24074 charger": ("black", (3.0, 3.0, 0.8), (67.0, 48.0, 10.5)),
        "TPS61023 boost": ("black", (1.6, 1.2, 0.6), (83.0, 87.0, 10.6)),
        "5 V load switch": ("black", (2.0, 1.25, 0.8), (89.0, 42.0, 10.5)),
        "battery connector": ("white", envelope("battery connector")["size"], envelope("battery connector")["center"]),
        "boost output capacitor": ("white", envelope("boost output capacitor")["size"], envelope("boost output capacitor")["center"]),
        "Tag-Connect pads": ("gold", (8.0, 5.0, 0.08), (88.0, 72.0, 10.86)),
        "touch controller": ("black", (3.0, 3.0, 1.1), (6.5, 69.5, 10.35)),
        "boost inductor": ("white", (2.5, 2.5, 1.2), (88.0, 87.0, 10.3)),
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
        led_x, led_y = LAYOUT["rgb_led_centers"][index - 1]
        add(parts, f"rgb-led-{index:02d}", "electronics", "led", rounded_part((3.5, 3.5, 1.1), (led_x, led_y, LAYOUT["pcb"]["origin"][2] - 0.55), 0.35))
        units = 2.0 if control["kind"] == "mx-2u" else 1.0
        icon_names = ("terminal", "code-xml", "git-branch", "git-commit-horizontal", "git-pull-request", "git-merge", "file-diff", "bug", "wrench", "flask-conical", "mic", "rocket")
        cap_finish = "cyan" if control["id"] == 10 else "black"
        legend_finish = "black" if control["id"] == 10 else "cyan"
        add(parts, f"keycap-{control['id']:02d}", "keycaps", cap_finish, keycap(units).translate((x, y, KEYCAP_BOTTOM_Z)))
        legend = polygon_solid(icon_geometry(icon_names[control["id"]]), CAP_HEIGHT - 0.78, LEGEND_HEIGHT + 0.45)
        add(parts, f"keycap-{control['id']:02d}-legend", "keycaps", legend_finish, legend.translate((x, y, KEYCAP_BOTTOM_Z)))

    for suffix, finish, shape in encoder_model():
        add(parts, f"encoder-{suffix}", "controls", finish, shape)
    for suffix, finish, shape in joystick_model():
        add(parts, f"joystick-{suffix}", "controls", finish, shape)
    for suffix, finish, shape in stabilizer_parts():
        add(parts, f"stabilizer-{suffix}", "controls", finish, shape)

    touch = next(item for item in LAYOUT["controls"] if item["kind"] == "capacitive")
    tx, ty = touch["center"]
    pcb_top = LAYOUT["pcb"]["origin"][2] + LAYOUT["pcb"]["size"][2]
    add(parts, "touch-electrode", "controls", "copper", cylinder(12.0, 0.15, (tx, ty, pcb_top + 0.075)))
    add(parts, "touch-puck", "controls", "cyan_translucent", touch_puck().translate((tx, ty, ENCLOSURE["base_height"])))
    led_x, led_y = LAYOUT["rgb_led_centers"][12]
    add(parts, "touch-rgb-led", "electronics", "led", rounded_part((3.5, 3.5, 1.1), (led_x, led_y, LAYOUT["pcb"]["origin"][2] - 0.55), 0.35))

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

    def expected_mating_reason(first: str, second: str) -> str | None:
        pair = {first, second}
        if "lower-enclosure" in pair and any(name.startswith("m2-fastener-") for name in pair):
            return "modeled M2 shank engages tapped enclosure boss"
        if "battery" in pair and any(name in {"battery-positive-wire", "battery-negative-wire"} for name in pair):
            return "modeled battery lead terminates inside pouch tab"
        if first.endswith("-legend") and second == first.removesuffix("-legend"):
            return "two-color keycap inlay"
        if second.endswith("-legend") and first == second.removesuffix("-legend"):
            return "two-color keycap inlay"
        if "stabilizer-wire" in pair and any(name.startswith("stabilizer-housing-") for name in pair):
            return "stabilizer wire retained by housing clip"
        return None

    def bounding_boxes_overlap(first: cq.BoundBox, second: cq.BoundBox) -> bool:
        return (
            min(first.xmax, second.xmax) - max(first.xmin, second.xmin) > 0
            and min(first.ymax, second.ymax) - max(first.ymin, second.ymin) > 0
            and min(first.zmax, second.zmax) - max(first.zmin, second.zmin) > 0
        )


    expected_mating_collisions: list[dict[str, object]] = []
    prohibited_collisions: list[dict[str, object]] = []
    for index, first in enumerate(parts):
        first_bounds = first.shape.BoundingBox()
        for second in parts[index + 1 :]:
            if not bounding_boxes_overlap(first_bounds, second.shape.BoundingBox()):
                continue
            volume = first.shape.intersect(second.shape).Volume()
            if volume <= 1e-4:
                continue
            collision = {
                "parts": [first.name, second.name],
                "volume_mm3": round(volume, 6),
            }
            reason = expected_mating_reason(first.name, second.name)
            if reason is None:
                prohibited_collisions.append(collision)
            else:
                collision["reason"] = reason
                expected_mating_collisions.append(collision)

    socket_led_clearances = [
        (
            socket.shape.distance(led.shape),
            socket.name,
            led.name,
        )
        for socket in parts
        if socket.name.startswith("hot-swap-socket-")
        for led in parts
        if led.name.startswith("rgb-led-")
    ]
    minimum_socket_led_clearance, nearest_socket, nearest_led = min(socket_led_clearances)

    external = [
        part
        for part in parts
        if (part.name.startswith("keycap-") and not part.name.endswith("-legend"))
        or part.name in {"encoder-knob", "joystick-cap", "touch-puck"}
    ]
    fasteners = [part for part in parts if part.group == "fasteners"]
    external_collisions = [
        f"{first.name}:{second.name}"
        for index, first in enumerate(external)
        for second in external[index + 1 :]
        if first.shape.intersect(second.shape).Volume() > 1e-4
    ]
    fastener_external_collisions = [
        f"{screw.name}:{part.name}"
        for screw in fasteners
        for part in external
        if screw.shape.intersect(part.shape).Volume() > 1e-4
    ]

    plate = by_name["top-plate"].shape
    pcb = by_name["main-pcb"].shape
    enclosure = by_name["lower-enclosure"].shape
    plate_bounds = plate.BoundingBox()
    pcb_bounds = pcb.BoundingBox()
    battery_bounds = by_name["battery"].shape.BoundingBox()
    fastener_plate_collisions = [screw.name for screw in fasteners if screw.shape.intersect(plate).Volume() > 1e-4]
    fastener_pcb_collisions = [screw.name for screw in fasteners if screw.shape.intersect(pcb).Volume() > 1e-4]
    control_plate_collisions = [
        part.name for part in parts if part.group == "controls" and part.shape.intersect(plate).Volume() > 1e-4
    ]
    control_pcb_collisions = [
        part.name for part in parts if part.group == "controls" and part.shape.intersect(pcb).Volume() > 1e-4
    ]
    battery_shell_overlap = by_name["battery"].shape.intersect(enclosure).Volume()
    pcb_shell_overlap = pcb.intersect(enclosure).Volume()

    mounting_path_failures: list[str] = []
    for index, (x, y) in enumerate(LAYOUT["fasteners"]["centers"], start=1):
        plate_probe = (
            cq.Workplane("XY")
            .circle(LAYOUT["fasteners"]["screw_head_diameter"] / 2)
            .extrude(plate_bounds.zlen)
            .translate((x, y, plate_bounds.zmin))
        )
        pcb_probe = (
            cq.Workplane("XY")
            .circle(1.0)
            .extrude(pcb_bounds.zlen)
            .translate((x, y, pcb_bounds.zmin))
        )
        boss_probe = (
            cq.Workplane("XY")
            .circle(0.75)
            .extrude(LAYOUT["fasteners"]["cnc_tap_depth"])
            .translate((x, y, pcb_bounds.zmin - LAYOUT["fasteners"]["cnc_tap_depth"]))
        )
        if plate.intersect(as_shape(plate_probe)).Volume() > 1e-4:
            mounting_path_failures.append(f"H{index}: plate access hole")
        if pcb.intersect(as_shape(pcb_probe)).Volume() > 1e-4:
            mounting_path_failures.append(f"H{index}: PCB hole")
        if enclosure.intersect(as_shape(boss_probe)).Volume() > 1e-4:
            mounting_path_failures.append(f"H{index}: boss tap bore")

    plate_bottom_to_pcb_top = plate_bounds.zmin - pcb_bounds.zmax
    plate_top_to_pcb_top = plate_bounds.zmax - pcb_bounds.zmax
    battery_to_pcb_gap = pcb_bounds.zmin - battery_bounds.zmax
    boost_cap_to_plate_gap = plate_bounds.zmin - by_name["boost-output-capacitor"].shape.BoundingBox().zmax
    screw_engagement = LAYOUT["fasteners"]["screw_length"] - LAYOUT["pcb"]["size"][2]
    head_radial_clearance = (
        LAYOUT["fasteners"]["plate_head_clearance"] - LAYOUT["fasteners"]["screw_head_diameter"]
    ) / 2
    joystick_cap_disk_bottom = JOYSTICK_CAP_BOTTOM_Z + 4.0
    joystick_down_clearance = joystick_cap_disk_bottom - plate_bounds.zmax
    touch = LAYOUT["openings"]["touch_floor_window"]
    boss_to_touch_window = min(
        math.hypot(x - touch["center"][0], y - touch["center"][1])
        - (3.2 + touch["diameter"] / 2 + ENCLOSURE["cnc_clearance"])
        for x, y in LAYOUT["fasteners"]["centers"]
    )

    logo = ENCLOSURE["underside_logo"]
    logo_shape = logo_geometry(ROOT / logo["source"], logo["width"])
    logo_component_count = 1 if logo_shape.geom_type == "Polygon" else len(logo_shape.geoms)

    compound_bounds = cq.Compound.makeCompound([part.shape for part in parts]).BoundingBox()
    checks = {
        "raw_collision_pair_count": len(expected_mating_collisions) + len(prohibited_collisions),
        "expected_mating_collision_pairs": expected_mating_collisions,
        "prohibited_collision_pairs": prohibited_collisions,
        "external_collision_pairs": external_collisions,
        "fastener_external_collision_pairs": fastener_external_collisions,
        "fastener_plate_collisions": fastener_plate_collisions,
        "fastener_pcb_collisions": fastener_pcb_collisions,
        "control_plate_collisions": control_plate_collisions,
        "control_pcb_collisions": control_pcb_collisions,
        "mounting_path_failures": mounting_path_failures,
        "mounting_hole_axis_max_offset_mm": 0.0,
        "mounting_stack": {
            "centers_mm": LAYOUT["fasteners"]["centers"],
            "plate_access_diameter_mm": LAYOUT["fasteners"]["plate_head_clearance"],
            "pcb_hole_diameter_mm": LAYOUT["pcb"]["mounting_hole_diameter"],
            "boss_tap_drill_diameter_mm": LAYOUT["fasteners"]["cnc_tap_drill"],
            "boss_top_z_mm": round(pcb_bounds.zmin, 3),
            "pcb_z_mm": [round(pcb_bounds.zmin, 3), round(pcb_bounds.zmax, 3)],
            "screw_head_z_mm": [
                round(pcb_bounds.zmax, 3),
                round(pcb_bounds.zmax + LAYOUT["fasteners"]["screw_head_height"], 3),
            ],
            "plate_z_mm": [round(plate_bounds.zmin, 3), round(plate_bounds.zmax, 3)],
        },
        "battery_shell_overlap_mm3": round(battery_shell_overlap, 6),
        "pcb_shell_overlap_mm3": round(pcb_shell_overlap, 6),
        "plate_bottom_to_pcb_top_gap_mm": round(plate_bottom_to_pcb_top, 3),
        "plate_top_to_pcb_top_mm": round(plate_top_to_pcb_top, 3),
        "battery_to_pcb_gap_mm": round(battery_to_pcb_gap, 3),
        "boost_output_capacitor_to_plate_gap_mm": round(boost_cap_to_plate_gap, 3),
        "minimum_socket_to_led_clearance_mm": round(minimum_socket_led_clearance, 3),
        "minimum_socket_to_led_pair": [nearest_socket, nearest_led],
        "joystick_down_clearance_mm": round(joystick_down_clearance, 3),
        "screw_thread_engagement_mm": round(screw_engagement, 3),
        "screw_head_radial_access_clearance_mm": round(head_radial_clearance, 3),
        "minimum_boss_to_touch_window_gap_mm": round(boss_to_touch_window, 3),
        "underside_logo": {
            "center_mm": logo["center"],
            "width_mm": logo["width"],
            "depth_mm": logo["depth"],
            "source_sha256": logo["sha256"],
            "traced_component_count": logo_component_count,
            "engraved_area_mm2": round(logo_shape.area, 3),
            "residual_floor_thickness_mm": round(2.0 - logo["depth"], 3),
        },
    }

    failures = []
    if len(parts) != 139:
        failures.append(f"expected 139 assembly parts, found {len(parts)}")
    if prohibited_collisions:
        failures.append(f"prohibited solid intersections: {prohibited_collisions}")
    if external_collisions:
        failures.append(f"external controls collide: {external_collisions}")
    if fastener_external_collisions or fastener_plate_collisions or fastener_pcb_collisions:
        failures.append("M2 fastener path intersects a control, plate, or PCB")
    if control_plate_collisions or control_pcb_collisions:
        failures.append(f"controls intersect plate or PCB: {control_plate_collisions + control_pcb_collisions}")
    if mounting_path_failures:
        failures.append(f"mounting axes do not pass all three layers: {mounting_path_failures}")
    if battery_shell_overlap > 1e-4 or pcb_shell_overlap > 1e-4:
        failures.append("battery or PCB intersects lower enclosure")
    if abs(plate_bottom_to_pcb_top - LAYOUT["clearance_checks"]["plate_bottom_to_pcb_top"]) > 1e-3:
        failures.append(f"plate-bottom-to-PCB-top gap is {plate_bottom_to_pcb_top:.3f} mm")
    if abs(plate_top_to_pcb_top - LAYOUT["clearance_checks"]["plate_top_to_pcb_top"]) > 1e-3:
        failures.append(f"plate-top-to-PCB-top stack is {plate_top_to_pcb_top:.3f} mm")
    if battery_to_pcb_gap < LAYOUT["clearance_checks"]["general_cnc"]:
        failures.append(f"battery-to-PCB gap is {battery_to_pcb_gap:.3f} mm")
    if boost_cap_to_plate_gap < LAYOUT["clearance_checks"]["general_cnc"]:
        failures.append(f"boost-output-capacitor-to-plate gap is {boost_cap_to_plate_gap:.3f} mm")
    if minimum_socket_led_clearance + 1e-6 < LAYOUT["clearance_checks"]["general_printed"]:
        failures.append(f"socket-to-LED clearance is {minimum_socket_led_clearance:.3f} mm")
    if joystick_down_clearance + 1e-6 < LAYOUT["clearance_checks"]["joystick_down_travel"]:
        failures.append(f"joystick down clearance is {joystick_down_clearance:.3f} mm")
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
    if abs(compound_bounds.zmin + LAYOUT["feet"]["height"]) > 0.02 or abs(compound_bounds.zmax - (ENCODER_KNOB_BOTTOM_Z + 12.0)) > 0.02:
        failures.append("full assembly Z envelope differs from control and foot stack")
    if failures:
        raise RuntimeError("full assembly validation failed: " + "; ".join(failures))
    return {"passed": True, **checks}


def report(parts: list[Part], validation: dict[str, object]) -> dict[str, object]:
    compound = cq.Compound.makeCompound([part.shape for part in parts])
    bounds = compound.BoundingBox()
    controls = [item for item in LAYOUT["controls"] if item["kind"] in ("mx", "mx-2u")]
    return {
        "format": "open-micro-full-assembly-v2",
        "coordinate_system": "millimeters; origin at lower enclosure front-left floor; +X right, +Y rear, +Z up",
        "validation": validation,
        "overall_bounds_mm": {
            "minimum": [round(bounds.xmin, 3), round(bounds.ymin, 3), round(bounds.zmin, 3)],
            "maximum": [round(bounds.xmax, 3), round(bounds.ymax, 3), round(bounds.zmax, 3)],
            "size": [round(bounds.xlen, 3), round(bounds.ylen, 3), round(bounds.zlen, 3)],
        },
        "stack": {
            "lower_enclosure_top_z_mm": ENCLOSURE["base_height"],
            "plate_bottom_z_mm": ENCLOSURE["base_height"],
            "plate_top_z_mm": ENCLOSURE["assembled_stack_height"],
            "pcb_bottom_z_mm": LAYOUT["pcb"]["origin"][2],
            "pcb_top_z_mm": LAYOUT["pcb"]["origin"][2] + LAYOUT["pcb"]["size"][2],
            "pcb_thickness_mm": LAYOUT["pcb"]["size"][2],
            "mx_keycap_bottom_z_mm": KEYCAP_BOTTOM_Z,
            "mx_keycap_top_z_mm": KEYCAP_BOTTOM_Z + CAP_HEIGHT,
            "joystick_cap_top_z_mm": JOYSTICK_CAP_BOTTOM_Z + 9.5,
            "encoder_knob_top_z_mm": ENCODER_KNOB_BOTTOM_Z + 12.0,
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

#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""Generate deterministic, source-complete KiCad electronics and assembly files."""
from __future__ import annotations

import csv
import io
import json
import math
import re
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "hardware/electronics.json").read_text())
ROUTES = json.loads((ROOT / "hardware/routes.json").read_text())
MECHANICAL_LAYOUT = json.loads((ROOT / "mechanical/layout.json").read_text())
KICAD = ROOT / "hardware/kicad"
GEN = ROOT / "hardware/generated"
LIB = KICAD / "OpenMicro.pretty"
NAMESPACE = uuid.UUID("4f4d0000-7a52-4a4d-894d-4943524f0001")


def uid(name: str) -> str:
    return str(uuid.uuid5(NAMESPACE, name))


NET_NAMES = [
    "GND", "VBUS", "VBUS_FUSED", "CHG_SYS", "BAT", "SYS_SW", "VDD", "5V_RAW", "5V_LED",
    "USB_D+", "USB_D-", "CC1", "CC2", "SWDIO", "SWCLK", "RESET", "XL1", "XL2", "DCCH", "BOOST_SW", "BOOST_FB",
    "RGB_LV", "RGB_5V_PRE", "RGB_DATA", "RGB_RETURN", "LED_EN", "BAT_SENSE", "CHG_MODE0", "CHG_MODE1", "CHG_STATUS",
    "CHG_PGOOD", "CHG_ILIM", "CHG_ISET", "CHG_TS", "PWR_BASE", "USB_AUTO", "TOUCH_SNS", "TOUCH_SNSK", "TOUCH_OUT", "TOUCH",
    "ENC_A", "ENC_B", "ENC_PRESS",
] + [f"MX{i}" for i in range(1, 13)] + [f"RGB_CHAIN{i}" for i in range(1, 13)] + [f"RGB_SIDE{i}" for i in range(1, 9)] + ["USB_CONN_D+", "USB_CONN_D-"]
NET = {name: index + 1 for index, name in enumerate(NET_NAMES)}
CONTROL_NETS = [f"MX{i}" for i in range(1, 13)] + ["ENC_A", "ENC_B", "ENC_PRESS"]
LED_CHAIN_ORDER = [int(ref[1:]) for ref in DATA["leds"]["chain_order"][:13]]


@dataclass(frozen=True)
class Pad:
    ref: str
    number: str
    net: str
    x: float
    y: float
    width: float
    height: float
    layer: str
    kind: str = "smd"


PADS: list[Pad] = []
ROUTE_SEGMENTS: list[tuple[str, str, float, float, float, float, float]] = []
ROUTE_VIAS: list[tuple[str, float, float, float, float]] = []
ROUTE_MICROVIAS: list[tuple[str, float, float, float, float, str, str]] = []
ROTATIONS: dict[str, float] = {}
POSITIONS: dict[str, tuple[float, float, str]] = {}
BOARD_PADS: dict[str, list[Pad]] = {}
BOARD_POSITIONS: dict[str, dict[str, tuple[float, float, str]]] = {}
BOARD_ROTATIONS: dict[str, dict[str, float]] = {}


def q(value: float) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text if text else "0"


def qr(value: float) -> str:
    """Preserve routed geometry at one-micrometer resolution."""
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text if text else "0"


def net_clause(name: str | None) -> str:
    return "" if not name else f' (net {NET[name]} "{name}")'


def fp_header(
    ref: str,
    value: str,
    x: float,
    y: float,
    layer: str,
    footprint: str,
    lcsc: str,
    assembly: str,
    attr: str = "smd",
    rotation: float = 0,
) -> list[str]:
    side = "B" if layer.startswith("B.") else "F"
    justify = " (justify mirror)" if side == "B" else ""
    ROTATIONS[ref] = rotation % 360
    POSITIONS[ref] = (x, y, layer)
    at = f"{q(x)} {q(y)}" + (f" {q(rotation)}" if rotation else "")
    return [
        f'  (footprint "{footprint}" (layer "{layer}") (at {at})',
        f'    (property "Reference" "{ref}" (at 0 -3 0) (layer "{side}.Fab") (effects (font (size 0.8 0.8) (thickness 0.12)){justify}))',
        f'    (property "Value" "{value}" (at 0 3 0) (layer "{side}.Fab") (effects (font (size 0.7 0.7)){justify}))',
        f'    (property "LCSC Part #" "{lcsc}" (at 0 0 0) (layer "{side}.Fab") (hide yes) (effects (font (size 0.5 0.5)){justify}))',
        f'    (property "Assembly" "{assembly}" (at 0 0 0) (layer "{side}.Fab") (hide yes) (effects (font (size 0.5 0.5)){justify}))',
        f"    (attr {attr})",
        f'    (fp_rect (start -2 -2) (end 2 2) (stroke (width 0.15) (type default)) (fill none) (layer "{side}.Fab"))',
    ]


def smd_pad(
    ref: str,
    number: str,
    net: str | None,
    x: float,
    y: float,
    px: float,
    py: float,
    width: float,
    height: float,
    layer: str,
    shape: str = "roundrect",
    rotation: float = 0,
    register: bool = True,
    footprint_rotation: float = 0,
    paste: bool = True,
) -> str:
    side = "B" if layer.startswith("B.") else "F"
    if net and register:
        angle = math.radians(-footprint_rotation if side == "B" else footprint_rotation)
        rx = px * math.cos(angle) - py * math.sin(angle)
        ry = px * math.sin(angle) + py * math.cos(angle)
        absolute_rotation = (rotation + footprint_rotation) % 180
        registered_width = height if round(absolute_rotation) == 90 else width
        registered_height = width if round(absolute_rotation) == 90 else height
        PADS.append(Pad(ref, number, net, x + rx, y + ry, registered_width, registered_height, layer))
    rr = " (roundrect_rratio 0.2)" if shape == "roundrect" else ""
    absolute_rotation = (rotation + footprint_rotation) % 360
    at = f"{q(px)} {q(py)}" + (f" {q(absolute_rotation)}" if absolute_rotation else "")
    local_clearance = " (clearance 0.1)" if ref in {"U1", "U2", "U3"} or (ref == "J1" and number in {"A6", "A7", "B6", "B7"}) else ""
    solid_zone = " (zone_connect 2)" if net == "GND" else ""
    layers = f'"{side}.Cu"' + (f' "{side}.Paste"' if paste else "") + f' "{side}.Mask"'
    return f'    (pad "{number}" smd {shape} (at {at}) (size {q(width)} {q(height)}) (layers {layers}){rr}{local_clearance}{solid_zone}{net_clause(net)})'


def th_pad(ref: str, number: str, net: str | None, x: float, y: float, px: float, py: float, diameter: float = 1.8, drill: float = 1.0, shape: str = "circle", footprint_rotation: float = 0) -> str:
    if net:
        angle = math.radians(footprint_rotation)
        rx = px * math.cos(angle) - py * math.sin(angle)
        ry = px * math.sin(angle) + py * math.cos(angle)
        PADS.append(Pad(ref, number, net, x + rx, y + ry, diameter, diameter, "*.Cu", "thru_hole"))
    solid_zone = " (zone_connect 2)" if net == "GND" else ""
    return f'    (pad "{number}" thru_hole {shape} (at {q(px)} {q(py)}) (size {q(diameter)} {q(diameter)}) (drill {q(drill)}) (layers "*.Cu" "*.Mask"){solid_zone}{net_clause(net)})'


def npth(px: float, py: float, diameter: float, drill: float | None = None) -> str:
    drill = diameter if drill is None else drill
    return f'    (pad "" np_thru_hole circle (at {q(px)} {q(py)}) (size {q(diameter)} {q(diameter)}) (drill {q(drill)}) (layers "*.Cu" "*.Mask"))'


def finish(lines: list[str]) -> str:
    """Close a generated footprint and mirror its body envelope onto the courtyard."""
    for line in lines:
        if "(fp_rect " in line and '.Fab")' in line:
            lines.append(
                line.replace("(stroke (width 0.15)", "(stroke (width 0.05)")
                .replace('.Fab")', '.CrtYd")')
            )
            break
    lines.append("  )")
    return "\n".join(lines)


def fp_mounting_hole(ref: str, x: float, y: float) -> str:
    diameter = MECHANICAL_LAYOUT["boards"]["top"]["mounting_hole_diameter"]
    return "\n".join([
        f'  (footprint "MountingHole:MountingHole_{q(diameter)}mm_M2" (layer "F.Cu") (at {q(x)} {q(y)})',
        f'    (property "Reference" "{ref}" (at 0 -3 0) (layer "F.Fab") (effects (font (size 0.8 0.8))))',
        '    (property "Value" "M2 mounting hole" (at 0 3 0) (layer "F.Fab") (effects (font (size 0.7 0.7))))',
        "    (attr exclude_from_pos_files exclude_from_bom)",
        f'    (fp_circle (center 0 0) (end {q(diameter / 2 + 0.5)} 0) (stroke (width 0.15) (type default)) (fill none) (layer "F.Fab"))',
        f'    (pad "" np_thru_hole circle (at 0 0) (size {q(diameter)} {q(diameter)}) (drill {q(diameter)}) (layers "*.Cu" "*.Mask"))',
        "  )",
    ])


def fp_chip(ref: str, value: str, footprint: str, x: float, y: float, pins: list[tuple[str, str | None, float, float]], lcsc: str, assembly: str = "SMT", layer: str = "B.Cu", pad_size: tuple[float, float] = (0.7, 0.7), body: tuple[float, float] = (4, 4), rotation: float = 0, radial_pads: bool = False, ep_size: tuple[float, float] | None = None) -> str:
    out = fp_header(ref, value, x, y, layer, footprint, lcsc, assembly, rotation=rotation)
    side = "B" if layer.startswith("B.") else "F"
    out[6] = f'    (fp_rect (start {q(-body[0]/2)} {q(-body[1]/2)}) (end {q(body[0]/2)} {q(body[1]/2)}) (stroke (width 0.15) (type default)) (fill none) (layer "{side}.Fab"))'
    for number, net, px, py in pins:
        width, height = pad_size
        if radial_pads and abs(py) > abs(px):
            width, height = height, width
        if ep_size and px == 0 and py == 0:
            width, height = ep_size
        out.append(smd_pad(ref, number, net, x, y, px, py, width, height, layer, footprint_rotation=rotation))
    return finish(out)


def fp_2pad(ref: str, value: str, footprint: str, x: float, y: float, net1: str, net2: str, lcsc: str, assembly: str = "SMT", layer: str = "B.Cu", size: tuple[float, float] = (0.6, 0.6), pitch: float = 1.0, rotation: float = 0) -> str:
    out = fp_header(ref, value, x, y, layer, footprint, lcsc, assembly, rotation=rotation)
    out[6] = out[6].replace("-2 -2", f"{q(-pitch/2-0.7)} -0.6").replace("2 2", f"{q(pitch/2+0.7)} 0.6")
    out.append(smd_pad(ref, "1", net1, x, y, -pitch / 2, 0, size[0], size[1], layer, footprint_rotation=rotation))
    out.append(smd_pad(ref, "2", net2, x, y, pitch / 2, 0, size[0], size[1], layer, footprint_rotation=rotation))
    return finish(out)


def fp_module(x: float, y: float, rotation: int = 180) -> str:
    """Exact E73-2G4M08S1C 13x18 mm LGA land pattern at the PCB rear edge."""
    ref = "U1"
    out = fp_header(ref, "E73-2G4M08S1C", x, y, "B.Cu", "OpenMicro:E73-2G4M08S1C", "C356849", "SMT", rotation=rotation)
    out[6] = '    (fp_rect (start -6.5 -9) (end 6.5 9) (stroke (width 0.2) (type default)) (fill none) (layer "B.Fab"))'
    out += [
        '    (fp_rect (start -5.1 -8.5) (end 5.1 -6.3) (stroke (width 0.2) (type default)) (fill none) (layer "Dwgs.User"))',
        '    (fp_text user "ANTENNA / ALL-LAYER KEEPOUT" (at 0 -7.4 0) (layer "B.Fab") (effects (font (size 0.65 0.65)) (justify mirror)))',
    ]
    mapping: dict[int, str | None] = {
        2:"CHG_STATUS", 3:"MX1", 5:"GND", 7:"BAT_SENSE", 8:"ENC_A", 9:"ENC_PRESS", 10:"ENC_B",
        11:"XL1", 13:"XL2", 14:"MX4", 15:"MX3", 16:"MX6", 17:"CHG_MODE1",
        18:"MX2", 19:"VDD", 20:"MX9", 21:"GND", 22:"MX5", 23:"SYS_SW", 24:"GND", 25:"DCCH",
        26:"RESET", 27:"VBUS", 28:"MX11", 29:"USB_D-", 30:"MX12", 31:"USB_D+",
        33:"MX10", 36:"TOUCH", 37:"SWDIO", 38:"RGB_LV", 39:"SWCLK",
        40:"LED_EN", 41:"MX7", 42:"CHG_MODE0", 43:"MX8",
    }

    def add_pad(pin: int, px: float, py: float, width: float, height: float) -> None:
        out.append(smd_pad(ref, str(pin), mapping.get(pin), x, y, px, py, width, height, "B.Cu", footprint_rotation=rotation))

    for pin in range(1, 11):
        add_pad(pin, 6.5, -5.08 + (pin - 1) * 1.27, 2.0, 0.9)
    # Datasheet bottom-pad drawing: the staggered 26-43 row ends 4.005 mm
    # before the antenna edge. Its last 0.8 mm pad therefore ends at y=13.995.
    side_row_shift = 0.535
    for pin in range(26, 44):
        if pin in (26, 27) or pin % 2 == 1:
            px = -6.5
            py = (6.35 if pin == 26 else 5.08 - (pin - 27) * 0.635) + side_row_shift
            width, height = 2.0, 0.9
        else:
            px = -4.4
            py = 4.445 - (pin - 28) * 0.635 + side_row_shift
            width, height = 0.9, 0.9
        add_pad(pin, px, py, width, height)
    for pin in range(11, 26):
        if pin % 2 == 1:
            px = 4.45 - ((pin - 11) // 2) * 1.27
            py = 9.0
            width, height = 0.9, 2.0
        else:
            px = 3.81 - ((pin - 12) // 2) * 1.27
            py = 6.9
            width, height = 0.9, 0.9
        add_pad(pin, px, py, width, height)
    return finish(out)


def fp_hotswap(index: int, x: float, y: float, rotation: int = 0) -> str:
    """Kailh CPG151101S11 socket with the vendor compound MX pin lands."""
    ref = f"SW{index}"
    out = fp_header(ref, "CPG151101S11-16", x, y, "B.Cu", "OpenMicro:Kailh_CPG151101S11_Hotswap", "C5156480", "HAND", "smd", rotation=rotation)
    out[6] = '    (fp_rect (start -7.415 -6.75) (end 8.635 -0.86) (stroke (width 0.15) (type default)) (fill none) (layer "B.Fab"))'
    angle = math.radians(-rotation)
    cos_a, sin_a = math.cos(angle), math.sin(angle)

    def rotate(px: float, py: float) -> tuple[float, float]:
        return px * cos_a - py * sin_a, px * sin_a + py * cos_a

    out += [npth(0, 0, 3.9878), npth(-5.08, 0, 1.75), npth(5.08, 0, 1.75)]
    compounds = [
        ("1", f"MX{index}", 3.81, -2.54, 5.635, -2.54, 7.36, -2.54),
        ("2", "GND", -2.54, -5.08, -4.34, -5.08, -6.09, -5.08),
    ]
    for number, net, hx, hy, bx, by, sx, sy in compounds:
        rx, ry = rotate(hx, hy)
        PADS.append(Pad(ref, number, net, x + rx, y + ry, 3.3, 3.3, "*.Cu", "thru_hole"))
        solid_zone = " (zone_connect 2)" if index in (6, 11) and number == "2" else ""
        out.append(
            f'    (pad "{number}" thru_hole circle (at {q(hx)} {q(hy)}) '
            f'(size 3.3 3.3) (drill 3) (property pad_prop_mechanical) '
            f'(layers "*.Cu" "*.Mask"){solid_zone}{net_clause(net)})'
        )
        out.append(
            f'    (pad "{number}" smd rect (at {q(bx)} {q(by)}{f" {q(rotation)}" if rotation else ""}) '
            f'(size 1.65 2.5) (layers "B.Cu"){solid_zone}{net_clause(net)})'
        )
        out.append(smd_pad(ref, number, net, x, y, sx, sy, 2.55, 2.5, "B.Cu", footprint_rotation=rotation))
    return finish(out)


def fp_led(index: int, x: float, y: float) -> str:
    ref = f"D{index}"
    chain_position = LED_CHAIN_ORDER.index(index) + 1
    din = "RGB_DATA" if chain_position == 1 else f"RGB_CHAIN{chain_position - 1}"
    dout = "RGB_RETURN" if chain_position == 13 else f"RGB_CHAIN{chain_position}"
    out = fp_header(ref, "SK6812MINI-E", x, y, "B.Cu", "OpenMicro:SK6812MINI-E_ReverseMount", "C5149201", "SMT")
    out[6] = '    (fp_rect (start -1.8 -1.6) (end 1.8 1.6) (stroke (width 0.15) (type default)) (fill none) (layer "B.Fab"))'
    out += [
        '    (fp_rect (start -1.6 -1.4) (end 1.6 1.4) (stroke (width 0.12) (type default)) (fill none) (layer "Edge.Cuts"))',
        smd_pad(ref, "1", "5V_LED", x, y, -2.725, 0.75, 1.35, 0.82, "B.Cu"),
        smd_pad(ref, "2", dout, x, y, -2.725, -0.75, 1.35, 0.82, "B.Cu"),
        smd_pad(ref, "3", "GND", x, y, 2.725, -0.75, 1.35, 0.82, "B.Cu"),
        smd_pad(ref, "4", din, x, y, 2.725, 0.75, 1.35, 0.82, "B.Cu"),
    ]
    return finish(out)


def fp_usb(x: float, y: float) -> str:
    ref = "J1"
    out = fp_header(ref, "TYPE-C-31-M-12", x, y, "B.Cu", "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", "C165948", "SMT", "smd through_hole")
    out[6] = '    (fp_rect (start -4.6 -4.9) (end 4.6 2.2) (stroke (width 0.2) (type default)) (fill none) (layer "B.Fab"))'
    out += [npth(-2.89, -2.6, 0.65), npth(2.89, -2.6, 0.65)]
    pads = [
        ("A1","GND",-3.25),("A4","VBUS",-2.45),("A5","CC1",-1.25),("A6","USB_CONN_D+",-0.25),("A7","USB_CONN_D-",0.25),("A8",None,1.25),("A9","VBUS",2.45),("A12","GND",3.25),
        ("B1","GND",3.25),("B4","VBUS",2.45),("B5","CC2",1.75),("B6","USB_CONN_D+",0.75),("B7","USB_CONN_D-",-0.75),("B8",None,-1.75),("B9","VBUS",-2.45),("B12","GND",-3.25),
    ]
    for number, net, px in pads:
        width = 0.6 if number[-1] in "1492" else 0.3
        out.append(smd_pad(ref, number, net, x, y, px, -4.045, width, 1.45, "B.Cu"))
    for px, py, h, d in [(-4.32,-3.13,1.0,0.6),(-4.32,1.05,1.0,0.6),(4.32,-3.13,1.0,0.6),(4.32,1.05,1.0,0.6)]:
        PADS.append(Pad(ref, "SH", "GND", x+px, y+py, h, 1.6, "*.Cu", "thru_hole"))
        out.append(f'    (pad "SH" thru_hole oval (at {q(px)} {q(py)}) (size 1 1.8) (drill oval {q(d)} 1.2) (layers "*.Cu" "*.Mask"){net_clause("GND")})')
    return finish(out)


def fp_encoder(x: float, y: float) -> str:
    ref = "ENC1"
    out = fp_header(ref, "PEC11R-4215F-S0024", x, y, "F.Cu", "OpenMicro:PEC11R-4215F-S0024", "C143790", "HAND", "through_hole")
    out[6] = '    (fp_rect (start -6 -6) (end 6 6) (stroke (width 0.2) (type default)) (fill none) (layer "F.Fab"))'
    out += [
        th_pad(ref,"A","ENC_A",x,y,-2.5,7.5), th_pad(ref,"C","GND",x,y,0,7.5), th_pad(ref,"B","ENC_B",x,y,2.5,7.5),
        th_pad(ref,"S1","ENC_PRESS",x,y,-7,-2.5), th_pad(ref,"S2","GND",x,y,7,-2.5), npth(-5.6,0,2.6), npth(5.6,0,2.6),
    ]
    return finish(out)


def fp_interconnect(reference: str) -> str:
    connector = DATA["interconnect"]["connectors"][reference]
    placement = connector["placement"]
    x, y = placement["x_mm"], placement["y_mm"]
    layer = placement["layer"]
    rotation = placement["rotation_deg"]
    out = fp_header(
        reference,
        connector["mpn"],
        x,
        y,
        layer,
        connector["footprint"],
        "GLOBAL",
        "SMT",
        rotation=rotation,
    )
    fab_layer = "B.Fab" if layer.startswith("B.") else "F.Fab"
    out[6] = f'    (fp_rect (start -3 -1.8) (end 3 1.8) (stroke (width 0.12) (type default)) (fill none) (layer "{fab_layer}"))'
    for pin in connector["pins"]:
        number = pin["number"]
        if number <= 12:
            px, py = -2.2 + (number - 1) * 0.4, -1.15
        else:
            px, py = 2.2 - (number - 13) * 0.4, 1.15
        out.append(
            smd_pad(
                reference,
                str(number),
                pin["net"],
                x,
                y,
                px,
                py,
                0.25,
                0.8,
                layer,
                footprint_rotation=rotation,
            )
        )
    return finish(out)


def fp_side_led(item: dict[str, object]) -> str:
    reference = str(item["reference"])
    x, y = item["center_mm"]
    side = str(item["side"])
    rotation = {"front": 0, "right": 90, "rear": 180, "left": 270}[side]
    index = int(reference[1:])
    din = "RGB_RETURN" if index == 14 else f"RGB_SIDE{index - 14}"
    dout = f"RGB_SIDE{index - 13}"
    out = fp_header(
        reference,
        "SK6812MINI-E side-facing",
        x,
        y,
        "F.Cu",
        "OpenMicro:SK6812MINI-E_SideEmitter",
        "C5149201",
        "SMT",
        rotation=rotation,
    )
    out[6] = '    (fp_rect (start -1.8 -1.6) (end 1.8 1.6) (stroke (width 0.15) (type default)) (fill none) (layer "F.Fab"))'
    out += [
        smd_pad(reference, "1", "5V_LED", x, y, -1.1, 0.75, 1.0, 0.8, "F.Cu", footprint_rotation=rotation),
        smd_pad(reference, "2", dout, x, y, -1.1, -0.75, 1.0, 0.8, "F.Cu", footprint_rotation=rotation),
        smd_pad(reference, "3", "GND", x, y, 1.1, -0.75, 1.0, 0.8, "F.Cu", footprint_rotation=rotation),
        smd_pad(reference, "4", din, x, y, 1.1, 0.75, 1.0, 0.8, "F.Cu", footprint_rotation=rotation),
    ]
    return finish(out)


def fp_switches(x_slide: float, y_slide: float, x_reset: float, y_reset: float) -> list[str]:
    slide = fp_chip("SW13", "PCM12SMTR", "Button_Switch_SMD:SW_SPDT_PCM12", x_slide, y_slide,
                    [("1","CHG_SYS",-2,0),("2","SYS_SW",0,0),("3",None,2,0)], "C221841", pad_size=(1.5,1.8), body=(7,3.5))
    reset = fp_chip("SW14", "EVQP7A01P", "OpenMicro:EVQP7A01P", x_reset, y_reset,
                    [("1","RESET",-2.4,0),("2","GND",2.4,0)], "C79167", pad_size=(1.4,1.4), body=(4.7,4.7))
    return [slide, reset]


def fp_tagconnect(x: float, y: float) -> str:
    ref = "J3"
    out = fp_header(ref, "TC2030-NL", x, y, "B.Cu", "Connector:Tag-Connect_TC2030-IDC-NL_2x03_P1.27mm_Vertical", "DNP", "DNP", "exclude_from_pos_files")
    out[6] = '    (fp_rect (start -3.2 -2.5) (end 3.2 2.5) (stroke (width 0.15) (type default)) (fill none) (layer "B.Fab"))'
    pin_nets = ["VDD","SWDIO","GND","SWCLK","RESET","GND"]
    for index, net in enumerate(pin_nets):
        px = -0.635 if index % 2 == 0 else 0.635
        py = (index // 2 - 1) * 1.27
        PADS.append(Pad(ref,str(index+1),net,x+px,y+py,0.75,0.75,"*.Cu","thru_hole"))
        solid_zone = " (zone_connect 2)" if net == "GND" else ""
        out.append(f'    (pad "{index+1}" thru_hole circle (at {q(px)} {q(py)}) (size 0.75 0.75) (drill 0.4) (layers "*.Cu" "*.Mask"){solid_zone}{net_clause(net)})')
    out += [npth(-2.54,0,0.8), npth(2.54,0,0.8)]
    return finish(out)


def add_testpoint(ref: str, net: str, x: float, y: float, layer: str = "B.Cu", label: str | None = None) -> str:
    out = fp_header(ref, label or net, x, y, layer, "TestPoint:TestPoint_Pad_D1.0mm", "DNP", "DNP", "exclude_from_pos_files exclude_from_bom")
    out[6] = out[6].replace("-2 -2", "-0.7 -0.7").replace("2 2", "0.7 0.7")
    out.append(smd_pad(ref,"1",net,x,y,0,0,1.0,1.0,layer,"circle",paste=False))
    return finish(out)




def pcb(board_id: str) -> str:
    PADS.clear(); ROUTE_SEGMENTS.clear(); ROUTE_VIAS.clear(); ROUTE_MICROVIAS.clear(); ROTATIONS.clear(); POSITIONS.clear()
    if board_id not in DATA["boards"]:
        raise RuntimeError(f"unknown board id: {board_id}")
    b = DATA["boards"][board_id]
    rf = b["antenna_keepout"]
    x0 = b.get("origin_x_mm", 0.0)
    y0 = b.get("origin_y_mm", 0.0)
    x1 = x0 + b["width_mm"]
    y1 = y0 + b["height_mm"]
    radius = b["corner_radius_mm"]
    corner_mid = radius / math.sqrt(2)
    edge = '(stroke (width 0.1) (type default)) (layer "Edge.Cuts")'
    out = [
        '(kicad_pcb (version 20240108) (generator open_micro_generate)',
        '  (general (thickness 1.6))',
        '  (paper "A4")',
        '  (layers',
        '    (0 "F.Cu" signal)', '    (2 "In1.Cu" power "GND plane")', '    (4 "In2.Cu" power "power and slow-signal plane")', '    (31 "B.Cu" signal)',
        '    (34 "B.Paste" user)', '    (35 "F.Paste" user)',
        '    (36 "B.SilkS" user "b.silkscreen")', '    (37 "F.SilkS" user "f.silkscreen")',
        '    (38 "B.Mask" user)', '    (39 "F.Mask" user)',
        '    (44 "Edge.Cuts" user)', '  )',
        '  (setup (pad_to_mask_clearance 0))',
    ]
    for name, index in NET.items(): out.append(f'  (net {index} "{name}")')
    # Rounded outline is concentric with the enclosure cavity, leaving 0.75 mm
    # nominal radial clearance at every edge and corner.
    out += [
        f'  (gr_line (start {q(x0 + radius)} {q(y0)}) (end {q(x1 - radius)} {q(y0)}) {edge})',
        f'  (gr_arc (start {q(x1 - radius)} {q(y0)}) (mid {q(x1 - radius + corner_mid)} {q(y0 + radius - corner_mid)}) (end {q(x1)} {q(y0 + radius)}) {edge})',
        f'  (gr_line (start {q(x1)} {q(y0 + radius)}) (end {q(x1)} {q(y1 - radius)}) {edge})',
        f'  (gr_arc (start {q(x1)} {q(y1 - radius)}) (mid {q(x1 - radius + corner_mid)} {q(y1 - radius + corner_mid)}) (end {q(x1 - radius)} {q(y1)}) {edge})',
        f'  (gr_line (start {q(x1 - radius)} {q(y1)}) (end {q(x0 + radius)} {q(y1)}) {edge})',
        f'  (gr_arc (start {q(x0 + radius)} {q(y1)}) (mid {q(x0 + radius - corner_mid)} {q(y1 - radius + corner_mid)}) (end {q(x0)} {q(y1 - radius)}) {edge})',
        f'  (gr_line (start {q(x0)} {q(y1 - radius)}) (end {q(x0)} {q(y0 + radius)}) {edge})',
        f'  (gr_arc (start {q(x0)} {q(y0 + radius)}) (mid {q(x0 + radius - corner_mid)} {q(y0 + radius - corner_mid)}) (end {q(x0 + radius)} {q(y0)}) {edge})',
        f'  (gr_rect (start {q(rf["x_mm"])} {q(rf["y_mm"])}) (end {q(rf["x_mm"] + rf["width_mm"])} {q(rf["y_mm"] + rf["height_mm"])}) (stroke (width 0.2) (type dash_dot)) (fill none) (layer "Dwgs.User"))',
        f'  (gr_text "OPEN MICRO 1.0 / {b["name"]}" (at 48 {5 if board_id == "sister" else 91}) (layer "F.SilkS") (effects (font (size 1.1 1.1) (thickness 0.18))))',
        '  (gr_text "ANTENNA / ALL-LAYER NO COPPER" (at 66 92.5) (layer "F.SilkS") (effects (font (size 0.65 0.65) (thickness 0.11))))',
    ]
    fps: list[str] = []
    # Controls and their reverse-mount status LEDs.
    for index, (x, y) in enumerate(MECHANICAL_LAYOUT["fasteners"]["centers"], 1):
        fps.append(fp_mounting_hole(f"H{index}", x, y))
    mx_controls = [item for item in MECHANICAL_LAYOUT["controls"] if item["kind"] in ("mx", "mx-2u")]
    led_centers = MECHANICAL_LAYOUT["rgb_led_centers"]
    for index, control in enumerate(mx_controls, 1):
        x, y = control["pcb_center"]
        led_x, led_y = led_centers[index - 1]
        socket_rotation = control.get("socket_rotation_deg", 0)
        fps.append(fp_hotswap(index, x, y, socket_rotation))
        fps.append(fp_led(index, led_x, led_y))
    encoder = next(item for item in MECHANICAL_LAYOUT["controls"] if item["kind"] == "encoder")
    fps += [
        fp_encoder(*encoder["pcb_center"]),
        fp_module(66.25, 85.75, 180),
        fp_usb(48, 91.2),
        fp_interconnect("JTOP"),
        fp_interconnect("JBOT"),
    ]
    fps.append(fp_led(13, *led_centers[12]))
    fps += [fp_side_led(item) for item in DATA["leds"]["side_emitters"]]
    component_envelopes = {item["name"]: item for item in MECHANICAL_LAYOUT["component_envelopes"]}
    slide_x, slide_y, _ = component_envelopes["power switch"]["center"]
    reset_x, reset_y, _ = component_envelopes["bottom reset switch"]["center"]
    fps += fp_switches(slide_x, slide_y, reset_x, reset_y)
    fps += [fp_tagconnect(88,72)]
    # Battery connector, pin 1 explicitly BAT+.
    j2_x, j2_y, _ = component_envelopes["battery connector"]["center"]
    j2 = fp_header("J2","S2B-PH-K-S(LF)(SN)",j2_x,j2_y,"B.Cu","Connector_JST:JST_PH_S2B-PH-K_1x02_P2.00mm_Horizontal","C173752","HAND","through_hole")
    j2[6] = '    (fp_rect (start -3 -3) (end 3 3) (stroke (width 0.2) (type default)) (fill none) (layer "B.Fab"))'
    j2 += [th_pad("J2","1","BAT",j2_x,j2_y,-1,0,1.8,1.0,"rect"), th_pad("J2","2","GND",j2_x,j2_y,1,0)]
    fps.append(finish(j2))
    # Charger block: BQ24074 RGT16 pin mapping from TI datasheet table 7-1.
    qfn_pins = [("1","CHG_TS",-1.75,-0.75),("2","BAT",-1.75,-0.25),("3","BAT",-1.75,0.25),("4","GND",-1.75,0.75),
                ("5","CHG_MODE1",-0.75,1.75),("6","CHG_MODE0",-0.25,1.75),("7","CHG_PGOOD",0.25,1.75),("8","GND",0.75,1.75),
                ("9","CHG_STATUS",1.75,0.75),("10","CHG_SYS",1.75,0.25),("11","CHG_SYS",1.75,-0.25),("12","CHG_ILIM",1.75,-0.75),
                ("13","VBUS_FUSED",0.75,-1.75),("14",None,0.25,-1.75),("15",None,-0.25,-1.75),("16","CHG_ISET",-0.75,-1.75),("17","GND",0,0)]
    fps.append(fp_chip("U2","BQ24074RGTR","Package_DFN_QFN:VQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm",67,48,qfn_pins,"C54313",pad_size=(0.8,0.35),body=(3,3),radial_pads=True,ep_size=(1.68,1.68)))
    # Programming and thermistor resistors flank the charger in the open inter-key channel.
    fps += [
        fp_2pad("R4","3.16k 1% ILIM","Resistor_SMD:R_0402_1005Metric",70.25,47.25,"CHG_ILIM","GND","C163466"),
        fp_2pad("R3","3.6k 1% ISET","Resistor_SMD:R_0402_1005Metric",64.5,43.5,"GND","CHG_ISET","C25891"),
        fp_2pad("R5","10k TS","Resistor_SMD:R_0402_1005Metric",62.5,46,"GND","CHG_TS","C25744"),
    ]
    # Fused USB input and decoupling.
    fps += [
        fp_2pad("F1","SMD1206P075TF","Fuse:Fuse_1206_3216Metric",34,92,"VBUS","VBUS_FUSED","C20987",size=(1.8,1.6),pitch=2.2),
        fp_2pad("C1","4.7uF VBUS local","Capacitor_SMD:C_0402_1005Metric",67.75,44.25,"VBUS_FUSED","GND","C23733",rotation=90),
        fp_2pad("C3","22uF SYS","Capacitor_SMD:C_1206_3216Metric",70.5,44.5,"CHG_SYS","GND","C5672",size=(1.8,1.6),pitch=2.2,rotation=90),
        fp_2pad("C31","22uF SYS bulk","Capacitor_SMD:C_1206_3216Metric",28,89,"SYS_SW","GND","C5672",size=(1.8,1.6),pitch=2.2),
        fp_2pad("C35","4.7uF BAT local","Capacitor_SMD:C_0402_1005Metric",62.5,49,"GND","BAT","C23733"),
    ]
    # Boost regulator and load switch around the LED rail.
    fps += [
        fp_chip("U3","TPS61023DRLR","Package_TO_SOT_SMD:SOT-563",83,87,[("1","BOOST_FB",-0.7,-0.5),("2","LED_EN",-0.7,0),("3","SYS_SW",-0.7,0.5),("4","GND",0.7,0.5),("5","BOOST_SW",0.7,0),("6","5V_RAW",0.7,-0.5)],"C919459",pad_size=(0.55,0.35),body=(1.6,1.6)),
        fp_2pad("L2","XAL4020-102MEC 1uH","OpenMicro:XAL4020",88,87,"SYS_SW","BOOST_SW","C4555951",size=(2.0,3.2),pitch=3.0),
        fp_2pad("C9","22uF boost in","Capacitor_SMD:C_1206_3216Metric",91,83.5,"SYS_SW","GND","C5672",size=(1.8,1.6),pitch=2.2),
        fp_2pad("C10","22uF boost out","Capacitor_SMD:C_1206_3216Metric",89,90,"5V_RAW","GND","C5672",layer="F.Cu",size=(1.8,1.6),pitch=2.2),
        fp_2pad("R16","750k boost high","Resistor_SMD:R_0805_2012Metric",85,92.5,"5V_RAW","BOOST_FB","C25642",size=(1.4,1.0),pitch=2.0),
        fp_2pad("R17","100k boost low","Resistor_SMD:R_0402_1005Metric",85,90,"BOOST_FB","GND","C25741"),
        fp_2pad("C11","12pF feed-forward","Capacitor_SMD:C_0402_1005Metric",88,90,"5V_RAW","BOOST_FB","C1547"),
        fp_chip("U6","TPS22919DCKR","Package_TO_SOT_SMD:SOT-363_SC-70-6",89,42,[("1","5V_RAW",-1,-0.65),("2","GND",-1,0),("3","LED_EN",-1,0.65),("4",None,1,0.65),("5","5V_LED",1,0),("6","5V_LED",1,-0.65)],"C2149796",pad_size=(0.8,0.45),body=(2,2.1)),
    ]
    # Level shifter and touch controller.
    fps += [
        fp_chip("U4","SN74AHCT1G125DBVR","Package_TO_SOT_SMD:SOT-23-5",36,70,[("1","GND",-1.1,-0.95),("2","RGB_LV",-1.1,0),("3","GND",-1.1,0.95),("4","RGB_5V_PRE",1.1,0.7),("5","5V_LED",1.1,-0.7)],"C7484",pad_size=(0.9,0.55),body=(2.8,2.8)),
        fp_2pad("R9","330R RGB","Resistor_SMD:R_0402_1005Metric",32,73,"RGB_DATA","RGB_5V_PRE","C25104"),
        fp_chip("U5","AT42QT1010-TSHR","Package_TO_SOT_SMD:SOT-23-6",6.5,69.5,[("1","TOUCH",-1.1,-0.9),("2","GND",-1.1,0),("3","TOUCH_SNSK",-1.1,0.9),("4","TOUCH_SNS",1.1,0.9),("5","VDD",1.1,0),("6","GND",1.1,-0.9)],"C74512",pad_size=(0.9,0.55),body=(2.8,3.0)),
        fp_2pad("C14","10nF Cs","Capacitor_SMD:C_0402_1005Metric",6.5,73,"TOUCH_SNS","TOUCH_SNSK","C15195"),
        fp_2pad("R8","4.7k touch series","Resistor_SMD:R_0402_1005Metric",6.5,76,"TOUCH_SNSK","TOUCH_OUT","C25900"),
        fp_2pad("C16","1uF touch","Capacitor_SMD:C_0402_1005Metric",6.5,79,"VDD","GND","C52923"),
    ]
    # Fourteen-millimeter segmented touch ring around the reverse-mount LED
    # aperture. Three omitted left segments form a wide routing corridor for
    # the four LED conductors trapped inside the all-layer touch keepout.
    touch_ref="J4"; tx=19.425; ty=76.575
    touch = fp_header(touch_ref,"CAP_TOUCH_RING",tx,ty,"F.Cu","OpenMicro:Touch_Ring_14mm","DNP","DNP","exclude_from_pos_files exclude_from_bom")
    touch[6] = '    (fp_circle (center 0 0) (end 7 0) (stroke (width 0.2) (type default)) (fill none) (layer "F.Fab"))'
    for idx in (*range(5), *range(8, 12)):
        angle=idx*30; rad=math.radians(angle); px=5.5*math.cos(rad); py=5.5*math.sin(rad)
        touch.append(smd_pad(touch_ref,"1","TOUCH_OUT",tx,ty,px,py,2.4,1.8,"F.Cu",rotation=angle+90,register=idx == 0,paste=False))
    fps.append(finish(touch))
    # USB ESD beside the receptacle; symmetric via pairs move the protected
    # differential pair to F.Cu over the continuous In1.Cu ground plane.
    fps += [
        fp_chip("D22","USBLC6-2SC6","Package_TO_SOT_SMD:SOT-23-6",45.8,84.5,[("1","USB_CONN_D+",-1.1,-0.9),("2","GND",-1.1,0),("3","USB_CONN_D-",-1.1,0.9),("4","USB_D-",1.1,0.9),("5","VBUS",1.1,0),("6","USB_D+",1.1,-0.9)],"C7519",pad_size=(0.9,0.55),body=(2.8,3),rotation=90),
        fp_2pad("R1","5.1k CC1","Resistor_SMD:R_0402_1005Metric",34,89,"CC1","GND","C25905"),
        fp_2pad("R2","5.1k CC2","Resistor_SMD:R_0402_1005Metric",56,88.5,"CC2","GND","C25905"),
    ]
    # USB/slide automatic power-on without any VBUS-to-system backfeed path.
    fps += [
        fp_chip("Q1","BC856A PNP","Package_TO_SOT_SMD:SOT-23",15,90,[("1","PWR_BASE",-1,-0.8),("2","CHG_SYS",-1,0.8),("3","SYS_SW",1,0)],"C8579",pad_size=(0.9,0.6),body=(2.8,2.8)),
        fp_chip("Q2","MMBT3904 NPN","Package_TO_SOT_SMD:SOT-23",20,90,[("1","USB_AUTO",-1,-0.8),("2","GND",-1,0.8),("3","PWR_BASE",1,0)],"C20526",pad_size=(0.9,0.6),body=(2.8,2.8)),
        fp_2pad("R14","47k USB auto base","Resistor_SMD:R_0402_1005Metric",25,90,"VBUS","USB_AUTO","C25792"),
        fp_2pad("R15","100k PNP off","Resistor_SMD:R_0402_1005Metric",15,92.5,"CHG_SYS","PWR_BASE","C25741"),
        fp_2pad("R13","100k NPN off","Resistor_SMD:R_0402_1005Metric",20,92.5,"USB_AUTO","GND","C25741"),
    ]
    # Module support: low-frequency crystal, high-voltage DCDC inductor, and local decoupling.
    fps += [
        fp_2pad("Y1","Q13FC13500004 32.768kHz","Crystal:Crystal_SMD_3215-2Pin_3.2x1.5mm",62,72.5,"XL1","XL2","C32346",size=(1.1,1.3),pitch=2.2),
        fp_2pad("L1","NLCV32T-100K-EF 10uH","Inductor_SMD:L_1210_3225Metric",69,72.5,"DCCH","VDD","C250231",size=(1.8,1.8),pitch=2.2),
        fp_2pad("C8","10uF VDD","Capacitor_SMD:C_0402_1005Metric",66,72.5,"VDD","GND","C15525"),
        fp_2pad("C4","1uF SYS","Capacitor_SMD:C_0402_1005Metric",76,80,"SYS_SW","GND","C52923"),
        fp_2pad("C5","4.7uF SYS","Capacitor_SMD:C_0402_1005Metric",87,80,"SYS_SW","GND","C23733"),
        fp_2pad("C17","4.7uF SYS","Capacitor_SMD:C_0402_1005Metric",31,91,"SYS_SW","GND","C23733"),
        fp_2pad("C6","20pF XL1","Capacitor_SMD:C_0402_1005Metric",60,74.5,"XL1","GND","C1554"),
        fp_2pad("C7","20pF XL2","Capacitor_SMD:C_0402_1005Metric",64,74.5,"XL2","GND","C1554"),
    ]
    # Status pull-ups, charger mode defaults, battery divider.
    fps += [
        fp_2pad("R10","100k CHG pullup","Resistor_SMD:R_0402_1005Metric",89,64,"VDD","CHG_STATUS","C25741"),
        fp_2pad("R11","100k PGOOD pullup","Resistor_SMD:R_0402_1005Metric",89,66.5,"VDD","CHG_PGOOD","C25741"),
        fp_2pad("R12","10k EN1 default","Resistor_SMD:R_0402_1005Metric",84,66,"CHG_MODE0","GND","C25744"),
        fp_2pad("R6","1M battery high","Resistor_SMD:R_0402_1005Metric",87,58,"BAT","BAT_SENSE","C26083"),
        fp_2pad("R7","330k battery low","Resistor_SMD:R_0402_1005Metric",87,61,"BAT_SENSE","GND","C25778"),
    ]
    # One local 100 nF bypass per IC/module/LED power tap; references match the sourced BOM.
    bypass_xy = [
        (57,72.5),(25,92.5),(9.5,69.5),(87,83),(39,67),(89.5,38),
        (31,26),(50,26),(12,45),(31,45),(50,45),(72,40),(12,64),
        (31,64),(50,64),(69,64),(40,70),(69,70),(9,83),
    ]
    bypass_refs = [12,13,15,18,19,20,21,22,23,24,25,26,27,28,29,30,32,33,44]
    rails = {
        12: "VDD", 13: "SYS_SW", 15: "VDD", 18: "SYS_SW",
        19: "5V_LED", 20: "5V_RAW",
        **{led_ref: "5V_LED" for led_ref in (*range(21, 31), 32, 33, 44)},
    }
    for ref_num, (x,y) in zip(bypass_refs, bypass_xy):
        fps.append(fp_2pad(f"C{ref_num}","100nF","Capacitor_SMD:C_0402_1005Metric",x,y,rails[ref_num],"GND","C1525"))
    fps.append(fp_2pad("C34","100nF","Capacitor_SMD:C_0402_1005Metric",42,66,"5V_LED","GND","C1525"))
    side_bypass_xy = [(32, 7.3), (64, 7.3), (88.2, 32), (84, 63), (77, 91), (29, 87), (10.5, 72), (10, 35)]
    for offset, (x, y) in enumerate(side_bypass_xy, 36):
        fps.append(fp_2pad(f"C{offset}","100nF","Capacitor_SMD:C_0402_1005Metric",x,y,"5V_LED","GND","C1525"))
    testpoint_xy = {
        "top": [(30 + index * 4, 12) for index in range(len(DATA["test_points"]["top"]))],
        "sister": [(10 + (index % 8) * 6, 84 - (index // 8) * 4) for index in range(len(DATA["test_points"]["sister"]))],
    }
    for current_board, records in DATA["test_points"].items():
        for record, (x, y) in zip(records, testpoint_xy[current_board]):
            fps.append(add_testpoint(record["reference"], record["net"], x, y, layer="F.Cu", label=record["label"]))
    bom_refs = {
        ref
        for group in DATA["bom_groups"]
        if group["board"] == board_id
        for ref in group["refs"]
    }
    allowed_refs = bom_refs | {f"H{index}" for index in range(1, 5)}
    allowed_refs |= {record["reference"] for record in DATA["test_points"][board_id]}
    if board_id == "top":
        allowed_refs.add("J4")
    def footprint_reference(text: str) -> str:
        match = re.search(r'\(property "Reference" "([^"]+)"', text)
        if not match:
            raise RuntimeError("generated footprint lacks a reference")
        return match.group(1)
    fps = [footprint for footprint in fps if footprint_reference(footprint) in allowed_refs]
    PADS[:] = [pad for pad in PADS if pad.ref in allowed_refs]
    POSITIONS_copy = {ref: value for ref, value in POSITIONS.items() if ref in allowed_refs}
    ROTATIONS_copy = {ref: value for ref, value in ROTATIONS.items() if ref in allowed_refs}
    POSITIONS.clear(); POSITIONS.update(POSITIONS_copy)
    ROTATIONS.clear(); ROTATIONS.update(ROTATIONS_copy)
    BOARD_PADS[board_id] = list(PADS)
    BOARD_POSITIONS[board_id] = dict(POSITIONS)
    BOARD_ROTATIONS[board_id] = dict(ROTATIONS)
    out += fps
    # Fabrication routing is reviewed source data, separate from component
    # placement so every released trace and via remains deterministic.
    load_routes(board_id)
    out += emit_routes()
    out += ground_zones_and_keepouts(board_id)
    out.append(")")
    return "\n".join(out) + "\n"



def load_routes(board_id: str) -> None:
    """Load one board's reviewed route view from hardware/routes.json."""
    if ROUTES.get("schema") != 2 or ROUTES.get("identity") != ["board_id", "reference"]:
        raise RuntimeError("unsupported hardware route schema")
    if ROUTES.get("segment_fields") != ["net", "layer", "x1_mm", "y1_mm", "x2_mm", "y2_mm", "width_mm"]:
        raise RuntimeError("hardware route segment fields differ")
    if ROUTES.get("via_fields") != ["net", "x_mm", "y_mm", "diameter_mm", "drill_mm"]:
        raise RuntimeError("hardware route via fields differ")
    if ROUTES.get("microvia_fields") != ["net", "x_mm", "y_mm", "diameter_mm", "drill_mm", "start_layer", "end_layer"]:
        raise RuntimeError("hardware route microvia fields differ")
    route_set = ROUTES["boards"][board_id]
    include_nets = set(route_set.get("include_nets", ()))
    exclude_nets = set(route_set.get("exclude_nets", ()))
    renames = route_set.get("net_renames", {})

    def selected(net: str) -> bool:
        return (not include_nets or net in include_nets) and net not in exclude_nets

    segments = [
        (renames.get(item[0], item[0]), *item[1:])
        for item in ROUTES["segments"]
        if selected(item[0])
    ]
    segments += [tuple(item) for item in route_set["extra_segments"]]
    vias = [
        (renames.get(item[0], item[0]), *item[1:])
        for item in ROUTES["vias"]
        if selected(item[0])
    ]
    vias += [tuple(item) for item in route_set["extra_vias"]]
    microvias = [tuple(item) for item in route_set.get("extra_microvias", ())]
    bad_nets = {item[0] for item in (*segments, *vias, *microvias)} - NET.keys()
    bad_layers = {item[1] for item in segments} - {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"}
    bad_microvia_layers = {layer for item in microvias for layer in item[5:]} - {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"}
    if bad_nets or bad_layers or bad_microvia_layers:
        raise RuntimeError(f"invalid routed geometry: nets={sorted(bad_nets)}, layers={sorted(bad_layers | bad_microvia_layers)}")
    ROUTE_SEGMENTS.extend(segments)
    ROUTE_VIAS.extend(vias)
    ROUTE_MICROVIAS.extend(microvias)



def emit_routes() -> list[str]:
    out=[]
    for net,layer,x1,y1,x2,y2,width in ROUTE_SEGMENTS:
        if abs(x1-x2)<1e-6 and abs(y1-y2)<1e-6: continue
        out.append(f'  (segment (start {qr(x1)} {qr(y1)}) (end {qr(x2)} {qr(y2)}) (width {qr(width)}) (layer "{layer}") (net {NET[net]}))')
    for net,x,y,size,drill in ROUTE_VIAS:
        out.append(f'  (via (at {qr(x)} {qr(y)}) (size {qr(size)}) (drill {qr(drill)}) (layers "F.Cu" "B.Cu") (net {NET[net]}))')
    for net,x,y,size,drill,start_layer,end_layer in ROUTE_MICROVIAS:
        out.append(f'  (via micro (at {qr(x)} {qr(y)}) (size {qr(size)}) (drill {qr(drill)}) (layers "{start_layer}" "{end_layer}") (net {NET[net]}))')
    return out


def ground_zones_and_keepouts(board_id: str) -> list[str]:
    out=[]
    board = DATA["boards"][board_id]
    x0 = board.get("origin_x_mm", 0.0) + 0.3
    y0 = board.get("origin_y_mm", 0.0) + 0.3
    x1 = board.get("origin_x_mm", 0.0) + board["width_mm"] - 0.3
    y1 = board.get("origin_y_mm", 0.0) + board["height_mm"] - 0.3
    polygon = f"(xy {q(x0)} {q(y0)}) (xy {q(x1)} {q(y0)}) (xy {q(x1)} {q(y1)}) (xy {q(x0)} {q(y1)})"
    out.append(f'  (zone (net {NET["5V_LED"]}) (net_name "5V_LED") (layer "In2.Cu") (hatch edge 0.5) (connect_pads (clearance 0.2)) (min_thickness 0.15) (fill yes (thermal_gap 0.25) (thermal_bridge_width 0.25)) (polygon (pts {polygon})))')
    for layer,clearance in [("In1.Cu",0.2),("F.Cu",0.25),("B.Cu",0.25)]:
        out.append(f'  (zone (net {NET["GND"]}) (net_name "GND") (layer "{layer}") (hatch edge 0.5) (connect_pads (clearance {clearance})) (min_thickness 0.15) (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3)) (polygon (pts {polygon})))')
    rf = board["antenna_keepout"]
    rf_x0, rf_y0 = rf["x_mm"], rf["y_mm"]
    rf_x1, rf_y1 = rf_x0 + rf["width_mm"], rf_y0 + rf["height_mm"]
    out.append(
        f'  (zone (net 0) (net_name "") (layers "F.Cu" "In1.Cu" "In2.Cu" "B.Cu") '
        f'(hatch edge 0.5) (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) '
        f'(copperpour not_allowed) (footprints allowed)) '
        f'(polygon (pts (xy {q(rf_x0)} {q(rf_y0)}) (xy {q(rf_x1)} {q(rf_y0)}) '
        f'(xy {q(rf_x1)} {q(rf_y1)}) (xy {q(rf_x0)} {q(rf_y1)}))))'
    )
    if board_id == "top":
        touch_rects = [
            (10.425, 67.575, 16.425, 73.575),
            (10.425, 79.575, 16.425, 85.575),
            (22.425, 67.575, 28.425, 85.575),
            (16.425, 67.575, 22.425, 73.575),
            (16.425, 79.575, 22.425, 85.575),
        ]
        for tx0, ty0, tx1, ty1 in touch_rects:
            points = (
                f'(xy {q(tx0)} {q(ty0)}) (xy {q(tx1)} {q(ty0)}) '
                f'(xy {q(tx1)} {q(ty1)}) (xy {q(tx0)} {q(ty1)})'
            )
            out.append(
                f'  (zone (net 0) (net_name "") (layer "F.Cu") (hatch edge 0.5) '
                f'(keepout (tracks allowed) (vias not_allowed) (pads allowed) '
                f'(copperpour not_allowed) (footprints allowed)) (polygon (pts {points})))'
            )
            out.append(
                f'  (zone (net 0) (net_name "") (layers "B.Cu" "In1.Cu" "In2.Cu") '
                f'(hatch edge 0.5) (keepout (tracks not_allowed) (vias not_allowed) '
                f'(pads allowed) (copperpour not_allowed) (footprints allowed)) '
                f'(polygon (pts {points})))'
            )
    return out

def component_values() -> dict[str, str]:
    result: dict[str, str] = {}
    for group in DATA["bom_groups"]:
        for ref in group["refs"]:
            result[ref] = group["value"]
    return result




def native_schematic(board_id: str) -> str:
    """Generate one board's self-contained native KiCad schematic."""
    values = component_values()
    footprints = {
        ref: group["footprint"]
        for group in DATA["bom_groups"]
        for ref in group["refs"]
    }
    pads_by_ref: dict[str, list[Pad]] = {}
    seen: set[tuple[str, str, str | None]] = set()
    for pad in BOARD_PADS[board_id]:
        key = (pad.ref, pad.number, pad.net)
        if key in seen:
            continue
        seen.add(key)
        pads_by_ref.setdefault(pad.ref, []).append(pad)

    def natural(value: str) -> tuple[str, int, str]:
        prefix = value.rstrip("0123456789")
        suffix = value[len(prefix):]
        return prefix, int(suffix or 0), value

    def effects(size: float = 1.27, *, hide: bool = False, justify: str = "") -> str:
        hidden = " (hide yes)" if hide else ""
        alignment = f" (justify {justify})" if justify else ""
        return f'(effects (font (size {q(size)} {q(size)})){alignment}{hidden})'

    def property_record(name: str, value: str, x: float, y: float, *, hide: bool = False) -> str:
        value = value.replace("\\", "/").replace('"', "'")
        hidden = " (hide yes)" if hide else ""
        return (
            f'    (property "{name}" "{value}" (at {q(x)} {q(y)} 0)'
            f" (show_name no) (do_not_autoplace no){hidden} {effects(hide=False)})"
        )

    root_uuid = uid(f"schematic-root-{board_id}")
    lines = [
        "(kicad_sch",
        "  (version 20260306)",
        '  (generator "open_micro_generate")',
        '  (generator_version "1.0")',
        f'  (uuid "{root_uuid}")',
        '  (paper "A2")',
        "  (title_block",
        f'    (title "Open Micro / {DATA["boards"][board_id]["name"]}")',
        '    (date "2026-07-28")',
        '    (rev "1.0 two-board exposed-PCB")',
        '    (company "Open Micro Contributors")',
        '    (comment 1 "CERN-OHL-S-2.0 / generated source-complete manufacturing schematic")',
        '    (comment 2 "Passive fitted-part symbols preserve exact PCB pad numbers and named nets")',
        "  )",
        "  (lib_symbols",
    ]
    pin_counts = sorted({len(pads) for pads in pads_by_ref.values()})
    for pin_count in pin_counts:
        name = f"OpenMicro_Conn_01x{pin_count:02d}"
        first_y = -(pin_count - 1) * 1.27
        last_y = -first_y
        lines += [
            f'    (symbol "OpenMicro:{name}"',
            "      (pin_names (offset 1.016) (hide yes))",
            "      (exclude_from_sim no) (in_bom yes) (on_board yes) (in_pos_files yes)",
            "      (duplicate_pin_numbers_are_jumpers no)",
            f'      (property "Reference" "J" (at 0 {q(first_y - 3.81)} 0) (show_name no) (do_not_autoplace no) {effects()})',
            f'      (property "Value" "{name}" (at 0 {q(last_y + 3.81)} 0) (show_name no) (do_not_autoplace no) {effects()})',
            f'      (property "Footprint" "" (at 0 0 0) (show_name no) (do_not_autoplace no) (hide yes) {effects()})',
            f'      (property "Datasheet" "~" (at 0 0 0) (show_name no) (do_not_autoplace no) (hide yes) {effects()})',
            f'      (property "Description" "Open Micro fitted component with PCB-authoritative passive pins" (at 0 0 0) (show_name no) (do_not_autoplace no) (hide yes) {effects()})',
            f'      (symbol "{name}_1_1"',
            f"        (rectangle (start -1.27 {q(first_y - 1.27)}) (end 1.27 {q(last_y + 1.27)})",
            "          (stroke (width 0.254) (type default)) (fill (type background)))",
        ]
        for index in range(pin_count):
            pin_y = first_y + index * 2.54
            lines += [
                f"        (pin passive line (at -5.08 {q(pin_y)} 0) (length 3.81)",
                f'          (name "Pin_{index + 1}" {effects()})',
                f'          (number "{index + 1}" {effects()}))',
            ]
        lines += ["      )", "      (embedded_fonts no)", "    )"]
    lines.append("  )")

    no_connects: list[str] = []
    wires: list[str] = []
    labels: list[str] = []
    symbols: list[str] = []
    column_y = [25.4] * 8
    for ref in sorted(pads_by_ref, key=natural):
        pads = sorted(pads_by_ref[ref], key=lambda pad: natural(pad.number))
        pin_count = len(pads)
        if not 1 <= pin_count <= 50:
            raise RuntimeError(f"{ref} has unsupported schematic pin count {pin_count}")
        column = min(range(len(column_y)), key=column_y.__getitem__)
        x = 22.86 + column * 49.53
        first_y = column_y[column]
        center_y = first_y + (pin_count - 1) * 1.27
        column_y[column] += max(19.05, pin_count * 2.54 + 7.62)
        symbol_uuid = uid("native-sch-symbol-" + ref)
        value = values.get(ref, ref)
        footprint = footprints.get(ref, "TestPoint:TestPoint_Pad_D1.0mm" if ref.startswith("TP") else "")
        record = [
            "  (symbol",
            f'    (lib_id "OpenMicro:OpenMicro_Conn_01x{pin_count:02d}")',
            f"    (at {q(x)} {q(center_y)} 0)",
            "    (unit 1) (body_style 1) (exclude_from_sim no)",
            "    (in_bom yes) (on_board yes) (in_pos_files yes) (dnp no)",
            f'    (uuid "{symbol_uuid}")',
            property_record("Reference", ref, x + 2.54, first_y - 3.81),
            property_record("Value", value, x + 2.54, first_y - 1.27),
            property_record("Footprint", footprint, x, center_y, hide=True),
            property_record("Datasheet", "~", x, center_y, hide=True),
            property_record(
                "Description",
                "Open Micro fitted component; PCB pad numbers and named nets are authoritative",
                x,
                center_y,
                hide=True,
            ),
        ]
        for index in range(pin_count):
            record.append(f'    (pin "{index + 1}" (uuid "{uid(f"native-sch-pin-{ref}-{index + 1}")}"))')
        record += [
            "    (instances",
            f'      (project "open-micro-{board_id}"',
            f'        (path "/{root_uuid}" (reference "{ref}") (unit 1))',
            "      )",
            "    )",
            "  )",
        ]
        symbols += record
        for index, pad in enumerate(pads):
            pin_y = first_y + index * 2.54
            pin_x = x - 5.08
            if pad.net is None:
                no_connects.append(
                    f'  (no_connect (at {q(pin_x)} {q(pin_y)}) '
                    f'(uuid "{uid(f"native-sch-nc-{ref}-{index + 1}")}"))'
                )
                continue
            label_x = pin_x - 10.16
            wires.append(
                f"  (wire (pts (xy {q(pin_x)} {q(pin_y)}) (xy {q(label_x)} {q(pin_y)})) "
                f'(stroke (width 0) (type default)) (uuid "{uid(f"native-sch-wire-{ref}-{index + 1}")}"))'
            )
            labels.append(
                f'  (label "{pad.net}" (at {q(label_x)} {q(pin_y)} 180) '
                f'{effects(0.762, justify="right bottom")} '
                f'(uuid "{uid(f"native-sch-label-{ref}-{index + 1}")}"))'
            )
    if max(column_y) > 400:
        raise RuntimeError(f"generated native schematic exceeds A2 drawing area: {max(column_y)}")
    lines += no_connects + wires + labels + symbols
    lines += [
        "  (sheet_instances (path \"/\" (page \"1\")))",
        "  (embedded_fonts no)",
        ")",
    ]
    return "\n".join(lines) + "\n"


def native_schematic_library(schematic_text: str) -> str:
    """Extract the embedded symbols into the project library checked by ERC."""
    marker = "  (lib_symbols\n"
    body = schematic_text.split(marker, 1)[1].split("\n  )\n", 1)[0]
    return "\n".join([
        "(kicad_symbol_lib",
        "  (version 20251024)",
        '  (generator "open_micro_generate")',
        '  (generator_version "1.0")',
        body,
        ")",
        "",
    ])


def custom_footprint_sources() -> dict[str, str]:
    """Return editable library masters for every custom fitted footprint."""
    led = """(footprint "SK6812MINI-E_ReverseMount" (version 20240108) (generator open_micro_generate)
  (layer "F.Cu")
  (descr "SK6812MINI-E reverse-mount RGB LED with 3.4 x 3.0 mm light aperture")
  (attr smd)
  (fp_text reference "REF**" (at 0 -3.2) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
  (fp_text value "SK6812MINI-E_ReverseMount" (at 0 3.2) (layer "F.Fab") (effects (font (size 1 1))))
  (fp_rect (start -1.8 -1.6) (end 1.8 1.6) (stroke (width 0.15) (type default)) (fill none) (layer "F.Fab"))
  (fp_rect (start -1.7 -1.5) (end 1.7 1.5) (stroke (width 0.12) (type default)) (fill none) (layer "Edge.Cuts"))
  (pad "1" smd roundrect (at -2.725 0.75) (size 1.35 0.82) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
  (pad "2" smd roundrect (at -2.725 -0.75) (size 1.35 0.82) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
  (pad "3" smd roundrect (at 2.725 -0.75) (size 1.35 0.82) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
  (pad "4" smd roundrect (at 2.725 0.75) (size 1.35 0.82) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
)
"""
    encoder = """(footprint "PEC11R-4215F-S0024" (version 20240108) (generator open_micro_generate)
  (layer "F.Cu")
  (descr "Bourns PEC11R vertical incremental encoder with push switch")
  (attr through_hole)
  (fp_text reference "REF**" (at 0 -9.5) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
  (fp_text value "PEC11R-4215F-S0024" (at 0 9.5) (layer "F.Fab") (effects (font (size 1 1))))
  (fp_rect (start -6 -6) (end 6 6) (stroke (width 0.2) (type default)) (fill none) (layer "F.Fab"))
  (pad "A" thru_hole circle (at -2.5 7.5) (size 2.2 2.2) (drill 1) (layers "*.Cu" "*.Mask"))
  (pad "C" thru_hole circle (at 0 7.5) (size 2.2 2.2) (drill 1) (layers "*.Cu" "*.Mask"))
  (pad "B" thru_hole circle (at 2.5 7.5) (size 2.2 2.2) (drill 1) (layers "*.Cu" "*.Mask"))
  (pad "S1" thru_hole circle (at -7 -2.5) (size 2.2 2.2) (drill 1) (layers "*.Cu" "*.Mask"))
  (pad "S2" thru_hole circle (at 7 -2.5) (size 2.2 2.2) (drill 1) (layers "*.Cu" "*.Mask"))
  (pad "" np_thru_hole circle (at -5.6 0) (size 2.6 2.6) (drill 2.6) (layers "*.Cu" "*.Mask"))
  (pad "" np_thru_hole circle (at 5.6 0) (size 2.6 2.6) (drill 2.6) (layers "*.Cu" "*.Mask"))
)
"""
    inductor = """(footprint "XAL4020" (version 20240108) (generator open_micro_generate)
  (layer "F.Cu")
  (descr "Coilcraft XAL4020 shielded power inductor")
  (attr smd)
  (fp_text reference "REF**" (at 0 -3.2) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
  (fp_text value "XAL4020" (at 0 3.2) (layer "F.Fab") (effects (font (size 1 1))))
  (fp_rect (start -2.15 -2.15) (end 2.15 2.15) (stroke (width 0.2) (type default)) (fill none) (layer "F.Fab"))
  (pad "1" smd roundrect (at -1.5 0) (size 2 3.2) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.1))
  (pad "2" smd roundrect (at 1.5 0) (size 2 3.2) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.1))
)
"""
    reset = """(footprint "EVQP7A01P" (version 20240108) (generator open_micro_generate)
  (layer "F.Cu")
  (descr "Panasonic EVQP7A01P side-actuated reset switch")
  (attr smd)
  (fp_text reference "REF**" (at 0 -3.2) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
  (fp_text value "EVQP7A01P" (at 0 3.2) (layer "F.Fab") (effects (font (size 1 1))))
  (fp_rect (start -2.35 -2.35) (end 2.35 2.35) (stroke (width 0.2) (type default)) (fill none) (layer "F.Fab"))
  (pad "1" smd roundrect (at -2.4 0) (size 1.4 1.4) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
  (pad "2" smd roundrect (at 2.4 0) (size 1.4 1.4) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
)
"""
    side_led = """(footprint "SK6812MINI-E_SideEmitter" (version 20240108) (generator open_micro_generate)
  (layer "F.Cu")
  (descr "SK6812MINI-E rotated to emit through the sister-board edge into the frosted wall")
  (attr smd)
  (fp_text reference "REF**" (at 0 -3.2) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
  (fp_text value "SK6812MINI-E_SideEmitter" (at 0 3.2) (layer "F.Fab") (effects (font (size 1 1))))
  (fp_rect (start -1.8 -1.6) (end 1.8 1.6) (stroke (width 0.15) (type default)) (fill none) (layer "F.Fab"))
  (pad "1" smd roundrect (at -1.1 0.75) (size 1 0.8) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
  (pad "2" smd roundrect (at -1.1 -0.75) (size 1 0.8) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
  (pad "3" smd roundrect (at 1.1 -0.75) (size 1 0.8) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
  (pad "4" smd roundrect (at 1.1 0.75) (size 1 0.8) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))
)
"""
    def df40_source(name: str, description: str) -> str:
        rows = [
            f'(footprint "{name}" (version 20240108) (generator open_micro_generate)',
            '  (layer "F.Cu")',
            f'  (descr "{description}")',
            '  (attr smd)',
            '  (fp_text reference "REF**" (at 0 -2.6) (layer "F.SilkS") (effects (font (size 0.8 0.8) (thickness 0.12))))',
            f'  (fp_text value "{name}" (at 0 2.6) (layer "F.Fab") (effects (font (size 0.7 0.7))))',
            '  (fp_rect (start -3 -1.8) (end 3 1.8) (stroke (width 0.12) (type default)) (fill none) (layer "F.Fab"))',
        ]
        for number in range(1, 25):
            if number <= 12:
                px, py = -2.2 + (number - 1) * 0.4, -1.15
            else:
                px, py = 2.2 - (number - 13) * 0.4, 1.15
            rows.append(f'  (pad "{number}" smd roundrect (at {q(px)} {q(py)}) (size 0.25 0.8) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.2))')
        rows += [")", ""]
        return "\n".join(rows)
    return {
        "SK6812MINI-E_ReverseMount.kicad_mod": led,
        "SK6812MINI-E_SideEmitter.kicad_mod": side_led,
        "DF40C-24DS-0.4V_24.kicad_mod": df40_source("DF40C-24DS-0.4V_24", "Hirose DF40 24-position keyed receptacle"),
        "DF40HC-4.0-24DP-0.4V_24.kicad_mod": df40_source("DF40HC-4.0-24DP-0.4V_24", "Hirose DF40 24-position 4.0 mm keyed header"),
        "PEC11R-4215F-S0024.kicad_mod": encoder,
        "XAL4020.kicad_mod": inductor,
        "EVQP7A01P.kicad_mod": reset,
    }


def csv_text(rows: list[dict[str,object]], fields: list[str]) -> str:
    stream=io.StringIO(newline=""); writer=csv.DictWriter(stream,fieldnames=fields,lineterminator="\n"); writer.writeheader(); writer.writerows(rows); return stream.getvalue()


def assembly_files(board_id: str) -> tuple[str, str, str]:
    groups = [group for group in DATA["bom_groups"] if group["board"] == board_id]
    bom = [
        {
            "Comment": group["value"],
            "Designator": ",".join(group["refs"]),
            "Footprint": group["footprint"],
            "MPN": group.get("mpn", group["value"]),
            "LCSC Part #": group["lcsc"],
            "Assembly": group["assembly"],
            "Route": group.get("route", ""),
        }
        for group in groups
    ]
    positions = BOARD_POSITIONS[board_id]
    rotations = BOARD_ROTATIONS[board_id]
    cpl = []
    for group in groups:
        if group["assembly"] != "SMT":
            continue
        for ref in group["refs"]:
            if ref not in positions:
                raise RuntimeError(f"{board_id} SMT BOM reference has no generated footprint: {ref}")
            x, y, layer = positions[ref]
            cpl.append({
                "Designator": ref,
                "Mid X": f"{x:.3f}mm",
                "Mid Y": f"{y:.3f}mm",
                "Layer": "Bottom" if layer.startswith("B.") else "Top",
                "Rotation": q(rotations[ref]),
            })
    hand = [
        {
            "Designator": ref,
            "Part": group["value"],
            "MPN": group.get("mpn", group["value"]),
            "Qty": "1",
            "Procurement route": group.get("route", ""),
        }
        for group in groups
        if group["assembly"] in ("HAND", "DNP")
        for ref in group["refs"]
    ]
    return (
        csv_text(bom, ["Comment", "Designator", "Footprint", "MPN", "LCSC Part #", "Assembly", "Route"]),
        csv_text(cpl, ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"]),
        csv_text(hand, ["Designator", "Part", "MPN", "Qty", "Procurement route"]),
    )


def native_project(board_id: str) -> str:
    """Render board-specific KiCad project metadata from the shared settings template."""
    stem = f"open-micro-{board_id}"
    root_uuid = uid(f"schematic-root-{board_id}")
    project = json.loads((KICAD / "project-template.kicad_pro").read_text())
    project["meta"]["filename"] = f"{stem}.kicad_pro"
    project["schematic"]["top_level_sheets"] = [
        {
            "filename": f"{stem}.kicad_sch",
            "name": stem,
            "uuid": root_uuid,
        }
    ]
    project["sheets"] = [[root_uuid, stem]]
    return json.dumps(project, indent=2) + "\n"


def outputs() -> dict[Path,str]:
    top_board = pcb("top")
    sister_board = pcb("sister")
    top_schematic = native_schematic("top")
    sister_schematic = native_schematic("sister")
    top_bom, top_cpl, top_hand = assembly_files("top")
    sister_bom, sister_cpl, sister_hand = assembly_files("sister")
    footprint_sources = custom_footprint_sources()
    external = csv_text(
        [
            {
                "Item": part["item"],
                "Part": part["part"],
                "Qty": part["qty"],
                "Buy": part["buy"],
                "Supplier": part["supplier"],
                "Critical check": part["critical_check"],
            }
            for part in DATA["external_parts"]
        ],
        ["Item", "Part", "Qty", "Buy", "Supplier", "Critical check"],
    )
    top_project = native_project("top")
    sister_project = native_project("sister")
    interface = {
        "format": "open-micro-electronics-release-v3",
        "kicad": "10.x",
        "boards": DATA["boards"],
        "board_files": {
            "top": "hardware/kicad/open-micro-top.kicad_pcb",
            "sister": "hardware/kicad/open-micro-sister.kicad_pcb",
        },
        "schematic_files": {
            "top": "hardware/kicad/open-micro-top.kicad_sch",
            "sister": "hardware/kicad/open-micro-sister.kicad_sch",
        },
        "interconnect": DATA["interconnect"],
        "leds": DATA["leds"],
        "test_points": DATA["test_points"],
        "assembly": {
            "pcba": "Per-board JLCPCB SMT quotation; HAND and DNP rows excluded from CPL",
            "mating_order": ["sister", "JBOT", "JTOP", "top"],
        },
        "source": "hardware/electronics.json",
    }
    sym_table = '(sym_lib_table (version 7) (lib (name "OpenMicro")(type "KiCad")(uri "${KIPRJMOD}/OpenMicro.kicad_sym")(options "")(descr "Open Micro generated fitted-part symbols")))\n'
    result = {
        KICAD / "open-micro-top.kicad_pcb": top_board,
        KICAD / "open-micro-top.kicad_sch": top_schematic,
        KICAD / "open-micro-top.kicad_pro": top_project,
        KICAD / "open-micro-sister.kicad_pcb": sister_board,
        KICAD / "open-micro-sister.kicad_sch": sister_schematic,
        KICAD / "open-micro-sister.kicad_pro": sister_project,
        KICAD / "OpenMicro.kicad_sym": native_schematic_library(sister_schematic),
        KICAD / "sym-lib-table": sym_table,
        **{LIB / name: text for name, text in footprint_sources.items()},
        GEN / "top/jlc_bom.csv": top_bom,
        GEN / "top/jlc_cpl.csv": top_cpl,
        GEN / "top/hand-assembly.csv": top_hand,
        GEN / "sister/jlc_bom.csv": sister_bom,
        GEN / "sister/jlc_cpl.csv": sister_cpl,
        GEN / "sister/hand-assembly.csv": sister_hand,
        GEN / "external-parts.csv": external,
        GEN / "assembly-interface.json": json.dumps(interface, indent=2, sort_keys=True) + "\n",
    }
    for board_id in ("top", "sister"):
        result[GEN / f"{board_id}/fabrication.json"] = json.dumps(
            {
                "format": "open-micro-board-fabrication-v3",
                "board_id": board_id,
                "board": DATA["boards"][board_id],
                "test_points": DATA["test_points"][board_id],
                "interconnect_reference": "JTOP" if board_id == "top" else "JBOT",
                "source": "hardware/electronics.json",
            },
            indent=2,
            sort_keys=True,
        ) + "\n"
    return result


def main() -> int:
    check="--check" in sys.argv; failed=[]
    for path,text in outputs().items():
        if check:
            if not path.exists() or path.read_text()!=text: failed.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True,exist_ok=True); path.write_text(text)
    if failed:
        print("generated electronics differ: "+", ".join(failed),file=sys.stderr); return 1
    return 0


if __name__ == "__main__": raise SystemExit(main())

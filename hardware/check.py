#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""Repository-level first-article fabrication invariants not expressible in KiCad DRC."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PCB = (ROOT / "hardware/kicad/open-micro.kicad_pcb").read_text()
DATA = json.loads((ROOT / "hardware/electronics.json").read_text())
ROUTES = json.loads((ROOT / "hardware/routes.json").read_text())
FAB = json.loads((ROOT / "hardware/generated/fabrication.json").read_text())


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


board = DATA["board"]
require(
    board["width_mm"] == 91.5
    and board["height_mm"] == 91.5
    and board["corner_radius_mm"] == 8.75,
    "PCB outline contract changed",
)
require(FAB["format"] == "open-micro-electronics-release-v2" and FAB["board"] == board, "fabrication board metadata differs")
require(
    PCB.count("(gr_arc") == 4
    and PCB.count("(gr_line") >= 4
    and '(gr_line (start 11 2.25) (end 85 2.25)' in PCB
    and '(gr_arc (start 85 2.25)' in PCB,
    "91.5 mm PCB rounded outline differs",
)
require(PCB.count('(footprint "OpenMicro:SK6812MINI-E_ReverseMount"') == 13, "expected 13 RGB LED footprints/apertures")
require(PCB.count('(footprint "OpenMicro:Kailh_CPG151101S11_Hotswap"') == 12, "expected 12 MX hot-swap footprints")
module_pattern = re.compile(
    r'\(footprint "OpenMicro:E73-2G4M08S1C"\s+\(layer "B\.Cu"\).*?\(at 66\.25 85\.75 180\)',
    re.S,
)
require(module_pattern.search(PCB) is not None and "C356849" in PCB, "layout-locked bottom-side E73 module missing")
rf = board["antenna_keepout"]
rf_x1 = rf["x_mm"] + rf["width_mm"]
rf_y1 = rf["y_mm"] + rf["height_mm"]
rf_polygon = (
    f'(xy {rf["x_mm"]} {rf["y_mm"]}) '
    f'(xy {rf_x1} {rf["y_mm"]}) '
    f'(xy {rf_x1} {rf_y1}) '
    f'(xy {rf["x_mm"]} {rf_y1})'
)
rf_keepout = re.compile(
    r'\(zone\s+.*?\(layers "F\.Cu" "In1\.Cu" "In2\.Cu" "B\.Cu"\).*?'
    r'\(keepout\s+\(tracks not_allowed\)\s+\(vias not_allowed\).*?'
    r'\(copperpour not_allowed\).*?' + re.escape(rf_polygon),
    re.S,
)
require(rf_keepout.search(PCB) is not None, "all-layer antenna copper keepout differs")
require(
    all(
        layer in PCB
        for layer in (
            '(0 "F.Cu" signal)',
            '(2 "In1.Cu" power "GND plane")',
            '(4 "In2.Cu" power "power and slow-signal plane")',
            '(31 "B.Cu" signal)',
        )
    ),
    "controlled four-layer stackup differs",
)
require(all(row[1] != "In1.Cu" for row in ROUTES["segments"]), "In1 GND reference plane contains routed tracks")
require(DATA["test_points"] == FAB["test_points"], "test point manifest differs")
require(PCB.count('(footprint "TestPoint:TestPoint_Pad_D1.0mm"') == len(DATA["test_points"]), "test point footprint count differs")
for index, label in enumerate(DATA["test_points"], 1):
    require(f'(property "Reference" "TP{index}"' in PCB and f'(property "Value" "{label}"' in PCB, f"missing labeled test point {label}")
require('(footprint "OpenMicro:EVQP7A01P"' in PCB and '(at 6 31)' in PCB, "bottom-access reset switch missing")

# USB uses a 0.25/0.15 mm pair on F.Cu over In1.Cu, with short B.Cu
# breakouts and two 0.45/0.20 mm transitions per net.
net_names = {index: name for index, name in re.findall(r'\(net ([0-9]+) "([^"]+)"\)', PCB)}
segment_pattern = re.compile(
    r'\(segment\s+\(start ([-0-9.]+) ([-0-9.]+)\)\s+\(end ([-0-9.]+) ([-0-9.]+)\)\s+'
    r'\(width ([-0-9.]+)\)\s+\(layer "([^"]+)"\)\s+\(net ([0-9]+)\)',
    re.S,
)
canonical_segment_rows = [
    (x1, y1, x2, y2, width, layer, net_names[net_index])
    for x1, y1, x2, y2, width, layer, net_index in segment_pattern.findall(PCB)
]
segments: dict[str, list[tuple[float, float, float, float]]] = {"USB_D+": [], "USB_D-": []}
lengths = {name: 0.0 for name in segments}
for x1, y1, x2, y2, width, layer, net in canonical_segment_rows:
    if net not in segments:
        continue
    require(float(width) == board["usb_width_mm"] and layer in {"F.Cu", "B.Cu"}, f"{net} geometry changed")
    coordinates = tuple(map(float, (x1, y1, x2, y2)))
    segments[net].append(coordinates)
    lengths[net] += math.hypot(coordinates[2] - coordinates[0], coordinates[3] - coordinates[1])
require(all(length > 30 for length in lengths.values()), "USB pair is not routed module-to-ESD-to-receptacle")
delta = abs(lengths["USB_D+"] - lengths["USB_D-"])
require(delta <= board["usb_max_delta_mm"], f"USB pair length delta {delta:.3f} mm exceeds contract")
required_pitch = board["usb_width_mm"] + board["usb_gap_mm"]
parallel_overlap = 0.0
for plus in segments["USB_D+"]:
    for minus in segments["USB_D-"]:
        if math.isclose(plus[1], plus[3]) and math.isclose(minus[1], minus[3]) and math.isclose(abs(plus[1] - minus[1]), required_pitch, abs_tol=0.001):
            parallel_overlap += max(0.0, min(max(plus[0], plus[2]), max(minus[0], minus[2])) - max(min(plus[0], plus[2]), min(minus[0], minus[2])))
require(parallel_overlap >= 18.0, f"USB pair lacks a controlled {board['usb_gap_mm']:.2f} mm gap over its main run")
usb_vias = {name: [via for via in ROUTES["vias"] if via[0] == name] for name in segments}
require(
    all(
        len(vias) == board["usb_transition_vias_per_net"]
        and all(via[3:] == [0.45, 0.2] for via in vias)
        for vias in usb_vias.values()
    ),
    "USB transition-via geometry differs",
)


def segment_key(net: str, layer: str, x1: float, y1: float, x2: float, y2: float, width: float) -> tuple[object, ...]:
    first, second = sorted(((round(x1, 6), round(y1, 6)), (round(x2, 6), round(y2, 6))))
    return net, layer, first, second, round(width, 6)


canonical_segments = {
    segment_key(net, layer, float(x1), float(y1), float(x2), float(y2), float(width))
    for x1, y1, x2, y2, width, layer, net in canonical_segment_rows
}
source_segments = {segment_key(row[0], row[1], *row[2:]) for row in ROUTES["segments"]}
require(
    len(canonical_segment_rows) == len(ROUTES["segments"]) and canonical_segments == source_segments,
    "canonical PCB traces differ from hardware/routes.json",
)
via_pattern = re.compile(
    r'\(via\s+\(at ([-0-9.]+) ([-0-9.]+)\)\s+\(size ([-0-9.]+)\)\s+'
    r'\(drill ([-0-9.]+)\)\s+\(layers "F\.Cu" "B\.Cu"\)\s+\(net ([0-9]+)\)',
    re.S,
)
canonical_via_rows = via_pattern.findall(PCB)
canonical_vias = {
    (net_names[net_index], *map(float, (x, y, size, drill)))
    for x, y, size, drill, net_index in canonical_via_rows
}
source_vias = {tuple(row) for row in ROUTES["vias"]}
require(
    len(canonical_via_rows) == len(ROUTES["vias"]) and canonical_vias == source_vias,
    "canonical PCB vias differ from hardware/routes.json",
)

bom = csv_rows(ROOT / "hardware/generated/jlc_bom.csv")
cpl = csv_rows(ROOT / "hardware/generated/jlc_cpl.csv")
bom_by_ref = {
    ref.strip(): row
    for row in bom
    for ref in row["Designator"].split(",")
}
cpl_refs = {row["Designator"] for row in cpl}
expected_cpl = {ref for ref, row in bom_by_ref.items() if row["Assembly"] == "SMT" and row["LCSC Part #"] != "DNP"}
require(cpl_refs == expected_cpl, f"BOM/CPL parity failure: expected {sorted(expected_cpl)}, got {sorted(cpl_refs)}")
require(all(bom_by_ref[ref]["Assembly"] == "SMT" and bom_by_ref[ref]["LCSC Part #"] != "DNP" for ref in cpl_refs), "DNP/hand part present in CPL")
source_by_ref = {
    ref: group
    for group in DATA["bom_groups"]
    for ref in group["refs"]
}
require(set(bom_by_ref) == set(source_by_ref), "generated BOM designators differ from electronics source")
for ref, source in source_by_ref.items():
    row = bom_by_ref[ref]
    require(row["MPN"] == source["mpn"] and row["LCSC Part #"] == source["lcsc"], f"generated procurement identity differs: {ref}")
    require(row["Assembly"] == source["assembly"] and row["Route"] == source["route"], f"generated procurement route differs: {ref}")

passive_refs = {ref for ref in source_by_ref if re.fullmatch(r"[RC]\d+", ref)}
require(len(passive_refs) >= 30, "fewer than thirty resistor/capacitor references are source-resolved")
for ref in passive_refs:
    row = bom_by_ref[ref]
    require(row["Assembly"] == "SMT" and row["LCSC Part #"].startswith("C"), f"passive is not JLC/LCSC-resolved: {ref}")
    require(row["MPN"] and row["MPN"] != row["Comment"], f"passive lacks an exact manufacturer part: {ref}")

hand_lcsc = {
    "J2": "C173752",
    "ENC1": "C143790",
    **{f"SW{index}": "C5156480" for index in range(1, 13)},
}
for ref, lcsc in hand_lcsc.items():
    row = bom_by_ref[ref]
    require(row["Assembly"] == "HAND" and row["LCSC Part #"] == lcsc and lcsc in row["Route"], f"hand-part LCSC route differs: {ref}")
all_bom_refs = [ref for group in DATA["bom_groups"] for ref in group["refs"]]
require(len(set(all_bom_refs)) == len(all_bom_refs), "duplicate component reference")
print("hardware fabrication checks: ok")

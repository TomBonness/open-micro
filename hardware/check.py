#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""Repository-level two-board fabrication invariants not expressible in KiCad DRC."""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "hardware/electronics.json").read_text())
LAYOUT = json.loads((ROOT / "mechanical/layout.json").read_text())
ROUTES = json.loads((ROOT / "hardware/routes.json").read_text())
INTERFACE = json.loads((ROOT / "hardware/generated/assembly-interface.json").read_text())
BOARD_IDS = ("top", "sister")
PCBS = {board_id: (ROOT / f"hardware/kicad/open-micro-{board_id}.kicad_pcb").read_text() for board_id in BOARD_IDS}
SCHEMATICS = {board_id: (ROOT / f"hardware/kicad/open-micro-{board_id}.kicad_sch").read_text() for board_id in BOARD_IDS}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def expanded_designators(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for row in rows:
        for reference in row["Designator"].split(","):
            require(reference not in result, f"duplicate BOM designator: {reference}")
            result[reference] = row
    return result


require(set(DATA["boards"]) == set(BOARD_IDS), "electronics board IDs differ")
require(set(LAYOUT["boards"]) == set(BOARD_IDS), "mechanical board IDs differ")
require(INTERFACE["format"] == "open-micro-electronics-release-v3", "assembly interface format differs")
require(INTERFACE["boards"] == DATA["boards"], "assembly interface board metadata differs")
require(INTERFACE["interconnect"] == DATA["interconnect"], "assembly interface pin map differs")
require(INTERFACE["leds"] == DATA["leds"], "assembly interface LED contract differs")

for board_id in BOARD_IDS:
    electrical = DATA["boards"][board_id]
    mechanical = LAYOUT["boards"][board_id]
    require(electrical["layers"] == 4 and electrical["thickness_mm"] == 1.6, f"{board_id} stackup differs")
    require(electrical["width_mm"] == mechanical["size"][0], f"{board_id} width differs")
    require(electrical["height_mm"] == mechanical["size"][1], f"{board_id} height differs")
    require(electrical["corner_radius_mm"] == mechanical["outline"]["corner_radius"], f"{board_id} corner radius differs")
    require(electrical["solder_mask"] == "matte black both sides", f"{board_id} mask differs")
    require(electrical["surface_finish"] == "ENIG", f"{board_id} finish differs")
    require(electrical["antenna_keepout"]["all_copper_layers"] is True, f"{board_id} RF keepout is not all-layer")
    pcb = PCBS[board_id]
    rf = electrical["antenna_keepout"]
    x1 = rf["x_mm"] + rf["width_mm"]
    y1 = rf["y_mm"] + rf["height_mm"]
    keepout = (
        f'(xy {rf["x_mm"]:g} {rf["y_mm"]:g}) (xy {x1:g} {rf["y_mm"]:g}) '
        f'(xy {x1:g} {y1:g}) (xy {rf["x_mm"]:g} {y1:g})'
    )
    require(keepout in pcb and '(layers "F.Cu" "In1.Cu" "In2.Cu" "B.Cu")' in pcb, f"{board_id} RF keepout differs")
    fabrication = json.loads((ROOT / f"hardware/generated/{board_id}/fabrication.json").read_text())
    require(fabrication["board_id"] == board_id and fabrication["board"] == electrical, f"{board_id} fabrication metadata differs")
    require(fabrication["test_points"] == DATA["test_points"][board_id], f"{board_id} test point metadata differs")

require(DATA["boards"]["top"]["width_mm"] == 96.0, "top board must be the 96 mm enclosure surface")
require(DATA["boards"]["sister"]["outline_source"] == "placed component and perimeter-emitter courtyards", "sister outline is not courtyard-derived")
require(DATA["boards"]["sister"]["width_mm"] != 91.5, "sister outline retained the obsolete 91.5 mm assumption")
hdi = DATA["boards"]["sister"]["hdi_microvia"]
require(hdi == {
    "required": True,
    "process": "1-step HDI laser-drilled, resin-filled, and copper-capped via-in-pad",
    "reference": "JBOT",
    "pin": 16,
    "net": "GND",
    "diameter_mm": 0.25,
    "drill_mm": 0.1,
    "layers": ["F.Cu", "In1.Cu"],
}, "sister HDI microvia fabrication contract differs")
require(
    ROUTES["boards"]["sister"]["extra_microvias"]
    == [["GND", 77.575, 20.575, 0.25, 0.1, "F.Cu", "In1.Cu"]],
    "sister connector microvia route differs",
)
require(
    '(via micro (at 77.575 20.575) (size 0.25) (drill 0.1) (layers "F.Cu" "In1.Cu") (net 1))'
    in PCBS["sister"],
    "sister connector microvia is missing from fabrication board",
)
require(PCBS["top"].count('(footprint "OpenMicro:Kailh_CPG151101S11_Hotswap"') == 12, "top board needs 12 hot-swap footprints")
require(PCBS["top"].count('(footprint "OpenMicro:SK6812MINI-E_ReverseMount"') == 13, "top board needs 13 logical LEDs")
require('(property "Reference" "ENC1"' in PCBS["top"], "top board encoder missing")
require('(property "Reference" "JTOP"' in PCBS["top"], "top interconnect missing")
require('(property "Reference" "JBOT"' not in PCBS["top"], "bottom interconnect leaked onto top board")
require(PCBS["sister"].count('(footprint "OpenMicro:SK6812MINI-E_SideEmitter"') == 8, "sister board needs eight side emitters")
require('(property "Reference" "JBOT"' in PCBS["sister"], "sister interconnect missing")
require('(property "Reference" "JTOP"' not in PCBS["sister"], "top interconnect leaked onto sister board")
for reference in ("U1", "U2", "U3", "U4", "U5", "U6", "J1", "D22", "SW13", "SW14"):
    require(f'(property "Reference" "{reference}"' in PCBS["sister"], f"sister component missing: {reference}")
for reference in tuple(f"SW{index}" for index in range(1, 13)) + ("ENC1",):
    require(f'(property "Reference" "{reference}"' not in PCBS["sister"], f"top component leaked onto sister board: {reference}")

connectors = DATA["interconnect"]["connectors"]
top_pins = connectors["JTOP"]["pins"]
bottom_pins = connectors["JBOT"]["pins"]
fields = ("number", "net", "voltage_domain", "intentional_nc")
require(
    [{field: pin[field] for field in fields} for pin in top_pins]
    == [{field: pin[field] for field in fields} for pin in bottom_pins],
    "JTOP/JBOT pin maps differ",
)
require([pin["number"] for pin in top_pins] == list(range(1, 25)), "interconnect pins are not exactly numbered 1..24")
required_nets = {"GND", "5V_LED", "VDD", "RGB_DATA", "RGB_RETURN", "TOUCH_OUT", "ENC_A", "ENC_B", "ENC_PRESS"} | {f"MX{index}" for index in range(1, 13)}
require(required_nets <= {pin["net"] for pin in top_pins}, "interconnect required nets differ")
require(sum(pin["net"] == "GND" for pin in top_pins) == 2, "interconnect GND is not duplicated")
require(sum(pin["net"] == "5V_LED" for pin in top_pins) == 2, "interconnect LED power is not duplicated")
require(sum(pin["intentional_nc"] for pin in top_pins) == 1, "interconnect intentional NC state differs")
require(all((pin["net"] is None) == pin["intentional_nc"] for pin in top_pins), "interconnect net/NC state is inconsistent")
interconnect = DATA["interconnect"]
require(interconnect["duplicated_5v_led_capacity_ma"] >= interconnect["usb_led_budget_ma"] + interconnect["logic_margin_ma"], "interconnect current rating lacks logic margin")
require(interconnect["mated_height_mm"] == LAYOUT["z_stack"]["board_interconnect_mated_height"], "connector mating height differs")
for board_id, reference in (("top", "JTOP"), ("sister", "JBOT")):
    schematic = SCHEMATICS[board_id]
    require(f'(property "Reference" "{reference}"' in schematic, f"{board_id} schematic connector missing")
    for net in required_nets:
        require(f'(label "{net}"' in schematic, f"{board_id} schematic connector net missing: {net}")

leds = DATA["leds"]
require(leds["physical_led_count"] == 21 and leds["logical_led_count"] == 13, "physical/logical LED counts differ")
require(len(leds["chain_order"]) == 21 and len(set(leds["chain_order"])) == 21, "physical LED chain differs")
require(leds["chain_order"][-8:] == [f"D{index}" for index in range(14, 22)], "side LEDs are not chained after D13")
require(len(leds["side_emitters"]) == 8, "side emitter manifest count differs")
for side in ("front", "right", "rear", "left"):
    emitters = [emitter for emitter in leds["side_emitters"] if emitter["side"] == side]
    require(len(emitters) == 2, f"{side} does not have two side emitters")
    require(all(math.isclose(math.hypot(*emitter["aim"]), 1.0) for emitter in emitters), f"{side} emitters are not outward-facing")
require(leds["total_current_policy_ma"] == 250, "LED current policy differs")
require(leds["host_reporting"] == {"logical_leds": 13, "physical_emitters_hidden": True}, "host LED reporting differs")

require(ROUTES["schema"] == 2 and ROUTES["identity"] == ["board_id", "reference"], "route schema is not board-aware")
require(set(ROUTES["boards"]) == set(BOARD_IDS), "per-board route sets differ")
require(all(row[1] != "In1.Cu" for row in ROUTES["segments"]), "In1 ground reference plane contains routed tracks")
route_text = json.dumps(ROUTES)
for obsolete in ("joystick", "JOY_", "JS1"):
    require(obsolete.lower() not in route_text.lower(), f"obsolete route token remains: {obsolete}")

all_groups = DATA["bom_groups"]
all_refs = [reference for group in all_groups for reference in group["refs"]]
require(len(all_refs) == len(set(all_refs)), "duplicate component reference in source BOM")
require(all(group["board"] in BOARD_IDS for group in all_groups), "BOM group lacks a stable board ID")
for board_id in BOARD_IDS:
    source_groups = [group for group in all_groups if group["board"] == board_id]
    source_by_ref = {reference: group for group in source_groups for reference in group["refs"]}
    bom_rows = csv_rows(ROOT / f"hardware/generated/{board_id}/jlc_bom.csv")
    cpl_rows = csv_rows(ROOT / f"hardware/generated/{board_id}/jlc_cpl.csv")
    bom_by_ref = expanded_designators(bom_rows)
    require(set(bom_by_ref) == set(source_by_ref), f"{board_id} BOM designators differ from source")
    expected_cpl = {reference for reference, group in source_by_ref.items() if group["assembly"] == "SMT"}
    cpl_refs = {row["Designator"] for row in cpl_rows}
    require(cpl_refs == expected_cpl, f"{board_id} BOM/CPL parity differs")
    for reference, source in source_by_ref.items():
        row = bom_by_ref[reference]
        require(row["MPN"] == source["mpn"] and row["LCSC Part #"] == source["lcsc"], f"{board_id} procurement identity differs: {reference}")
        require(row["Assembly"] == source["assembly"] and row["Route"] == source["route"], f"{board_id} procurement route differs: {reference}")
    test_point_refs = {record["reference"] for record in DATA["test_points"][board_id]}
    require(PCBS[board_id].count('(footprint "TestPoint:TestPoint_Pad_D1.0mm"') == len(test_point_refs), f"{board_id} test point count differs")
    for reference in test_point_refs:
        require(f'(property "Reference" "{reference}"' in PCBS[board_id], f"{board_id} test point missing: {reference}")

for obsolete_path in (
    ROOT / "hardware/kicad/open-micro.kicad_pcb",
    ROOT / "hardware/kicad/open-micro.kicad_sch",
    ROOT / "hardware/generated/jlc_bom.csv",
    ROOT / "hardware/generated/jlc_cpl.csv",
    ROOT / "hardware/generated/hand-assembly.csv",
    ROOT / "hardware/generated/fabrication.json",
    ROOT / "hardware/kicad/OpenMicro.pretty/SKRHABE010.kicad_mod",
):
    require(not obsolete_path.exists(), f"obsolete single-board artifact remains: {obsolete_path.relative_to(ROOT)}")

hardware_text = "\n".join(
    [
        (ROOT / "hardware/electronics.json").read_text(),
        (ROOT / "hardware/routes.json").read_text(),
        (ROOT / "hardware/generate.py").read_text(),
        *PCBS.values(),
        *SCHEMATICS.values(),
        *(path.read_text() for path in (ROOT / "hardware/generated").rglob("*") if path.is_file() and path.suffix != ".zip"),
    ]
)
for obsolete in ("joystick", "JOY_", "JS1", "JOYSTICK_GROUP"):
    require(obsolete.lower() not in hardware_text.lower(), f"obsolete hardware token remains: {obsolete}")

print("hardware two-board fabrication checks: ok")

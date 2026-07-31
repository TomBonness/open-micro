#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.deterministic import (  # noqa: E402
    SOURCE_DATE_EPOCH,
    deterministic_zip,
    normalize_generated_text,
    write_manifest,
)

BOARD_IDS = ("top", "sister")
KICAD = ROOT / "hardware/kicad"
GENERATED = ROOT / "hardware/generated"
GERBER_LAYERS = ",".join(
    (
        "F.Cu",
        "In1.Cu",
        "In2.Cu",
        "B.Cu",
        "F.Paste",
        "B.Paste",
        "F.Silkscreen",
        "B.Silkscreen",
        "F.Mask",
        "B.Mask",
        "Edge.Cuts",
    )
)


def resolve_kicad(explicit: str | None) -> Path:
    candidates = [
        Path(explicit) if explicit else None,
        Path(found) if (found := shutil.which("kicad-cli")) else None,
        Path.home() / "Applications/KiCad.app/Contents/MacOS/kicad-cli",
        Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"),
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate
    raise SystemExit("kicad-cli not found; pass --kicad-cli or install the pinned KiCad release")


def run(command: list[str]) -> None:
    environment = os.environ | {"SOURCE_DATE_EPOCH": str(SOURCE_DATE_EPOCH)}
    subprocess.run(command, cwd=ROOT, env=environment, check=True)


def export_board(output: Path, kicad: Path, board_id: str) -> None:
    board_output = output / board_id
    gerbers = board_output / "gerbers"
    reports = board_output / "reports"
    assembly = board_output / "assembly"
    work = board_output / ".work"
    for directory in (gerbers, reports, assembly, work):
        directory.mkdir(parents=True, exist_ok=True)

    stem = f"open-micro-{board_id}"
    source_pcb = KICAD / f"{stem}.kicad_pcb"
    source_project = KICAD / f"{stem}.kicad_pro"
    source_schematic = KICAD / f"{stem}.kicad_sch"
    work_pcb = work / f"{stem}.kicad_pcb"
    shutil.copyfile(source_pcb, work_pcb)
    shutil.copyfile(source_project, work / f"{stem}.kicad_pro")

    run([
        str(kicad),
        "pcb",
        "drc",
        "--refill-zones",
        "--save-board",
        "--exit-code-violations",
        "-o",
        str(reports / "drc.rpt"),
        str(work_pcb),
    ])
    run([
        str(kicad),
        "sch",
        "erc",
        "--exit-code-violations",
        "-o",
        str(reports / "erc.rpt"),
        str(source_schematic),
    ])
    shutil.copyfile(source_pcb, work_pcb)
    run([
        str(kicad),
        "pcb",
        "export",
        "gerbers",
        "--output",
        f"{gerbers}/",
        "--layers",
        GERBER_LAYERS,
        str(work_pcb),
    ])
    run([
        str(kicad),
        "pcb",
        "export",
        "drill",
        "--output",
        f"{gerbers}/",
        "--format",
        "excellon",
        "--excellon-units",
        "mm",
        "--excellon-separate-th",
        "--generate-report",
        "--report-path",
        str(gerbers / "drill-report.txt"),
        str(work_pcb),
    ])
    shutil.rmtree(work)

    for name in ("jlc_bom.csv", "jlc_cpl.csv", "fabrication.json", "hand-assembly.csv"):
        shutil.copyfile(GENERATED / board_id / name, assembly / name)

    expected_suffixes = {".gtl", ".g1", ".g2", ".gbl", ".gtp", ".gbp", ".gto", ".gbo", ".gts", ".gbs", ".gm1"}
    actual_suffixes = {path.suffix for path in gerbers.iterdir() if path.is_file()}
    missing = expected_suffixes - actual_suffixes
    if missing:
        raise SystemExit(f"{board_id} fabrication export missing layers: {sorted(missing)}")
    drill_names = {path.name for path in gerbers.iterdir()}
    if not {f"{stem}-PTH.drl", f"{stem}-NPTH.drl"} <= drill_names:
        raise SystemExit(f"{board_id} fabrication export missing separated PTH/NPTH drill files")
    for directory in (gerbers, reports, assembly):
        for path in directory.iterdir():
            if path.is_file():
                normalize_generated_text(path)
    deterministic_zip(
        (path for path in gerbers.iterdir() if path.is_file()),
        board_output / f"{stem}-gerbers.zip",
        base=gerbers,
    )


def export(output: Path, kicad: Path) -> None:
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    run([sys.executable, "hardware/generate.py"])
    run([sys.executable, "hardware/check.py"])
    for board_id in BOARD_IDS:
        export_board(output, kicad, board_id)

    assembly = output / "assembly"
    assembly.mkdir()
    for name in ("assembly-interface.json", "external-parts.csv"):
        shutil.copyfile(GENERATED / name, assembly / name)

    for path in output.rglob("*"):
        if path.is_file() and path.suffix != ".zip":
            normalize_generated_text(path)

    kicad_version = subprocess.check_output([str(kicad), "--version"], text=True).strip()
    write_manifest(
        output,
        {
            "format": "open-micro-electronics-release-v2",
            "boards": list(BOARD_IDS),
            "kicad_cli": kicad_version,
            "stackup": "JLC04161H-7628",
            "interface": "assembly/assembly-interface.json",
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Export deterministic Open Micro two-board fabrication artifacts")
    parser.add_argument("--output", type=Path, default=ROOT / "hardware/generated/fabrication-release")
    parser.add_argument("--kicad-cli")
    args = parser.parse_args()
    export(args.output.resolve(), resolve_kicad(args.kicad_cli))
    print(f"electronics fabrication export: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

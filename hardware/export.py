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

PCB = ROOT / "hardware/kicad/open-micro.kicad_pcb"
PROJECT = ROOT / "hardware/kicad/open-micro.kicad_pro"
SCHEMATIC = ROOT / "hardware/kicad/open-micro.kicad_sch"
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


def export(output: Path, kicad: Path) -> None:
    if output.exists():
        shutil.rmtree(output)
    gerbers = output / "gerbers"
    reports = output / "reports"
    assembly = output / "assembly"
    for directory in (gerbers, reports, assembly):
        directory.mkdir(parents=True, exist_ok=True)

    run([sys.executable, "hardware/generate.py"])
    run([sys.executable, "hardware/check.py"])
    work = output / ".work"
    work.mkdir()
    work_pcb = work / "open-micro.kicad_pcb"
    shutil.copyfile(PCB, work_pcb)
    shutil.copyfile(PROJECT, work / "open-micro.kicad_pro")
    run([
        str(kicad), "pcb", "drc", "--refill-zones", "--save-board",
        "--exit-code-violations", "-o", str(reports / "drc.rpt"), str(work_pcb),
    ])
    run([str(kicad), "sch", "erc", "--exit-code-violations", "-o", str(reports / "erc.rpt"), str(SCHEMATIC)])
    shutil.copyfile(PCB, work_pcb)
    run([str(kicad), "pcb", "export", "gerbers", "--output", f"{gerbers}/", "--layers", GERBER_LAYERS, str(work_pcb)])
    run(
        [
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
        ]
    )
    shutil.rmtree(work)

    for source in (
        ROOT / "hardware/generated/jlc_bom.csv",
        ROOT / "hardware/generated/jlc_cpl.csv",
        ROOT / "hardware/generated/fabrication.json",
        ROOT / "hardware/generated/hand-assembly.csv",
        ROOT / "hardware/generated/external-parts.csv",
    ):
        destination = assembly / source.name
        shutil.copyfile(source, destination)

    for path in output.rglob("*"):
        if path.is_file():
            normalize_generated_text(path)

    expected_suffixes = {".gtl", ".g1", ".g2", ".gbl", ".gtp", ".gbp", ".gto", ".gbo", ".gts", ".gbs", ".gm1"}
    actual_suffixes = {path.suffix for path in gerbers.iterdir() if path.is_file()}
    missing = expected_suffixes - actual_suffixes
    if missing:
        raise SystemExit(f"fabrication export missing layers: {sorted(missing)}")
    if not {"open-micro-PTH.drl", "open-micro-NPTH.drl"} <= {path.name for path in gerbers.iterdir()}:
        raise SystemExit("fabrication export missing separated PTH/NPTH drill files")

    deterministic_zip((path for path in gerbers.iterdir() if path.is_file()), output / "open-micro-gerbers.zip", base=gerbers)
    kicad_version = subprocess.check_output([str(kicad), "--version"], text=True).strip()
    write_manifest(
        output,
        {
            "format": "open-micro-electronics-release-v1",
            "kicad_cli": kicad_version,
            "stackup": "JLC04161H-7628",
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Export deterministic Open Micro electronics fabrication artifacts")
    parser.add_argument("--output", type=Path, default=ROOT / "hardware/generated/fabrication-release")
    parser.add_argument("--kicad-cli")
    args = parser.parse_args()
    export(args.output.resolve(), resolve_kicad(args.kicad_cli))
    print(f"electronics fabrication export: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

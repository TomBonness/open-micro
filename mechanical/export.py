#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0

from __future__ import annotations

import argparse
import importlib.metadata
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.deterministic import SOURCE_DATE_EPOCH, write_manifest  # noqa: E402


def run(command: list[str]) -> None:
    environment = os.environ | {"SOURCE_DATE_EPOCH": str(SOURCE_DATE_EPOCH), "PYTHONHASHSEED": "0"}
    subprocess.run(command, cwd=ROOT, env=environment, check=True)


def export(output: Path) -> None:
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    run([sys.executable, "mechanical/cad/open_micro.py", "--output", str(output)])
    run([sys.executable, "mechanical/cad/keycaps.py", "--output", str(output)])
    run([sys.executable, "mechanical/cad/full_assembly.py", "--output", str(output)])
    run([sys.executable, "mechanical/check.py", "--output", str(output)])
    for path in output.rglob("*"):
        if path.is_file():
            os.utime(path, (SOURCE_DATE_EPOCH, SOURCE_DATE_EPOCH))
    write_manifest(
        output,
        {
            "format": "open-micro-mechanical-release-v1",
            "cadquery": importlib.metadata.version("cadquery"),
            "cairosvg": importlib.metadata.version("cairosvg"),
            "pillow": importlib.metadata.version("pillow"),
            "trimesh": importlib.metadata.version("trimesh"),
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Export deterministic Open Micro mechanical fabrication artifacts")
    parser.add_argument("--output", type=Path, default=ROOT / "mechanical/generated")
    args = parser.parse_args()
    export(args.output.resolve())
    print(f"mechanical fabrication export: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

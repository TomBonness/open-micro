#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DATE_EPOCH = "1784073600"


def run(command: list[str], *, cwd: Path = ROOT) -> None:
    print("+", " ".join(command), f"(cwd={cwd.relative_to(ROOT) or '.'})", flush=True)
    subprocess.run(
        command,
        cwd=cwd,
        env=os.environ
        | {
            "SOURCE_DATE_EPOCH": SOURCE_DATE_EPOCH,
            "PYTHONHASHSEED": "0",
        },
        check=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Open Micro source and generated-artifact checks")
    parser.add_argument("--kicad-cli", default=os.environ.get("KICAD_CLI", "kicad-cli"))
    parser.add_argument("--cad-python", default=os.environ.get("OPEN_MICRO_CAD_PYTHON", sys.executable))
    parser.add_argument("--skip-cad", action="store_true")
    args = parser.parse_args()

    run([sys.executable, "protocol/generate.py", "--check"])
    run([sys.executable, "hardware/generate.py", "--check"])
    run([sys.executable, "hardware/check.py"])
    with tempfile.TemporaryDirectory(prefix="open-micro-electronics-") as temporary:
        reports = Path(temporary)
        for board_id in ("top", "sister"):
            stem = f"open-micro-{board_id}"
            run([
                args.kicad_cli, "sch", "erc", "--exit-code-violations",
                "-o", str(reports / f"{stem}-erc.rpt"), f"hardware/kicad/{stem}.kicad_sch",
            ])
            run([
                args.kicad_cli, "pcb", "drc", "--refill-zones", "--exit-code-violations",
                "-o", str(reports / f"{stem}-drc.rpt"), f"hardware/kicad/{stem}.kicad_pcb",
            ])
    run([sys.executable, "firmware/check.py"])
    run(["cargo", "fmt", "--all", "--", "--check"], cwd=ROOT / "host")
    run(["cargo", "test", "--locked", "--workspace"], cwd=ROOT / "host")
    run(["bun", "run", "check"], cwd=ROOT / "integrations/omp")
    run(["bun", "test"], cwd=ROOT / "integrations/omp")

    if not args.skip_cad:
        with tempfile.TemporaryDirectory(prefix="open-micro-mechanical-") as temporary:
            output = Path(temporary) / "fabrication"
            run([args.cad_python, "mechanical/export.py", "--output", str(output)])

    print("Open Micro repository checks: passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

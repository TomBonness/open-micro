#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""Export non-production vendor keycap fit envelopes and procurement metadata."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cadquery as cq

from common import LAYOUT, ROOT, export_step, rounded_box


def vendor_envelope(width: float, depth: float) -> cq.Workplane:
    """Uniform XDA/DSA external fit envelope; intentionally has no printable stem or legend geometry."""
    height = LAYOUT["keycap_envelopes"]["height"]
    lower = rounded_box(width, depth, height * 0.55, 1.8)
    upper = rounded_box(width - 1.2, depth - 1.2, height * 0.45, 1.6).translate((0.0, 0.0, height * 0.55))
    return lower.union(upper)


def generate(output: Path) -> None:
    spec = LAYOUT["keycap_envelopes"]
    one_u = vendor_envelope(*spec["one_u"]["size"])
    two_u = vendor_envelope(*spec["two_u"]["size"])
    reference = cq.Compound.makeCompound([
        one_u.translate((-24.0, 0.0, 0.0)).val(),
        two_u.translate((14.0, 0.0, 0.0)).val(),
    ])
    export_step(reference, output / "reference/vendor-keycap-fit-envelopes.step")

    procurement = {
        "format": "open-micro-vendor-keycap-procurement-v1",
        "production_geometry": False,
        "profile": spec["profile"],
        "material": spec["material"],
        "finish": "uniform matte dark; no repository-generated legends",
        "stem": spec["stem"],
        "requirements": {
            "one_u": spec["one_u"],
            "two_u": spec["two_u"],
            "height_mm": spec["height"],
            "total_count": spec["one_u"]["count"] + spec["two_u"]["count"],
        },
        "reference_step": "reference/vendor-keycap-fit-envelopes.step",
        "fit_reference": {
            "path": "mechanical/keycaps/fit.json",
            "status": "non-production historical MX stem coupon data",
            "note": "Do not use the historical fit data to generate production keycaps.",
        },
        "qualification": [
            "Buy one uniform-profile 11 × 1U plus 1 × 2U MX-compatible set.",
            "Verify 18.5 mm 1U and 37.5 mm 2U maximum plan envelopes.",
            "Verify 23.8 mm stabilizer spacing on the 2U cap.",
            "Reject gloss, mixed profiles, custom printed caps, and repository-generated legends.",
        ],
    }
    target = output / "reference/vendor-keycap-procurement.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(procurement, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "mechanical/generated")
    args = parser.parse_args()
    generate(args.output.resolve())
    print(f"vendor keycap reference export: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

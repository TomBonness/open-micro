#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0

"""Convert the supplied raster logo into deterministic CAD engraving geometry."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import cadquery as cq
from PIL import Image, ImageChops
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.ops import unary_union

TRACE_WIDTH_PX = 512


def _foreground_mask(path: Path) -> Image.Image:
    image = Image.open(path).convert("RGB")
    red, green, blue = image.split()
    brightest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    darkest = ImageChops.darker(ImageChops.darker(red, green), blue)
    saturation = ImageChops.subtract(brightest, darkest)
    dark = image.convert("L").point(lambda value: 255 if value < 180 else 0)
    colored = saturation.point(lambda value: 255 if value > 55 else 0)
    mask = ImageChops.lighter(dark, colored)
    bounds = mask.getbbox()
    if bounds is None:
        raise RuntimeError(f"logo has no foreground pixels: {path}")
    cropped = mask.crop(bounds)
    trace_height = round(cropped.height * TRACE_WIDTH_PX / cropped.width)
    return cropped.resize((TRACE_WIDTH_PX, trace_height), Image.Resampling.LANCZOS).point(
        lambda value: 255 if value >= 128 else 0
    )


def _trace_rows(mask: Image.Image) -> Polygon | MultiPolygon:
    pixels = mask.load()
    runs = []
    for y in range(mask.height):
        x = 0
        while x < mask.width:
            while x < mask.width and pixels[x, y] == 0:
                x += 1
            start = x
            while x < mask.width and pixels[x, y] != 0:
                x += 1
            if start < x:
                runs.append(box(start, mask.height - y - 1, x, mask.height - y))
    geometry = unary_union(runs).simplify(0.65, preserve_topology=True)
    if not isinstance(geometry, (Polygon, MultiPolygon)) or geometry.is_empty or not geometry.is_valid:
        raise RuntimeError("logo tracing produced invalid polygon geometry")
    return geometry


@cache
def logo_geometry(path: Path, width_mm: float) -> Polygon | MultiPolygon:
    geometry = _trace_rows(_foreground_mask(path))
    min_x, min_y, max_x, max_y = geometry.bounds
    scale = width_mm / (max_x - min_x)
    centered = affinity.translate(geometry, xoff=-(min_x + max_x) / 2, yoff=-(min_y + max_y) / 2)
    # Mirror X in the model so the artwork reads correctly when viewed from below.
    return affinity.scale(centered, xfact=-scale, yfact=scale, origin=(0, 0))


def engraving_tool(path: Path, width_mm: float, depth_mm: float, center: tuple[float, float]) -> cq.Compound:
    geometry = logo_geometry(path, width_mm)
    polygons = [geometry] if isinstance(geometry, Polygon) else list(geometry.geoms)
    solids = []
    for polygon in polygons:
        outer = cq.Wire.makePolygon([cq.Vector(x, y, 0) for x, y in polygon.exterior.coords], close=True)
        holes = [
            cq.Wire.makePolygon([cq.Vector(x, y, 0) for x, y in ring.coords], close=True)
            for ring in polygon.interiors
        ]
        solids.append(cq.Solid.extrudeLinear(outer, holes, cq.Vector(0, 0, depth_mm + 0.1)))
    return cq.Compound.makeCompound(solids).translate((center[0], center[1], -0.05))

# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
import re
import zipfile
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

import cadquery as cq
import cairocffi as cairo
from cadquery import exporters
from cairosvg.surface import PDFSurface

ROOT = Path(__file__).resolve().parents[2]
LAYOUT = json.loads((ROOT / "mechanical/layout.json").read_text())
FIXED_ZIP_TIME = (2026, 7, 15, 0, 0, 0)


def rounded_box(width: float, depth: float, height: float, radius: float) -> cq.Workplane:
    return (
        cq.Workplane("XY")
        .box(width, depth, height, centered=(True, True, False))
        .edges("|Z")
        .fillet(radius)
    )


def _normalized_step(path: Path) -> None:
    text = path.read_text(errors="strict")
    text = re.sub(
        r"FILE_NAME\('([^']*)','[^']*',",
        r"FILE_NAME('\1','2026-07-15T00:00:00',",
        text,
        count=1,
    )
    path.write_text(text, newline="\n")


def export_step(shape: cq.Workplane | cq.Shape, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exporters.export(shape, str(path), exportType="STEP")
    _normalized_step(path)


def export_stl(shape: cq.Workplane | cq.Shape, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exporters.export(
        shape,
        str(path),
        exportType="STL",
        tolerance=0.06,
        angularTolerance=0.18,
        opt={"ascii": False},
    )


def export_dxf(shape: cq.Workplane | cq.Shape, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exporters.export(shape, str(path), exportType="DXF")
    text = path.read_text(errors="strict").replace("\r\n", "\n")
    text = re.sub(r"(\$(?:TDCREATE|TDUPDATE)\n 40\n)[^\n]+", r"\g<1>2461236.5", text)
    guid_index = iter(range(1, 100))
    text = re.sub(
        r"\{[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\}",
        lambda _: "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"open-micro-dxf-{next(guid_index)}")).upper() + "}",
        text,
    )
    text = re.sub(r"1\.4\.4 @ [^\n]+", "1.4.4 @ 2026-07-15T00:00:00Z", text)
    path.write_text(text, newline="\n")


class _DeterministicPDFSurface(PDFSurface):
    def _create_surface(self, width: float, height: float):
        surface, width, height = super()._create_surface(width, height)
        fixed_date = "2026-07-15T00:00:00Z"
        surface.set_metadata(cairo.PDF_METADATA_CREATE_DATE, fixed_date)
        surface.set_metadata(cairo.PDF_METADATA_MOD_DATE, fixed_date)
        surface.set_metadata(cairo.PDF_METADATA_CREATOR, "Open Micro mechanical exporter")
        return surface, width, height


def export_pdf(svg: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _DeterministicPDFSurface.convert(bytestring=svg.encode(), write_to=str(path))


def _shape(value: cq.Workplane | cq.Shape) -> cq.Shape:
    return value.val() if isinstance(value, cq.Workplane) else value


def _mesh_xml(shape: cq.Workplane | cq.Shape, object_id: int, material_index: int) -> ET.Element:
    vertices, triangles = _shape(shape).tessellate(0.06, 0.18)
    obj = ET.Element("object", {"id": str(object_id), "type": "model", "pid": "1", "pindex": str(material_index)})
    mesh = ET.SubElement(obj, "mesh")
    vertex_nodes = ET.SubElement(mesh, "vertices")
    for vertex in vertices:
        ET.SubElement(vertex_nodes, "vertex", {"x": f"{vertex.x:.6f}", "y": f"{vertex.y:.6f}", "z": f"{vertex.z:.6f}"})
    triangle_nodes = ET.SubElement(mesh, "triangles")
    for triangle in triangles:
        ET.SubElement(triangle_nodes, "triangle", {"v1": str(triangle[0]), "v2": str(triangle[1]), "v3": str(triangle[2])})
    return obj


def export_3mf(objects: list[tuple[cq.Workplane | cq.Shape, str, str]], path: Path) -> None:
    namespace = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    ET.register_namespace("", namespace)
    model = ET.Element(f"{{{namespace}}}model", {"unit": "millimeter", "xml:lang": "en-US"})
    resources = ET.SubElement(model, f"{{{namespace}}}resources")
    materials = ET.SubElement(resources, f"{{{namespace}}}basematerials", {"id": "1"})
    for _, name, color in objects:
        ET.SubElement(materials, f"{{{namespace}}}base", {"name": name, "displaycolor": color})
    for index, (shape, _, _) in enumerate(objects, start=2):
        resources.append(_mesh_xml(shape, index, index - 2))
    build = ET.SubElement(model, f"{{{namespace}}}build")
    for index in range(2, len(objects) + 2):
        ET.SubElement(build, f"{{{namespace}}}item", {"objectid": str(index)})
    model_xml = ET.tostring(model, encoding="utf-8", xml_declaration=True)
    content_types = b'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'
    relationships = b'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in (("[Content_Types].xml", content_types), ("_rels/.rels", relationships), ("3D/3dmodel.model", model_xml)):
            entry = zipfile.ZipInfo(name, FIXED_ZIP_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)


def export_projection(shape: cq.Workplane | cq.Shape, svg_path: Path, projection: tuple[float, float, float]) -> None:
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    exporters.export(
        shape,
        str(svg_path),
        exportType="SVG",
        opt={"projectionDir": projection, "showAxes": False, "showHidden": False, "strokeWidth": 0.35},
    )
    text = svg_path.read_text(errors="strict").replace("\r\n", "\n")
    svg_path.write_text(text, newline="\n")
    from cairosvg import svg2png

    svg2png(bytestring=text.encode(), write_to=str(svg_path.with_suffix(".png")), output_width=1400, background_color="white")

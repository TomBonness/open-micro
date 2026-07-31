#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""Render polished assembled and exploded Open Micro studio views in Blender."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ASSEMBLY = ROOT / "mechanical/generated/assembly/full-assembly.glb"
DEFAULT_SPEC = ROOT / "mechanical/generated/assembly/full-assembly-spec.json"
DEFAULT_LAYOUT = ROOT / "mechanical/layout.json"
DEFAULT_OUTPUT = ROOT / "mechanical/generated/renders/blender"
MM = 0.001

RGB_PALETTE = (
    (0.06, 0.72, 1.00),
    (0.18, 0.36, 1.00),
    (0.49, 0.16, 1.00),
    (0.96, 0.08, 0.72),
    (1.00, 0.18, 0.38),
    (1.00, 0.43, 0.08),
    (0.98, 0.78, 0.06),
    (0.26, 1.00, 0.36),
    (0.05, 1.00, 0.74),
    (0.02, 0.92, 1.00),
    (0.18, 0.42, 1.00),
    (0.58, 0.16, 1.00),
    (0.94, 0.08, 0.66),
)


def set_input(node: bpy.types.Node, names: tuple[str, ...], value: object) -> None:
    for name in names:
        socket = node.inputs.get(name)
        if socket is not None:
            socket.default_value = value
            return


def principled_material(
    name: str,
    color: tuple[float, float, float, float],
    *,
    metallic: float = 0.0,
    roughness: float = 0.45,
    transmission: float = 0.0,
    emission: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
    coat: float = 0.0,
) -> bpy.types.Material:
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.diffuse_color = color
    nodes = material.node_tree.nodes
    bsdf = nodes.get("Principled BSDF")
    set_input(bsdf, ("Base Color",), color)
    set_input(bsdf, ("Metallic",), metallic)
    set_input(bsdf, ("Roughness",), roughness)
    set_input(bsdf, ("IOR",), 1.48)
    set_input(bsdf, ("Transmission Weight", "Transmission"), transmission)
    set_input(bsdf, ("Coat Weight", "Clearcoat"), coat)
    if emission is not None:
        set_input(bsdf, ("Emission Color", "Emission"), emission)
        set_input(bsdf, ("Emission Strength",), emission_strength)
    return material


def assign_material(obj: bpy.types.Object, material: bpy.types.Material) -> None:
    if obj.type != "MESH":
        return
    obj.data.materials.clear()
    obj.data.materials.append(material)


def rounded_loop(width: float, depth: float, height: float, points: int = 40) -> list[tuple[float, float, float]]:
    exponent = 5.0
    result = []
    for index in range(points):
        angle = 2.0 * math.pi * index / points
        cos_angle = math.cos(angle)
        sin_angle = math.sin(angle)
        x = width * 0.5 * math.copysign(abs(cos_angle) ** (2.0 / exponent), cos_angle)
        z = depth * 0.5 * math.copysign(abs(sin_angle) ** (2.0 / exponent), sin_angle)
        result.append((x, height, z))
    return result


def realistic_keycap(name: str, bounds: tuple[Vector, Vector], root: bpy.types.Object, material: bpy.types.Material) -> bpy.types.Object:
    minimum, maximum = bounds
    width = maximum.x - minimum.x
    depth = maximum.z - minimum.z
    height = maximum.y - minimum.y
    center_x = (minimum.x + maximum.x) * 0.5
    center_z = (minimum.z + maximum.z) * 0.5
    bottom = maximum.y
    top = minimum.y
    levels = (
        (width * 0.97, depth * 0.97, bottom),
        (width * 0.94, depth * 0.94, bottom - height * 0.18),
        (width * 0.79, depth * 0.79, top + height * 0.10),
        (width * 0.76, depth * 0.76, top),
    )
    loops = [rounded_loop(loop_width, loop_depth, y) for loop_width, loop_depth, y in levels]
    vertices: list[tuple[float, float, float]] = []
    for loop in loops:
        vertices.extend((x + center_x, y, z + center_z) for x, y, z in loop)
    point_count = len(loops[0])
    faces: list[tuple[int, ...]] = []
    faces.append(tuple(reversed(range(point_count))))
    for level in range(len(loops) - 1):
        start = level * point_count
        next_start = (level + 1) * point_count
        for index in range(point_count):
            following = (index + 1) % point_count
            faces.append((start + index, start + following, next_start + following, next_start + index))

    inner_start = len(vertices)
    top_width, top_depth, top_y = levels[-1]
    for x, _, z in rounded_loop(top_width * 0.56, top_depth * 0.56, top_y + 0.42):
        vertices.append((x + center_x, top_y + 0.42, z + center_z))
    top_start = (len(loops) - 1) * point_count
    for index in range(point_count):
        following = (index + 1) % point_count
        faces.append((top_start + index, top_start + following, inner_start + following, inner_start + index))
    center_index = len(vertices)
    vertices.append((center_x, top_y + 0.56, center_z))
    for index in range(point_count):
        following = (index + 1) % point_count
        faces.append((inner_start + index, inner_start + following, center_index))

    mesh = bpy.data.meshes.new(f"{name}-realistic-mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    editable_mesh = bmesh.new()
    editable_mesh.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(editable_mesh, faces=editable_mesh.faces)
    editable_mesh.to_mesh(mesh)
    editable_mesh.free()
    obj = bpy.data.objects.new(f"render-{name}", mesh)
    bpy.context.collection.objects.link(obj)
    obj.parent = root
    assign_material(obj, material)
    bevel = obj.modifiers.new("Soft molded edges", "BEVEL")
    bevel.width = 0.34
    bevel.segments = 3
    return obj


def object_local_bounds(obj: bpy.types.Object) -> tuple[Vector, Vector]:
    points = [Vector(corner) for corner in obj.bound_box]
    return (
        Vector((min(point.x for point in points), min(point.y for point in points), min(point.z for point in points))),
        Vector((max(point.x for point in points), max(point.y for point in points), max(point.z for point in points))),
    )


def visible_meshes() -> list[bpy.types.Object]:
    return [obj for obj in bpy.context.scene.objects if obj.type == "MESH" and not obj.hide_render]


def world_bounds(objects: list[bpy.types.Object]) -> tuple[Vector, Vector]:
    points = [obj.matrix_world @ Vector(corner) for obj in objects for corner in obj.bound_box]
    return (
        Vector((min(point.x for point in points), min(point.y for point in points), min(point.z for point in points))),
        Vector((max(point.x for point in points), max(point.y for point in points), max(point.z for point in points))),
    )


def create_point_light(name: str, position: Vector, color: tuple[float, float, float], energy: float, radius: float) -> bpy.types.Object:
    data = bpy.data.lights.new(name, "POINT")
    data.color = color
    data.energy = energy
    data.shadow_soft_size = radius
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = position
    return obj


def create_area_light(name: str, position: tuple[float, float, float], color: tuple[float, float, float], energy: float, size: float, target: tuple[float, float, float]) -> bpy.types.Object:
    data = bpy.data.lights.new(name, "AREA")
    data.color = color
    data.energy = energy
    data.shape = "DISK"
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = position
    point_camera(obj, Vector(target), Vector((0.0, 0.0, 1.0)))
    return obj


def point_camera(obj: bpy.types.Object, target: Vector, up: Vector) -> None:
    forward = (target - obj.location).normalized()
    right = forward.cross(up).normalized()
    corrected_up = right.cross(forward).normalized()
    rotation = Matrix((right, corrected_up, -forward)).transposed().to_4x4()
    rotation.translation = obj.location
    obj.matrix_world = rotation


def create_camera() -> tuple[bpy.types.Object, bpy.types.Object]:
    data = bpy.data.cameras.new("Open Micro studio camera")
    camera = bpy.data.objects.new("Open Micro studio camera", data)
    bpy.context.collection.objects.link(camera)
    bpy.context.scene.camera = camera
    focus = bpy.data.objects.new("Camera focus", None)
    bpy.context.collection.objects.link(focus)
    data.dof.use_dof = True
    data.dof.focus_object = focus
    return camera, focus


def position_camera(camera: bpy.types.Object, focus: bpy.types.Object, position: tuple[float, float, float], target: tuple[float, float, float], lens: float, fstop: float) -> None:
    camera.location = position
    focus.location = target
    camera.data.lens = lens
    camera.data.dof.aperture_fstop = fstop
    point_camera(camera, Vector(target), Vector((0.0, 0.0, 1.0)))


def configure_compositor(scene: bpy.types.Scene) -> bool:
    try:
        tree = bpy.data.node_groups.new("Open Micro glow compositor", "CompositorNodeTree")
        scene.compositing_node_group = tree
        render_layers = tree.nodes.new("CompositorNodeRLayers")
        glare = tree.nodes.new("CompositorNodeGlare")
        glare.inputs["Type"].default_value = "Fog Glow"
        glare.inputs["Quality"].default_value = "High"
        glare.inputs["Threshold"].default_value = 0.45
        glare.inputs["Strength"].default_value = 0.32
        glare.inputs["Size"].default_value = 0.42
        tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        group_output = tree.nodes.new("NodeGroupOutput")
        tree.links.new(render_layers.outputs["Image"], glare.inputs["Image"])
        tree.links.new(glare.outputs["Image"], group_output.inputs["Image"])
        return True
    except (AttributeError, RuntimeError) as error:
        print(f"Compositor glare unavailable ({error}); continuing with physical emission", file=sys.stderr)
        return False


def configure_cycles(scene: bpy.types.Scene, samples: int) -> None:
    scene.render.engine = "BLENDER_EEVEE"
    try:
        scene.render.engine = "CYCLES"
        preferences = bpy.context.preferences.addons["cycles"].preferences
        preferences.compute_device_type = "METAL"
        preferences.refresh_devices()
        for device in preferences.devices:
            device.use = True
        scene.cycles.device = "GPU"
        print("Renderer: Cycles Metal")
    except (KeyError, AttributeError, TypeError, RuntimeError):
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        print("Renderer: Cycles CPU")
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.015
    scene.cycles.max_bounces = 10
    scene.cycles.transmission_bounces = 8
    scene.cycles.transparent_max_bounces = 8


def create_floor(material: bpy.types.Material) -> bpy.types.Object:
    bpy.ops.mesh.primitive_plane_add(size=0.7, location=(0.0, 0.0, -0.001))
    floor = bpy.context.object
    floor.name = "Studio floor"
    assign_material(floor, material)
    bevel = floor.modifiers.new("Floor bevel", "BEVEL")
    bevel.width = 0.015
    bevel.segments = 4
    return floor


def explosion_offset_mm(name: str, group: str) -> float:
    if name.startswith("rubber-foot-"):
        return -20.0
    if name == "aluminum-bottom":
        return 0.0
    if name == "battery":
        return 20.0
    if name == "sister-pcb" or group == "sister-components":
        return 40.0
    if name == "frosted-side-wall":
        return 60.0
    if name == "top-control-pcb" or group == "top-components":
        return 80.0
    if group == "controls":
        if "stem" in name or name in {"encoder-bushing", "encoder-shaft"}:
            return 120.0
        if name == "encoder-knob":
            return 140.0
        return 100.0
    if group == "keycaps" or name.startswith("render-vendor-keycap-"):
        return 140.0
    if group == "fasteners" or name.startswith("m2-fastener-"):
        return 160.0
    return 0.0


def render(scene: bpy.types.Scene, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(output)
    bpy.ops.render.render(write_still=True)
    print(f"Rendered {output}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assembly", type=Path, default=DEFAULT_ASSEMBLY)
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--layout", type=Path, default=DEFAULT_LAYOUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--samples", type=int, default=160)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1440)
    script_args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    args = parser.parse_args(script_args)

    spec = json.loads(args.spec.read_text())
    layout = json.loads(args.layout.read_text())
    groups = {part["name"]: part["group"] for part in spec["parts"]}
    side_sources = {item["reference"].lower(): item["logical_source"] for item in layout["side_emitters"]}

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.resolution_x = args.width
    scene.render.resolution_y = args.height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.render.image_settings.color_depth = "8"
    scene.render.resolution_percentage = 100
    scene.render.use_file_extension = True
    scene.render.engine = "BLENDER_EEVEE"
    if scene.world is None:
        scene.world = bpy.data.worlds.new("Open Micro studio world")
        scene.world.use_nodes = True
    scene.world.color = (0.004, 0.006, 0.010)
    if scene.world.use_nodes:
        background = scene.world.node_tree.nodes.get("Background")
        background.inputs["Color"].default_value = (0.004, 0.006, 0.012, 1.0)
        background.inputs["Strength"].default_value = 0.035
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        pass
    configure_cycles(scene, args.samples)
    glare_enabled = configure_compositor(scene)

    bpy.ops.import_scene.gltf(filepath=str(args.assembly.resolve()))
    roots = [obj for obj in scene.objects if obj.parent is None and obj.type == "EMPTY"]
    if len(roots) != 1:
        raise RuntimeError(f"expected one imported assembly root, found {[obj.name for obj in roots]}")
    root = roots[0]

    aluminum = principled_material("Studio dark anodized aluminum", (0.025, 0.032, 0.042, 1.0), metallic=0.88, roughness=0.24, coat=0.22)
    pcb = principled_material("Studio matte black PCB", (0.006, 0.009, 0.013, 1.0), metallic=0.08, roughness=0.34, coat=0.16)
    wall = principled_material("Studio frosted polycarbonate", (0.42, 0.56, 0.66, 1.0), roughness=0.28, transmission=0.62, coat=0.12)
    keycap = principled_material("Matte black PBT keycaps", (0.006, 0.008, 0.012, 1.0), roughness=0.68, coat=0.04)
    studio_black = principled_material("Studio black polymer", (0.008, 0.012, 0.018, 1.0), roughness=0.38, coat=0.15)
    floor_material = principled_material("Charcoal studio floor", (0.006, 0.009, 0.015, 1.0), metallic=0.18, roughness=0.25, coat=0.2)

    volume = wall.node_tree.nodes.new("ShaderNodeVolumePrincipled")
    set_input(volume, ("Color",), (0.68, 0.78, 0.86, 1.0))
    set_input(volume, ("Density",), 22.0)
    set_input(volume, ("Anisotropy",), 0.3)
    wall.node_tree.links.new(volume.outputs["Volume"], wall.node_tree.nodes.get("Material Output").inputs["Volume"])
    object_by_name = {obj.name: obj for obj in scene.objects}
    assign_material(object_by_name["aluminum-bottom"], aluminum)
    assign_material(object_by_name["frosted-side-wall"], wall)
    assign_material(object_by_name["sister-pcb"], pcb)
    assign_material(object_by_name["top-control-pcb"], pcb)
    for obj in scene.objects:
        if obj.type == "MESH" and (
            obj.name.startswith("hot-swap-socket-")
            or obj.name.startswith("mx-switch-")
            or obj.name in {"encoder-knob", "power-switch", "bottom-reset-switch", "df40-top-receptacle"}
        ):
            assign_material(obj, studio_black)

    replacement_keycaps: list[bpy.types.Object] = []
    for index in range(1, 13):
        original = object_by_name[f"vendor-keycap-{index:02d}"]
        replacement = realistic_keycap(original.name, object_local_bounds(original), root, keycap)
        replacement_keycaps.append(replacement)
        original.hide_render = True
        original.hide_viewport = True

    root.scale = (MM, MM, MM)
    bpy.context.view_layer.update()
    minimum, maximum = world_bounds(visible_meshes())
    root.location.x -= (minimum.x + maximum.x) * 0.5
    root.location.y -= (minimum.y + maximum.y) * 0.5
    root.location.z -= minimum.z
    bpy.context.view_layer.update()

    led_lights: dict[str, bpy.types.Object] = {}
    for index in range(1, 14):
        name = f"reverse-rgb-emitter-{index:02d}"
        obj = object_by_name[name]
        color = RGB_PALETTE[index - 1]
        material = principled_material(f"RGB key {index:02d}", (*color, 1.0), roughness=0.16, emission=(*color, 1.0), emission_strength=15.0)
        assign_material(obj, material)
        led_minimum, led_maximum = world_bounds([obj])
        position = (led_minimum + led_maximum) * 0.5 + Vector((0.0, 0.0, 0.0032))
        led_lights[name] = create_point_light(f"Key RGB light {index:02d}", position, color, 0.035, 0.0045)

    for reference, logical_source in side_sources.items():
        name = f"side-rgb-emitter-{reference}"
        obj = object_by_name[name]
        color = RGB_PALETTE[logical_source]
        material = principled_material(f"RGB wall {reference}", (*color, 1.0), roughness=0.14, emission=(*color, 1.0), emission_strength=20.0)
        assign_material(obj, material)
        led_minimum, led_maximum = world_bounds([obj])
        position = (led_minimum + led_maximum) * 0.5
        led_lights[name] = create_point_light(f"Wall RGB light {reference}", position, color, 0.060, 0.006)

    floor = create_floor(floor_material)
    camera, focus = create_camera()
    create_area_light("Warm key softbox", (0.12, -0.11, 0.19), (1.0, 0.86, 0.74), 0.95, 0.14, (0.0, 0.0, 0.025))
    create_area_light("Cool fill softbox", (-0.14, -0.08, 0.10), (0.44, 0.68, 1.0), 0.36, 0.12, (0.0, 0.0, 0.022))
    create_area_light("Rear rim softbox", (0.06, 0.16, 0.17), (0.36, 0.58, 1.0), 0.58, 0.10, (0.0, 0.0, 0.025))
    create_area_light("Top reflection strip", (-0.03, 0.02, 0.24), (1.0, 0.94, 0.88), 0.60, 0.08, (0.0, 0.0, 0.01))

    position_camera(camera, focus, (0.175, -0.205, 0.140), (0.0, 0.0, 0.027), 58.0, 5.6)
    floor.location.z = -0.001
    assembled_blend = args.output / "open-micro-illuminated-studio.blend"
    assembled_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(assembled_blend))
    render(scene, args.output / "open-micro-illuminated-hero.png")

    exploded_offsets: dict[str, float] = {}
    for obj in scene.objects:
        if obj.parent != root or obj.type != "MESH" or obj.hide_render:
            continue
        source_name = obj.name.removeprefix("render-")
        group = groups.get(source_name, "keycaps" if source_name.startswith("vendor-keycap-") else "")
        offset_mm = explosion_offset_mm(obj.name, group)
        if offset_mm:
            obj.location.y -= offset_mm
            exploded_offsets[source_name] = offset_mm
    for led_name, light in led_lights.items():
        source_group = groups.get(led_name, "")
        light.location.z += explosion_offset_mm(led_name, source_group) * MM
    bpy.context.view_layer.update()
    exploded_minimum, exploded_maximum = world_bounds(visible_meshes())
    floor.location.z = exploded_minimum.z - 0.0015
    position_camera(camera, focus, (0.280, -0.340, 0.260), (0.0, 0.0, 0.092), 60.0, 7.1)
    exploded_blend = args.output / "open-micro-illuminated-exploded.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(exploded_blend))
    render(scene, args.output / "open-micro-illuminated-exploded.png")

    metadata = {
        "format": "open-micro-blender-studio-render-v1",
        "source": str(args.assembly.relative_to(ROOT)),
        "renderer": scene.render.engine,
        "samples": args.samples,
        "resolution": [args.width, args.height],
        "keycap_visualization": "opaque matte-black MX-compatible XDA-style render geometry matching the matte dark PBT procurement intent",
        "rgb": {
            "reverse_key_emitters": 13,
            "side_wall_emitters": 8,
            "compositor_glare": glare_enabled,
        },
        "exploded_layer_step_mm": 20.0,
        "exploded_offsets_mm": dict(sorted(exploded_offsets.items())),
        "outputs": [
            "open-micro-illuminated-hero.png",
            "open-micro-illuminated-exploded.png",
            "open-micro-illuminated-studio.blend",
            "open-micro-illuminated-exploded.blend",
        ],
    }
    (args.output / "render-metadata.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    print(f"Render metadata: {args.output / 'render-metadata.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

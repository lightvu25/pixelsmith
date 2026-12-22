"""Headless Blender (>= 4.2 / 5.x) zero-compositor 3-pass pixel-art rig & asset worker.

Runs inside Blender via:
    blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
            --python render_pixel_rig.py -- --job /path/to/job.json

Design invariants:
  - Pure `bpy` + `bmesh` + `mathutils` + `bpy_extras` + stdlib (zero third-party deps).
  - ZERO compositor nodes (never touches `Scene.node_tree` or `Scene.compositing_node_group`).
  - Guards `mat.use_nodes = True` behind `bpy.app.version < (5, 0, 0)`.
  - Dynamically selects first available engine from `("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "CYCLES")`.
  - Pass A (Diffuse), Pass B (`Raw` OpenGL `+X/+Y/+Z` Normal), Pass C (`Raw` flat Part-ID) rendered
    in 3 batched loops over a single Blender launch to amortize shader compilation.
  - Supports `"draft_rig"` mode (from serialized `pixelsmith-rig25d/1` pose job) and `"ingest"` mode
    (`.blend`, `.glb`/`.gltf`, `.fbx`).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Euler, Matrix, Quaternion, Vector

UNIT = 1.0 / 16.0  # 16 rig pixels == 1.0 Blender unit

_PART_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_RESERVED_OVERLAY_PARTS = frozenset({"vfx_back", "detail_overlay", "vfx_front"})

_DISTINCT_PARTID_RGBS: Tuple[Tuple[int, int, int], ...] = (
    (255, 0, 0),
    (0, 255, 0),
    (0, 0, 255),
    (255, 255, 0),
    (0, 255, 255),
    (255, 0, 255),
    (255, 128, 0),
    (128, 0, 255),
    (0, 255, 128),
    (255, 0, 128),
    (128, 255, 0),
    (0, 128, 255),
)


# ---------------------------------------------------------------------------
# Blender 4.2 / 5.x / 6.0-safe Utilities
# ---------------------------------------------------------------------------


def _ensure_material_nodes(mat: Any) -> Any:
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    return mat.node_tree


def _socket(sockets: Any, *names: str) -> Any:
    for name in names:
        sock = sockets.get(name)
        if sock is not None:
            return sock
    return sockets[0]


def _select_render_engine(scene: Any) -> str:
    avail = {item.identifier for item in scene.render.bl_rna.properties["engine"].enum_items}
    for cand in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "CYCLES"):
        if cand in avail:
            scene.render.engine = cand
            return cand
    return str(scene.render.engine)


def _configure_render(scene: Any, width: int, height: int, *, view_transform: str = "Raw") -> None:
    _select_render_engine(scene)
    scene.render.resolution_x = int(width)
    scene.render.resolution_y = int(height)
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = 1.0
    scene.render.pixel_aspect_y = 1.0
    scene.render.film_transparent = True
    scene.render.filter_size = 0.01
    scene.render.dither_intensity = 0.0
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.render.use_border = False
    scene.render.use_crop_to_border = False
    for vl in scene.view_layers:
        if hasattr(vl, "material_override"):
            vl.material_override = None
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 15

    scene.view_settings.view_transform = view_transform
    if hasattr(scene.view_settings, "look"):
        scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0

    if hasattr(scene, "eevee"):
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = 1
        if hasattr(scene.eevee, "use_taa_reprojection"):
            scene.eevee.use_taa_reprojection = False
        if hasattr(scene.eevee, "use_shadows"):
            scene.eevee.use_shadows = False
    if hasattr(scene, "cycles"):
        if hasattr(scene.cycles, "samples"):
            scene.cycles.samples = 1
        if hasattr(scene.cycles, "use_denoising"):
            scene.cycles.use_denoising = False
        if hasattr(scene.cycles, "pixel_filter_type"):
            scene.cycles.pixel_filter_type = "BOX"


def _set_view_transform(scene: Any, view_transform: str) -> None:
    scene.view_settings.view_transform = view_transform
    if hasattr(scene.view_settings, "look"):
        scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0


def _assign_single_material(obj: Any, mat: Any) -> None:
    if obj.data is None:
        return
    if len(obj.material_slots) == 0:
        obj.data.materials.append(None)
    for slot in obj.material_slots:
        slot.link = "OBJECT"
        slot.material = mat


def _build_luminance_ramp(palette_rgb: Sequence[Sequence[int]], stops: int = 4) -> List[List[int]]:
    uniq: List[Tuple[int, int, int]] = []
    seen = set()
    for col in palette_rgb:
        t = (int(col[0]), int(col[1]), int(col[2]))
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    if not uniq:
        return [[40, 44, 60], [90, 130, 120], [160, 200, 150], [240, 240, 230]]
    ordered = sorted(uniq, key=lambda c: (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2], c))
    if len(ordered) <= stops:
        return [list(c) for c in ordered]
    idxs = [
        min(len(ordered) - 1, int(round(i * (len(ordered) - 1) / float(stops - 1))))
        for i in range(stops)
    ]
    return [list(ordered[i]) for i in idxs]


def _set_flat_shading(mesh: Any) -> None:
    if hasattr(mesh, "polygons"):
        for poly in mesh.polygons:
            poly.use_smooth = False


def _set_smooth_shading(mesh: Any) -> None:
    if hasattr(mesh, "polygons"):
        for poly in mesh.polygons:
            poly.use_smooth = True


# ---------------------------------------------------------------------------
# Pure Emission Shader Builders (Zero Compositor)
# ---------------------------------------------------------------------------


def _make_normal_material() -> Any:
    """Build exact pinned OpenGL (+X right, +Y up, +Z toward camera) Emission normal shader."""
    mat = bpy.data.materials.new(name="__pixelsmith_normal__")
    nt = _ensure_material_nodes(mat)
    nt.nodes.clear()

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    vt = nt.nodes.new("ShaderNodeVectorTransform")
    vt.vector_type = "NORMAL"
    vt.convert_from = "WORLD"
    vt.convert_to = "CAMERA"

    vm = nt.nodes.new("ShaderNodeVectorMath")
    vm.operation = "MULTIPLY_ADD"
    vm.inputs[1].default_value = (0.5, 0.5, -0.5)
    vm.inputs[2].default_value = (0.5, 0.5, 0.5)

    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0
    out = nt.nodes.new("ShaderNodeOutputMaterial")

    nt.links.new(geom.outputs["Normal"], vt.inputs["Vector"])
    nt.links.new(vt.outputs["Vector"], vm.inputs[0])
    nt.links.new(vm.outputs["Vector"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


def _make_partid_material(part_name: str, rgb: Sequence[int]) -> Any:
    """Build flat Emission Part-ID material for exact nearest-RGB extraction under Raw transform."""
    mat = bpy.data.materials.new(name=f"__pixelsmith_partid_{part_name}__")
    nt = _ensure_material_nodes(mat)
    nt.nodes.clear()

    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (
        float(rgb[0]) / 255.0,
        float(rgb[1]) / 255.0,
        float(rgb[2]) / 255.0,
        1.0,
    )
    em.inputs["Strength"].default_value = 1.0
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


def _make_diffuse_material(
    mat_name: str,
    ramp_rgb: Sequence[Sequence[int]],
    light_dir_b: Tuple[float, float, float],
    *,
    surface_detail: bool = True,
    cel_bands: Optional[int] = None,
    detail_scale: float = 1.0,
    shade_bias: float = 0.0,
    detail_preset: str = "armored",
    joint_shading: str = "seamless",
    use_uv_coords: bool = False,
) -> Any:
    """Build pure Emission stepped-ramp shader with non-swimming procedural surface detail.

    Rendered under `view_transform = "Raw"` so ramp RGB stops land directly on palette sRGB values
    with zero AgX/Filmic tone-curve distortion. Under `"seamless"`, removes `TexBrick` and joint
    cuffs in favor of directional `dot(Normal, light_dir)` + clamped anisotropic 3D `ShaderNodeTexNoise`
    locked to cylindrical limb `UV` (`use_uv_coords=True`) or rigid `Object` coords (`torso`/`head`)
    plus a subtle lit-side-only `LayerWeight` (`Fresnel`) rim, honoring explicit `cel_bands`
    strictly even when `surface_detail=True`. Under `"articulated"`, preserves the legacy shader.
    """
    mat = bpy.data.materials.new(name=f"__pixelsmith_diff_{mat_name}__")
    nt = _ensure_material_nodes(mat)
    nt.nodes.clear()

    lx, ly, lz = light_dir_b
    l_mag = math.sqrt(lx * lx + ly * ly + lz * lz)
    if l_mag <= 1e-8:
        lx, ly, lz = (-0.58, -0.42, 0.70)
    else:
        lx, ly, lz = (lx / l_mag, ly / l_mag, lz / l_mag)

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    dot = nt.nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = (lx, ly, lz)
    nt.links.new(geom.outputs["Normal"], dot.inputs[0])

    is_articulated = joint_shading == "articulated"
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.clamp = True
    mr.inputs["From Min"].default_value = -1.0
    mr.inputs["From Max"].default_value = 1.0
    mr.inputs["To Min"].default_value = max(0.02, min(0.45, (0.12 if is_articulated else 0.06) + shade_bias))
    mr.inputs["To Max"].default_value = max(0.58, min(0.98, (0.90 if is_articulated else 0.95) + shade_bias))
    nt.links.new(dot.outputs["Value"], mr.inputs["Value"])

    base_shade_socket = mr.outputs["Result"]
    shade_socket = base_shade_socket

    if surface_detail and detail_preset != "none":
        tc = nt.nodes.new("ShaderNodeTexCoord")
        if is_articulated:
            # Legacy articulated mode: orthogonal Brick armor plates + horizontal Wave + Fresnel rim
            mapping = nt.nodes.new("ShaderNodeMapping")
            mapping.vector_type = "POINT"
            mapping.inputs["Rotation"].default_value = (math.radians(90.0), 0.0, 0.0)
            nt.links.new(tc.outputs["Object"], mapping.inputs["Vector"])

            brick = nt.nodes.new("ShaderNodeTexBrick")
            brick.offset = 0.5
            brick.squash = 1.0
            brick.inputs["Color1"].default_value = (0.62, 0.62, 0.62, 1.0)
            brick.inputs["Color2"].default_value = (0.42, 0.42, 0.42, 1.0)
            brick.inputs["Mortar"].default_value = (0.14, 0.14, 0.14, 1.0)
            brick.inputs["Scale"].default_value = 1.15 * detail_scale
            brick.inputs["Mortar Size"].default_value = 0.052
            brick.inputs["Mortar Smooth"].default_value = 0.0
            brick.inputs["Bias"].default_value = 0.0
            brick.inputs["Brick Width"].default_value = 1.05
            brick.inputs["Row Height"].default_value = 0.72
            nt.links.new(mapping.outputs["Vector"], brick.inputs["Vector"])

            brick_bw = nt.nodes.new("ShaderNodeRGBToBW")
            nt.links.new(brick.outputs["Color"], brick_bw.inputs["Color"])
            brick_ctr = nt.nodes.new("ShaderNodeMath")
            brick_ctr.operation = "SUBTRACT"
            brick_ctr.inputs[1].default_value = 0.5
            nt.links.new(brick_bw.outputs["Val"], brick_ctr.inputs[0])
            brick_wt = nt.nodes.new("ShaderNodeMath")
            brick_wt.operation = "MULTIPLY"
            is_limb_mat = mat_name.startswith(("hand_", "foot_", "fore_", "hind_", "pseudopod_"))
            base_brick_wt = 0.26 if detail_preset != "slime_translucent" else 0.14
            brick_wt.inputs[1].default_value = base_brick_wt * (0.75 if is_limb_mat else 1.0)
            nt.links.new(brick_ctr.outputs["Value"], brick_wt.inputs[0])

            wave = nt.nodes.new("ShaderNodeTexWave")
            wave.wave_type = "BANDS"
            wave.bands_direction = "Z"
            wave.wave_profile = "SIN"
            wave.inputs["Scale"].default_value = 0.85 * detail_scale
            wave.inputs["Distortion"].default_value = 0.0
            wave.inputs["Detail"].default_value = 0.0
            nt.links.new(tc.outputs["Object"], wave.inputs["Vector"])

            wave_ctr = nt.nodes.new("ShaderNodeMath")
            wave_ctr.operation = "SUBTRACT"
            wave_ctr.inputs[1].default_value = 0.5
            nt.links.new(_socket(wave.outputs, "Factor", "Fac"), wave_ctr.inputs[0])
            wave_wt = nt.nodes.new("ShaderNodeMath")
            wave_wt.operation = "MULTIPLY"
            base_wave_wt = 0.20 if detail_preset != "slime_translucent" else 0.14
            wave_wt.inputs[1].default_value = base_wave_wt * (0.75 if is_limb_mat else 1.0)
            nt.links.new(wave_ctr.outputs["Value"], wave_wt.inputs[0])

            lw = nt.nodes.new("ShaderNodeLayerWeight")
            lw.inputs["Blend"].default_value = 0.28
            rim_wt = nt.nodes.new("ShaderNodeMath")
            rim_wt.operation = "MULTIPLY"
            rim_wt.inputs[1].default_value = 0.12
            nt.links.new(lw.outputs["Fresnel"], rim_wt.inputs[0])

            add1 = nt.nodes.new("ShaderNodeMath")
            add1.operation = "ADD"
            nt.links.new(shade_socket, add1.inputs[0])
            nt.links.new(brick_wt.outputs["Value"], add1.inputs[1])

            add2 = nt.nodes.new("ShaderNodeMath")
            add2.operation = "ADD"
            nt.links.new(add1.outputs["Value"], add2.inputs[0])
            nt.links.new(wave_wt.outputs["Value"], add2.inputs[1])

            add3 = nt.nodes.new("ShaderNodeMath")
            add3.operation = "ADD"
            add3.use_clamp = True
            nt.links.new(add2.outputs["Value"], add3.inputs[0])
            nt.links.new(rim_wt.outputs["Value"], add3.inputs[1])

            shade_socket = add3.outputs["Value"]
        else:
            # Seamless organic modulation (T2_wide): clamped anisotropic 3D noise so macro
            # directional light (dot(N, L)) always dominates, plus subtle lit-side-only rim lift.
            noise = nt.nodes.new("ShaderNodeTexNoise")
            noise.noise_dimensions = "3D"
            noise.inputs["Detail"].default_value = 1.5
            noise.inputs["Roughness"].default_value = 0.47
            if use_uv_coords:
                sep = nt.nodes.new("ShaderNodeSeparateXYZ")
                nt.links.new(tc.outputs["UV"], sep.inputs["Vector"])
                mul_2pi = nt.nodes.new("ShaderNodeMath")
                mul_2pi.operation = "MULTIPLY"
                mul_2pi.inputs[1].default_value = 2.0 * math.pi
                nt.links.new(sep.outputs["X"], mul_2pi.inputs[0])
                cos_u = nt.nodes.new("ShaderNodeMath")
                cos_u.operation = "COSINE"
                nt.links.new(mul_2pi.outputs["Value"], cos_u.inputs[0])
                sin_u = nt.nodes.new("ShaderNodeMath")
                sin_u.operation = "SINE"
                nt.links.new(mul_2pi.outputs["Value"], sin_u.inputs[0])
                mul_v = nt.nodes.new("ShaderNodeMath")
                mul_v.operation = "MULTIPLY"
                mul_v.inputs[1].default_value = 3.2
                nt.links.new(sep.outputs["Y"], mul_v.inputs[0])
                comb = nt.nodes.new("ShaderNodeCombineXYZ")
                nt.links.new(cos_u.outputs["Value"], comb.inputs["X"])
                nt.links.new(sin_u.outputs["Value"], comb.inputs["Y"])
                nt.links.new(mul_v.outputs["Value"], comb.inputs["Z"])
                noise.inputs["Scale"].default_value = 6.5 * detail_scale
                nt.links.new(comb.outputs["Vector"], noise.inputs["Vector"])
                base_amp = 0.23
            else:
                mp = nt.nodes.new("ShaderNodeMapping")
                mp.vector_type = "POINT"
                mp.inputs["Scale"].default_value = (0.68, 0.68, 2.4)
                nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
                noise.inputs["Scale"].default_value = 7.5 * detail_scale
                nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
                base_amp = 0.19
            amp = base_amp * (0.55 if detail_preset == "slime_translucent" else 1.0)

            mr_n = nt.nodes.new("ShaderNodeMapRange")
            mr_n.clamp = True
            mr_n.inputs["From Min"].default_value = 0.28
            mr_n.inputs["From Max"].default_value = 0.72
            mr_n.inputs["To Min"].default_value = -amp
            mr_n.inputs["To Max"].default_value = amp
            nt.links.new(_socket(noise.outputs, "Factor", "Fac"), mr_n.inputs["Value"])

            add_n = nt.nodes.new("ShaderNodeMath")
            add_n.operation = "ADD"
            add_n.use_clamp = True
            nt.links.new(base_shade_socket, add_n.inputs[0])
            nt.links.new(mr_n.outputs["Result"], add_n.inputs[1])

            lw = nt.nodes.new("ShaderNodeLayerWeight")
            lw.inputs["Blend"].default_value = 0.25
            rim_wt = nt.nodes.new("ShaderNodeMath")
            rim_wt.operation = "MULTIPLY"
            rim_wt.inputs[1].default_value = 0.06
            nt.links.new(lw.outputs["Fresnel"], rim_wt.inputs[0])
            rim_lit = nt.nodes.new("ShaderNodeMath")
            rim_lit.operation = "MULTIPLY"
            nt.links.new(rim_wt.outputs["Value"], rim_lit.inputs[0])
            nt.links.new(base_shade_socket, rim_lit.inputs[1])

            add_r = nt.nodes.new("ShaderNodeMath")
            add_r.operation = "ADD"
            add_r.use_clamp = True
            nt.links.new(add_n.outputs["Value"], add_r.inputs[0])
            nt.links.new(rim_lit.outputs["Value"], add_r.inputs[1])
            shade_socket = add_r.outputs["Value"]

    # Stepped CONSTANT ColorRamp locked to palette ramp RGBs
    stops_rgb = [tuple(int(c) for c in col) for col in ramp_rgb]
    if not stops_rgb:
        stops_rgb = [(40, 40, 60), (110, 120, 140), (190, 200, 215), (244, 244, 244)]
    clamp_ramp = (
        cel_bands is not None
        and cel_bands >= 1
        and len(stops_rgb) > cel_bands
        and (not is_articulated or not surface_detail)
    )
    if clamp_ramp:
        assert cel_bands is not None
        if cel_bands == 1:
            stops_rgb = [stops_rgb[len(stops_rgb) // 2]]
        else:
            idxs = [
                min(len(stops_rgb) - 1, int(round(i * (len(stops_rgb) - 1) / float(cel_bands - 1))))
                for i in range(cel_bands)
            ]
            stops_rgb = [stops_rgb[i] for i in idxs]

    cr = nt.nodes.new("ShaderNodeValToRGB")
    cr.color_ramp.interpolation = "CONSTANT"
    elems = cr.color_ramp.elements
    while len(elems) > 1:
        elems.remove(elems[-1])

    n_stops = len(stops_rgb)
    for i, (r, g, b) in enumerate(stops_rgb):
        pos = float(i) / float(n_stops)
        el = elems[0] if i == 0 else elems.new(pos)
        el.position = pos
        el.color = (r / 255.0, g / 255.0, b / 255.0, 1.0)

    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0
    out = nt.nodes.new("ShaderNodeOutputMaterial")

    nt.links.new(shade_socket, _socket(cr.inputs, "Factor", "Fac"))
    nt.links.new(cr.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


# ---------------------------------------------------------------------------
# Camera Framing & Anchor Projection
# ---------------------------------------------------------------------------


def _setup_ortho_camera(
    scene: Any,
    width: int,
    height: int,
    ground_y: int,
    *,
    camera_view: str = "side",
    elevation_deg: float = 0.0,
) -> Any:
    """Place an orthographic camera so world `Z = 0` projects cleanly to pixel row `ground_y`."""
    cam_data = bpy.data.cameras.new(name="__pixelsmith_ortho_cam__")
    cam_data.type = "ORTHO"
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.ortho_scale = float(width) * UNIT
    cam_data.clip_start = 0.05
    cam_data.clip_end = 500.0

    cam_obj = bpy.data.objects.new(name="__pixelsmith_ortho_cam__", object_data=cam_data)
    scene.collection.objects.link(cam_obj)

    # Pixel row `ground_y` center NDC: v = (H - 1 - ground_y + 0.5) / H
    # For pixel row `ground_y`, bottom edge is (H - 1 - ground_y) / H, center is +0.5/H above bottom.
    # Place Z=0 at pixel center of ground_y so vertices clamped to Z>=0 touch ground_y and never sink below!
    ground_z0_ndc = (float(height) - 1.0 - float(ground_y) + 0.5) / float(height)
    cam_z_target = (0.5 - ground_z0_ndc) * float(height) * UNIT

    dist = max(12.0, float(max(width, height)) * UNIT * 2.5)
    yaw_rad = math.radians(22.0) if camera_view == "3/4" else 0.0
    eff_elev_deg = elevation_deg if abs(elevation_deg) > 1e-6 else (12.0 if camera_view == "3/4" else 0.0)
    elev_rad = math.radians(eff_elev_deg)

    # Offset camera along viewing ray from target (0, 0, cam_z_target)
    # At yaw=0, elev=0: cam at (0, -dist, cam_z_target) looking along +Y with +Z up
    horiz = dist * math.cos(elev_rad)
    cam_loc = Vector((
        horiz * math.sin(yaw_rad),
        -horiz * math.cos(yaw_rad),
        cam_z_target + dist * math.sin(elev_rad),
    ))
    target = Vector((0.0, 0.0, cam_z_target))
    direction = (target - cam_loc).normalized()
    cam_obj.location = cam_loc
    cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam_obj
    bpy.context.view_layer.update()
    return cam_obj


def _project_world_to_pixel(scene: Any, cam_obj: Any, pt_world: Vector, width: int, height: int) -> Tuple[float, float]:
    co = world_to_camera_view(scene, cam_obj, pt_world)
    px = float(co.x) * float(width) - 0.5
    py = float(height) - 0.5 - float(co.y) * float(height)
    px = max(0.0, min(float(width - 1), px))
    py = max(0.0, min(float(height - 1), py))
    return (round(px, 2), round(py, 2))


def _compute_world_bounds_and_min_ndc_y(
    scene: Any,
    cam_obj: Any,
    mesh_objs: Sequence[Any],
    *,
    use_evaluated: bool = False,
) -> Tuple[Vector, Vector, float]:
    """Compute world-space (min_v, max_v) and minimum camera-NDC y across `mesh_objs`."""
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    min_ndc_y = float("inf")
    depsgraph = bpy.context.evaluated_depsgraph_get() if use_evaluated else None

    for obj in mesh_objs:
        if obj.type != "MESH" or obj.data is None:
            continue
        if use_evaluated and depsgraph is not None:
            eval_obj = obj.evaluated_get(depsgraph)
            mesh = eval_obj.to_mesh()
            mw = eval_obj.matrix_world.copy()
        else:
            eval_obj = None
            mesh = obj.data
            mw = obj.matrix_world.copy()
        try:
            for v in mesh.vertices:
                wco = mw @ v.co
                if wco.x < min_x:
                    min_x = wco.x
                if wco.y < min_y:
                    min_y = wco.y
                if wco.z < min_z:
                    min_z = wco.z
                if wco.x > max_x:
                    max_x = wco.x
                if wco.y > max_y:
                    max_y = wco.y
                if wco.z > max_z:
                    max_z = wco.z
                if cam_obj is not None:
                    co_ndc = world_to_camera_view(scene, cam_obj, wco)
                    if co_ndc.y < min_ndc_y:
                        min_ndc_y = float(co_ndc.y)
        finally:
            if eval_obj is not None:
                eval_obj.to_mesh_clear()

    if not math.isfinite(min_z):
        return Vector((0.0, 0.0, 0.0)), Vector((0.0, 0.0, 0.0)), 0.5
    return Vector((min_x, min_y, min_z)), Vector((max_x, max_y, max_z)), min_ndc_y


# ---------------------------------------------------------------------------
# Faceted Low-Poly Geometry Builders (`draft_rig` mode)
# ---------------------------------------------------------------------------


def _bm_add_box(bm: Any, center: Tuple[float, float, float], size: Tuple[float, float, float], *, rot: Tuple[float, float, float] = (0.0, 0.0, 0.0)) -> None:
    mat = (
        Matrix.Translation(Vector(center))
        @ Euler(rot, "XYZ").to_matrix().to_4x4()
        @ Matrix.Diagonal((size[0], size[1], size[2], 1.0))
    )
    bmesh.ops.create_cube(bm, size=1.0, matrix=mat)


def _bm_add_ellipsoid(
    bm: Any,
    center: Tuple[float, float, float],
    radii: Tuple[float, float, float],
    *,
    u_segs: int = 10,
    v_segs: int = 7,
) -> None:
    mat = Matrix.Translation(Vector(center)) @ Matrix.Diagonal((radii[0], radii[1], radii[2], 1.0))
    bmesh.ops.create_uvsphere(bm, u_segments=u_segs, v_segments=v_segs, radius=1.0, matrix=mat)


def _bm_add_tapered_frustum(
    bm: Any,
    z0: float,
    z1: float,
    r0: float,
    r1: float,
    *,
    segs: int = 8,
    center_xy: Tuple[float, float] = (0.0, 0.0),
) -> None:
    h = max(1e-4, abs(z1 - z0))
    zm = 0.5 * (z0 + z1)
    mat = Matrix.Translation(Vector((center_xy[0], center_xy[1], zm)))
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segs,
        radius1=max(1e-4, r0),
        radius2=max(1e-4, r1),
        depth=h,
        matrix=mat,
    )


def _create_mesh_object(scene: Any, name: str, bm: Any, *, smooth: bool = False) -> Any:
    mesh = bpy.data.meshes.new(name=name)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    if smooth:
        _set_smooth_shading(mesh)
    else:
        _set_flat_shading(mesh)
    obj = bpy.data.objects.new(name=name, object_data=mesh)
    scene.collection.objects.link(obj)
    return obj


_CONTINUOUS_LIMB_RING_VS: Tuple[float, ...] = (
    0.04, 0.10, 0.25, 0.38, 0.45, 0.50, 0.55, 0.70, 0.86, 0.94, 0.98,
)


def _build_torso_mesh(
    scene: Any,
    arch: str,
    rx: float,
    ry: float,
    rz: float,
    *,
    joint_shading: str = "seamless",
) -> Any:
    """Build torso mesh in local space around (0, 0, 0) (smooth organic under seamless, faceted under articulated)."""
    bm = bmesh.new()
    is_seamless = joint_shading != "articulated"
    if arch == "slime_blob":
        _bm_add_ellipsoid(bm, (0.0, 0.0, 0.0), (rx, ry, rz), u_segs=12, v_segs=8)
        _bm_add_ellipsoid(bm, (0.0, -0.15 * ry, -0.25 * rz), (rx * 1.05, ry * 0.9, rz * 0.55), u_segs=10, v_segs=6)
    elif arch == "quadruped":
        if is_seamless:
            # Smooth organic barrel chest, ribcage, haunch, neck bridge, and tapered tail
            _bm_add_ellipsoid(bm, (0.0, 0.0, 0.0), (rx, ry, rz), u_segs=14, v_segs=10)
            _bm_add_ellipsoid(bm, (0.30 * rx, 0.0, 0.10 * rz), (0.58 * rx, 0.96 * ry, 0.86 * rz), u_segs=12, v_segs=8)
            _bm_add_ellipsoid(bm, (-0.36 * rx, 0.0, 0.06 * rz), (0.54 * rx, 0.88 * ry, 0.80 * rz), u_segs=12, v_segs=8)
            _bm_add_ellipsoid(bm, (0.66 * rx, 0.0, 0.28 * rz), (0.38 * rx, 0.68 * ry, 0.56 * rz), u_segs=10, v_segs=8)
            _bm_add_ellipsoid(bm, (-0.82 * rx, 0.0, 0.24 * rz), (0.32 * rx, 0.30 * ry, 0.24 * rz), u_segs=8, v_segs=6)
            _bm_add_ellipsoid(bm, (-1.04 * rx, 0.0, 0.42 * rz), (0.26 * rx, 0.22 * ry, 0.20 * rz), u_segs=8, v_segs=6)
        else:
            # Barrel chest + ribcage + haunch + collar band + short tail stub
            _bm_add_ellipsoid(bm, (0.0, 0.0, 0.0), (rx, ry, rz), u_segs=12, v_segs=8)
            _bm_add_box(bm, (0.28 * rx, 0.0, 0.12 * rz), (0.65 * rx, 1.85 * ry, 1.45 * rz))
            _bm_add_box(bm, (-0.34 * rx, 0.0, 0.04 * rz), (0.58 * rx, 1.65 * ry, 1.30 * rz))
            _bm_add_box(bm, (0.62 * rx, 0.0, 0.28 * rz), (0.35 * rx, 1.50 * ry, 1.10 * rz))
            _bm_add_box(bm, (-0.88 * rx, 0.0, 0.30 * rz), (0.45 * rx, 0.55 * ry, 0.45 * rz), rot=(0.0, -0.45, 0.0))
    else:
        if is_seamless:
            # Smooth sculpted torso core, lower waist/pelvis, chest cuirass, and collar gorget
            _bm_add_ellipsoid(bm, (0.0, 0.0, 0.18 * rz), (0.98 * rx, 0.95 * ry, 0.72 * rz), u_segs=14, v_segs=10)
            _bm_add_ellipsoid(bm, (0.0, 0.0, -0.45 * rz), (0.76 * rx, 0.86 * ry, 0.52 * rz), u_segs=12, v_segs=8)
            _bm_add_ellipsoid(bm, (0.0, -0.32 * ry, 0.25 * rz), (0.78 * rx, 0.62 * ry, 0.48 * rz), u_segs=12, v_segs=8)
            _bm_add_ellipsoid(bm, (0.0, 0.0, 0.82 * rz), (0.68 * rx, 0.76 * ry, 0.24 * rz), u_segs=10, v_segs=6)
        else:
            # Humanoid / heavy_boss: faceted cuirass, chest armor plates, shoulder yoke, waist belt, buckle, tassets
            _bm_add_tapered_frustum(bm, -0.92 * rz, 0.92 * rz, r0=0.72 * rx, r1=1.02 * rx, segs=8)
            # Scale Y to match depth thickness cleanly
            for v in bm.verts:
                if rx > 1e-6:
                    v.co.y *= (ry / rx)
            # Sculpted chest cuirass front/back plates
            _bm_add_box(bm, (0.0, -0.58 * ry, 0.28 * rz), (1.55 * rx, 0.75 * ry, 0.92 * rz))
            _bm_add_box(bm, (0.0, 0.52 * ry, 0.22 * rz), (1.42 * rx, 0.65 * ry, 0.88 * rz))
            # Upper collar / gorget rim
            _bm_add_box(bm, (0.0, 0.0, 0.84 * rz), (1.35 * rx, 1.65 * ry, 0.30 * rz))
            # Waist belt + center buckle block
            _bm_add_box(bm, (0.0, 0.0, -0.40 * rz), (1.72 * rx, 1.95 * ry, 0.32 * rz))
            _bm_add_box(bm, (0.0, -0.92 * ry, -0.40 * rz), (0.55 * rx, 0.38 * ry, 0.44 * rz))
            # Hip tasset plates (left/right)
            _bm_add_box(bm, (-0.58 * rx, -0.15 * ry, -0.78 * rz), (0.68 * rx, 1.55 * ry, 0.45 * rz))
            _bm_add_box(bm, (0.58 * rx, -0.15 * ry, -0.78 * rz), (0.68 * rx, 1.55 * ry, 0.45 * rz))
            # Raised chest center ridge / sternum trim
            _bm_add_box(bm, (0.0, -0.95 * ry, 0.30 * rz), (0.34 * rx, 0.25 * ry, 0.80 * rz))

    return _create_mesh_object(scene, "part_torso", bm, smooth=(is_seamless or arch == "slime_blob"))


def _build_head_mesh(
    scene: Any,
    arch: str,
    rx: float,
    ry: float,
    rz: float,
    *,
    joint_shading: str = "seamless",
) -> Any:
    """Build helm / creature head mesh in local space around (0, 0, 0)."""
    bm = bmesh.new()
    is_seamless = joint_shading != "articulated"
    if arch == "slime_blob":
        _bm_add_ellipsoid(bm, (0.0, 0.0, 0.0), (rx, ry, rz), u_segs=10, v_segs=7)
    elif is_seamless and arch == "quadruped":
        _bm_add_ellipsoid(bm, (0.0, 0.0, 0.0), (rx, ry, rz), u_segs=12, v_segs=8)
        _bm_add_ellipsoid(bm, (0.68 * rx, 0.0, -0.08 * rz), (0.64 * rx, 0.62 * ry, 0.52 * rz), u_segs=10, v_segs=7)
        _bm_add_ellipsoid(bm, (0.45 * rx, 0.0, -0.36 * rz), (0.52 * rx, 0.54 * ry, 0.36 * rz), u_segs=10, v_segs=6)
        _bm_add_ellipsoid(bm, (-0.18 * rx, -0.56 * ry, 0.72 * rz), (0.26 * rx, 0.22 * ry, 0.44 * rz), u_segs=8, v_segs=6)
        _bm_add_ellipsoid(bm, (-0.18 * rx, 0.56 * ry, 0.72 * rz), (0.26 * rx, 0.22 * ry, 0.44 * rz), u_segs=8, v_segs=6)
    elif is_seamless:
        _bm_add_ellipsoid(bm, (0.0, 0.0, 0.0), (rx, ry, rz), u_segs=12, v_segs=8)
        _bm_add_ellipsoid(bm, (0.38 * rx, 0.0, 0.12 * rz), (0.62 * rx, 0.74 * ry, 0.28 * rz), u_segs=10, v_segs=6)
        _bm_add_ellipsoid(bm, (0.26 * rx, 0.0, -0.45 * rz), (0.64 * rx, 0.68 * ry, 0.32 * rz), u_segs=10, v_segs=6)
        _bm_add_ellipsoid(bm, (-0.05 * rx, 0.0, 0.85 * rz), (0.72 * rx, 0.28 * ry, 0.28 * rz), u_segs=10, v_segs=6)
    else:
        _bm_add_ellipsoid(bm, (0.0, 0.0, 0.0), (rx, ry, rz), u_segs=10, v_segs=7)
        # Brow visor plate (facing +X forward in side view!)
        _bm_add_box(bm, (0.55 * rx, 0.0, 0.14 * rz), (0.95 * rx, 1.48 * ry, 0.42 * rz))
        # Jaw / chin guard
        _bm_add_box(bm, (0.32 * rx, 0.0, -0.52 * rz), (1.15 * rx, 1.32 * ry, 0.48 * rz))
        # Helmet crest ridge along top
        _bm_add_box(bm, (-0.05 * rx, 0.0, 0.92 * rz), (1.45 * rx, 0.45 * ry, 0.42 * rz))
        # Side cheek plates
        _bm_add_box(bm, (0.0, -0.82 * ry, -0.12 * rz), (1.05 * rx, 0.38 * ry, 0.85 * rz))
        _bm_add_box(bm, (0.0, 0.82 * ry, -0.12 * rz), (1.05 * rx, 0.38 * ry, 0.85 * rz))
    return _create_mesh_object(scene, "part_head", bm, smooth=(is_seamless or arch == "slime_blob"))


def _build_continuous_limb_mesh(scene: Any, name: str, *, segs: int = 10) -> Any:
    """Create a fixed-topology welded multi-ring limb tube with persistent seam-free loop UVs."""
    n_rings = len(_CONTINUOUS_LIMB_RING_VS)
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    pole0 = bm.verts.new((0.0, 0.0, 0.0))
    rings = []
    for ri in range(n_rings):
        ring = [
            bm.verts.new((math.cos(2.0 * math.pi * j / segs), math.sin(2.0 * math.pi * j / segs), -float(ri)))
            for j in range(segs)
        ]
        rings.append(ring)
    pole1 = bm.verts.new((0.0, 0.0, -float(n_rings)))

    for j in range(segs):
        jn = (j + 1) % segs
        u0, u1 = float(j) / segs, float(j + 1) / segs
        face = bm.faces.new((pole0, rings[0][jn], rings[0][j]))
        face.smooth = True
        face.loops[0][uv_layer].uv = (0.5 * (u0 + u1), 0.0)
        face.loops[1][uv_layer].uv = (u1, _CONTINUOUS_LIMB_RING_VS[0])
        face.loops[2][uv_layer].uv = (u0, _CONTINUOUS_LIMB_RING_VS[0])

    for ri in range(n_rings - 1):
        v0, v1 = _CONTINUOUS_LIMB_RING_VS[ri], _CONTINUOUS_LIMB_RING_VS[ri + 1]
        for j in range(segs):
            jn = (j + 1) % segs
            u0, u1 = float(j) / segs, float(j + 1) / segs
            face = bm.faces.new((rings[ri][j], rings[ri][jn], rings[ri + 1][jn], rings[ri + 1][j]))
            face.smooth = True
            face.loops[0][uv_layer].uv = (u0, v0)
            face.loops[1][uv_layer].uv = (u1, v0)
            face.loops[2][uv_layer].uv = (u1, v1)
            face.loops[3][uv_layer].uv = (u0, v1)

    last_ring = rings[-1]
    vl = _CONTINUOUS_LIMB_RING_VS[-1]
    for j in range(segs):
        jn = (j + 1) % segs
        u0, u1 = float(j) / segs, float(j + 1) / segs
        face = bm.faces.new((last_ring[j], last_ring[jn], pole1))
        face.smooth = True
        face.loops[0][uv_layer].uv = (u0, vl)
        face.loops[1][uv_layer].uv = (u1, vl)
        face.loops[2][uv_layer].uv = (0.5 * (u0 + u1), 1.0)

    obj = _create_mesh_object(scene, name, bm, smooth=True)
    obj["_segs"] = int(segs)
    return obj


def _update_continuous_limb_mesh_vertices(
    mesh_obj: Any,
    p_o: Vector,
    p_e: Vector,
    p_t: Vector,
    r_up: float,
    r_mid: float,
    r_tip: float,
    *,
    is_foot: bool = False,
    arch: str = "humanoid",
) -> None:
    """Update welded tube vertices via parallel-transport frames with miter clamped <= 1.35."""
    segs = int(mesh_obj.get("_segs", 10))
    v1 = p_e - p_o
    l1 = v1.length
    t1 = v1 / l1 if l1 > 1e-5 else Vector((0.0, 0.0, -1.0))
    v2 = p_t - p_e
    l2 = v2.length
    t2 = v2 / l2 if l2 > 1e-5 else t1.copy()

    y_axis = Vector((0.0, 1.0, 0.0))
    ref = y_axis if abs(t1.dot(y_axis)) < 0.9 else Vector((1.0, 0.0, 0.0))
    n1 = (ref - t1 * t1.dot(ref)).normalized()
    # Keep (n1, b1, -t1) right-handed (det = +1) to match _build_continuous_limb_mesh's (X, Y, +Z) winding.
    b1 = n1.cross(t1).normalized()

    dot12 = max(-1.0, min(1.0, t1.dot(t2)))
    bend_ang = math.acos(dot12)
    if bend_ang <= 1e-4:
        q_half = Quaternion()
        q_full = Quaternion()
        miter = 1.0
    else:
        axis = t1.cross(t2)
        if axis.length > 1e-5:
            axis.normalize()
        else:
            axis = b1.copy()
        q_half = Quaternion(axis, 0.5 * bend_ang)
        q_full = Quaternion(axis, bend_ang)
        if bend_ang <= math.radians(135.0):
            miter = min(1.35, 1.0 / max(0.2, math.cos(0.5 * bend_ang)))
        else:
            # Ease cleanly back toward 1.0 on hairpin foldbacks so 180 deg elbows never spike or invert.
            miter = 1.0 + 0.35 * max(0.0, (math.pi - bend_ang) / math.radians(45.0))

    n_mid = (q_half @ n1).normalized()
    b_mid = (q_half @ b1).normalized()
    n2 = (q_full @ n1).normalized()
    b2 = (q_full @ b1).normalized()

    # Place bend shoulder rings strictly clear of Ring 5's inner corner along -t1 / +t2
    # so elbow rings never cross or invert even on 90..180 deg bends.
    sin_h = math.sin(0.5 * bend_ang)
    off1 = min(0.32 * l1, r_mid * sin_h * miter + 0.08 * r_mid)
    off2 = min(0.32 * l2, r_mid * sin_h * miter + 0.08 * r_mid)
    if sin_h > 1e-4:
        max_safe_miter = max(0.05, min(off1, off2) * 0.92 / max(1e-5, r_mid * sin_h))
        miter = min(miter, max_safe_miter)

    t_mid = (q_half @ t1).normalized()
    bend_in = (axis.cross(t_mid).normalized() if bend_ang > 1e-4 else Vector((0.0, 0.0, 0.0)))

    s3 = min(0.72, max(0.45, 1.0 - off1 / max(1e-5, l1) - 0.06))
    s2 = min(0.35, 0.5 * s3)
    s7 = max(0.38, min(0.55, off2 / max(1e-5, l2) + 0.06))
    s8 = max(0.78, min(0.92, s7 + 0.5 * (1.0 - s7)))
    r2 = (1.0 - s2) * r_up + s2 * r_mid
    r3 = (1.0 - s3) * r_up + s3 * r_mid
    r7 = (1.0 - s7) * r_mid + s7 * r_tip
    r8 = (1.0 - s8) * r_mid + s8 * r_tip

    do_flare = bool(is_foot) and arch != "slime_blob"
    ring_specs = (
        (p_o - t1 * (0.40 * r_up), n1, b1, 0.70 * r_up, 0.70 * r_up, 0.0, False),
        (p_o, n1, b1, r_up, r_up, 0.0, False),
        (p_o + s2 * (p_e - p_o), n1, b1, r2, r2, 0.0, False),
        (p_o + s3 * (p_e - p_o), n1, b1, r3, r3, 0.0, False),
        (p_e - t1 * off1, n1, b1, r_mid * 1.02, r_mid * 1.02, 0.0, False),
        (p_e, n_mid, b_mid, r_mid * 1.02, r_mid * 1.02, 0.0, True),
        (p_e + t2 * off2, n2, b2, r_mid * 1.02, r_mid * 1.02, 0.0, False),
        (p_e + s7 * (p_t - p_e), n2, b2, r7, r7, 0.0, False),
        (p_e + s8 * (p_t - p_e), n2, b2, r8, r8, 0.0, False),
        (p_t, n2, b2, r_tip * (1.12 if do_flare else 1.0), r_tip, 0.28 * r_tip if do_flare else 0.0, False),
        (p_t + t2 * (0.38 * r_tip), n2, b2, 0.70 * r_tip, 0.70 * r_tip, 0.14 * r_tip if do_flare else 0.0, False),
    )

    verts = mesh_obj.data.vertices
    verts[0].co = p_o - t1 * (0.72 * r_up)
    idx = 1
    cos_sin = [(math.cos(2.0 * math.pi * j / segs), math.sin(2.0 * math.pi * j / segs)) for j in range(segs)]
    for ctr, rn, rb, rr_n, rr_b, fx, apply_miter in ring_specs:
        off_x = Vector((fx, 0.0, 0.0)) if fx else Vector((0.0, 0.0, 0.0))
        for ca, sa in cos_sin:
            radial = rn * (ca * rr_n) + rb * (sa * rr_b)
            if apply_miter and bend_ang > 1e-4:
                # Stretch strictly along the bend-plane axis (never inflating depth Y).
                radial = radial + bend_in * (radial.dot(bend_in) * (miter - 1.0))
            verts[idx].co = ctr + off_x + radial
            idx += 1
    verts[idx].co = p_t + t2 * (0.70 * r_tip) + (Vector((0.08 * r_tip, 0.0, 0.0)) if do_flare else Vector((0.0, 0.0, 0.0)))
    mesh_obj.data.update()


def _build_limb_segment_mesh(
    scene: Any,
    name: str,
    length: float,
    r_a: float,
    r_b: float,
    *,
    is_lower: bool = False,
    is_foot: bool = False,
    is_arm_upper: bool = False,
    arch: str = "humanoid",
) -> Any:
    """Build a faceted tapered limb segment along local `+Z` from `z=0` to `z=length`."""
    bm = bmesh.new()
    seg_len = max(1e-4, float(length))
    _bm_add_tapered_frustum(bm, 0.0, seg_len, r0=r_a, r1=r_b, segs=8)
    # Joint sphere caps at both ends so elbows/shoulders/knees have zero gaps
    _bm_add_ellipsoid(bm, (0.0, 0.0, 0.0), (r_a * 1.04, r_a * 1.04, r_a * 1.04), u_segs=8, v_segs=6)
    _bm_add_ellipsoid(bm, (0.0, 0.0, seg_len), (r_b * 1.04, r_b * 1.04, r_b * 1.04), u_segs=8, v_segs=6)

    if arch != "slime_blob":
        if is_arm_upper:
            # Layered shoulder pauldron cap near z=0
            _bm_add_ellipsoid(bm, (0.0, 0.0, 0.14 * seg_len), (r_a * 1.38, r_a * 1.32, r_a * 1.10), u_segs=8, v_segs=6)
        # Raised armor cuff ring near mid-segment for clear visual banding
        r_mid = 0.5 * (r_a + r_b)
        _bm_add_tapered_frustum(
            bm,
            0.38 * seg_len,
            0.58 * seg_len,
            r0=r_mid * 1.18,
            r1=r_mid * 1.14,
            segs=8,
        )
        if is_lower:
            # Gauntlet cuff or greave shin-guard + boot toe block at tip
            _bm_add_tapered_frustum(
                bm,
                0.72 * seg_len,
                0.95 * seg_len,
                r0=r_b * 1.24,
                r1=r_b * 1.18,
                segs=8,
            )
            if is_foot:
                _bm_add_box(bm, (0.45 * r_b, 0.0, seg_len * 0.96), (r_b * 2.1, r_b * 1.6, r_b * 1.1))

    return _create_mesh_object(scene, name, bm, smooth=(arch == "slime_blob"))


def _build_attachment_mesh(scene: Any, att: Dict[str, Any]) -> Any:
    """Build a beveled 3D attachment mesh along local `+X` from `x=0` to `x=length`."""
    bm = bmesh.new()
    shape = str(att["shape"])
    length = max(0.05, float(att["length_px"]) * UNIT)
    width = max(0.04, float(att["width_px"]) * UNIT)
    r_half = 0.5 * width
    thick = max(0.03, 0.35 * width)

    if shape == "blade":
        # Hilt + pommel + crossguard + double-edged beveled diamond blade
        _bm_add_box(bm, (-0.12 * length, 0.0, 0.0), (0.24 * length, thick * 1.1, width * 0.55))
        _bm_add_ellipsoid(bm, (-0.25 * length, 0.0, 0.0), (r_half * 0.75, r_half * 0.75, r_half * 0.75), u_segs=8, v_segs=6)
        # Crossguard along local Z
        _bm_add_box(bm, (0.05 * length, 0.0, 0.0), (max(0.06, 0.10 * length), thick * 1.6, max(width * 1.9, 0.16)))
        # Main blade shaft tapering toward tip + center ridge
        _bm_add_box(bm, (0.44 * length, 0.0, 0.0), (0.72 * length, thick, width * 0.95))
        # Tapered tip pyramid
        _bm_add_box(bm, (0.86 * length, 0.0, 0.0), (0.28 * length, thick * 0.75, width * 0.52))
        _bm_add_box(bm, (0.50 * length, -thick * 0.45, 0.0), (0.68 * length, thick * 0.4, width * 0.38))
    elif shape == "staff":
        # Long hexagonal shaft + glowing/faceted orb finial
        _bm_add_box(bm, (0.38 * length, 0.0, 0.0), (1.25 * length, width * 0.85, width * 0.85))
        _bm_add_ellipsoid(bm, (length, 0.0, 0.0), (r_half * 1.65, r_half * 1.65, r_half * 1.65), u_segs=10, v_segs=7)
        _bm_add_box(bm, (0.84 * length, 0.0, 0.0), (0.14 * length, width * 1.3, width * 1.3))
    elif shape == "shield":
        # Beveled kite shield centered slightly forward of mount
        _bm_add_box(bm, (0.22 * length, -thick * 0.5, 0.0), (length, thick * 1.2, width))
        _bm_add_box(bm, (0.22 * length, -thick * 1.1, 0.0), (0.72 * length, thick * 0.65, 0.72 * width))
        _bm_add_ellipsoid(bm, (0.22 * length, -thick * 1.3, 0.0), (0.22 * length, thick * 0.7, 0.22 * width), u_segs=8, v_segs=6)
    elif shape == "cape":
        # Two-segment draped cloak
        _bm_add_box(bm, (0.28 * length, 0.04, 0.0), (0.58 * length, thick * 0.9, width * 0.88))
        _bm_add_box(bm, (0.74 * length, 0.08, 0.0), (0.54 * length, thick * 0.8, width * 1.05))
    elif shape == "horn":
        # Curved tapered two-segment horn
        _bm_add_box(bm, (0.28 * length, 0.0, 0.0), (0.58 * length, width * 0.85, width * 0.85))
        _bm_add_box(bm, (0.74 * length, 0.0, 0.14 * length), (0.52 * length, width * 0.52, width * 0.52), rot=(0.0, -0.35, 0.0))
    else:  # pauldron
        _bm_add_ellipsoid(bm, (0.15 * length, 0.0, 0.0), (0.52 * length, 0.45 * min(length, width), 0.52 * width), u_segs=8, v_segs=6)
        _bm_add_box(bm, (0.15 * length, -0.15 * width, 0.12 * width), (0.75 * length, 0.35 * width, 0.42 * width))

    return _create_mesh_object(scene, f"att_{att['id']}", bm, smooth=False)


def _matrix_from_segment(p_a: Vector, p_b: Vector, base_length: float) -> Matrix:
    """Build world transform aligning local `+Z` from `0..base_length` onto segment `p_a -> p_b`."""
    diff = p_b - p_a
    seg_len = diff.length
    if seg_len <= 1e-6:
        return Matrix.Translation(p_a)
    q = diff.normalized().to_track_quat("Z", "Y")
    scale_z = seg_len / max(1e-5, base_length)
    return Matrix.Translation(p_a) @ q.to_matrix().to_4x4() @ Matrix.Diagonal((1.0, 1.0, scale_z, 1.0))


def _matrix_from_rig_axes(center_b: Vector, axes_rig: Sequence[Sequence[float]], squash_xyz: Tuple[float, float, float] = (1.0, 1.0, 1.0)) -> Matrix:
    """Convert rig (X right, Y up, Z toward camera) orthonormal basis to Blender (X right, Y back, Z up)."""
    # Rig vector (rx, ry, rz) -> Blender vector (rx, -rz, ry)
    def _r2b(v: Sequence[float]) -> Vector:
        return Vector((float(v[0]), -float(v[2]), float(v[1]))).normalized()

    bx = _r2b(axes_rig[0])
    bz = _r2b(axes_rig[1])  # rig +Y (up) -> Blender local +Z
    by = bz.cross(bx)
    if by.length <= 1e-6:
        by = Vector((0.0, 1.0, 0.0))
    else:
        by.normalize()
    bx = by.cross(bz).normalized()

    rot_m = Matrix((
        (bx.x, by.x, bz.x, 0.0),
        (bx.y, by.y, bz.y, 0.0),
        (bx.z, by.z, bz.z, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    ))
    return Matrix.Translation(center_b) @ rot_m @ Matrix.Diagonal((squash_xyz[0], squash_xyz[1], squash_xyz[2], 1.0))


def _rig_pt_to_blender(pt: Sequence[float], floor_wy: float) -> Vector:
    return Vector((float(pt[0]) * UNIT, -float(pt[2]) * UNIT, (float(pt[1]) - floor_wy) * UNIT))


# ---------------------------------------------------------------------------
# Mode 1: `draft_rig` (Procedural pixelsmith-rig25d/1 Job -> 3-Pass Renders)
# ---------------------------------------------------------------------------


def _run_draft_rig_mode(job: Dict[str, Any]) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    w, h = int(job["canvas_size"][0]), int(job["canvas_size"][1])
    ground_y = int(job["ground_y"])
    floor_wy = float(h - 1) - float(ground_y)
    camera_view = str(job.get("camera_view", "side"))
    arch = str(job["archetype"])
    style_3d = dict(job.get("style_3d") or {})
    joint_shading = str(job.get("joint_shading") or "seamless")
    is_seamless = joint_shading != "articulated"
    surface_detail = bool(style_3d.get("surface_detail", True)) and not bool(style_3d.get("cel_only", False))
    raw_cel_bands = style_3d.get("cel_bands")
    cel_bands: Optional[int] = int(raw_cel_bands) if raw_cel_bands is not None else None
    elev_deg = float(style_3d.get("camera_elevation_deg", 0.0))
    raw_ldir = style_3d.get("light_dir") or [-0.6, 0.7, 0.4]
    # Convert rig light_dir (X right, Y up, Z toward camera) -> Blender (X right, Y back, Z up)
    light_dir_b = (float(raw_ldir[0]), -float(raw_ldir[2]), float(raw_ldir[1]))
    detail_preset = str(job.get("detail_preset", "slime_translucent" if arch == "slime_blob" else "armored"))

    _configure_render(scene, w, h, view_transform="Raw")
    cam_obj = _setup_ortho_camera(scene, w, h, ground_y, camera_view=camera_view, elevation_deg=elev_deg)

    # Calibrate object-space detail scale smoothly so both 64x64 and 128x128 have ~3-6px clusters
    res_scale = max(w, h) / 64.0
    detail_scale = 1.0 if res_scale <= 1.25 else (1.0 / math.sqrt(res_scale) * 1.25)

    part_ramps: Dict[str, List[List[int]]] = job["part_ramps"]
    part_id_legend: Dict[str, List[int]] = job["part_id_legend"]
    frames_data: List[Dict[str, Any]] = job["frames"]
    attachments: List[Dict[str, Any]] = list(job.get("attachments") or [])

    # Build Diffuse, Normal, and Part-ID materials once
    normal_mat = _make_normal_material()
    partid_mats: Dict[str, Any] = {
        pname: _make_partid_material(pname, rgb)
        for pname, rgb in part_id_legend.items()
    }
    diffuse_mats: Dict[str, Any] = {}
    for pname, ramp in part_ramps.items():
        bias = 0.06 if pname == "head" else (-0.05 if pname.endswith("_l") else 0.0)
        diffuse_mats[pname] = _make_diffuse_material(
            pname,
            ramp,
            light_dir_b,
            surface_detail=surface_detail,
            cel_bands=cel_bands,
            detail_scale=detail_scale,
            shade_bias=bias,
            detail_preset=detail_preset,
            joint_shading=joint_shading,
            use_uv_coords=(is_seamless and pname not in ("torso", "head")),
        )

    # Build per-part meshes ONCE in local coordinates from frame 0 reference radii
    f0 = frames_data[0]
    t_rad = f0["torso_radii"]
    h_rad = f0["head_radii"]
    torso_obj = _build_torso_mesh(scene, arch, t_rad[0] * UNIT, t_rad[2] * UNIT, t_rad[1] * UNIT, joint_shading=joint_shading)
    head_obj = _build_head_mesh(scene, arch, h_rad[0] * UNIT, h_rad[2] * UNIT, h_rad[1] * UNIT, joint_shading=joint_shading)

    # List of (obj, part_name, diff_mat)
    mesh_records: List[Tuple[Any, str, Any]] = [
        (torso_obj, "torso", diffuse_mats["torso"]),
        (head_obj, "head", diffuse_mats["head"]),
    ]

    seamless_limb_objs: Dict[str, Any] = {}
    limb_objs: Dict[str, Tuple[Any, float, Any, float]] = {}
    for cname, linfo in f0["limbs"].items():
        if is_seamless:
            # Cardinal-aligned 12-gon puts vertices directly along +-n/+-b for symmetric camera-facing normals.
            limb_obj = _build_continuous_limb_mesh(scene, f"part_{cname}", segs=12)
            seamless_limb_objs[cname] = limb_obj
            mesh_records.append((limb_obj, cname, diffuse_mats[cname]))
        else:
            p_o = _rig_pt_to_blender(linfo["origin"], floor_wy)
            p_e = _rig_pt_to_blender(linfo["elbow"], floor_wy)
            p_t = _rig_pt_to_blender(linfo["target"], floor_wy)
            l1_base = max(0.05, (p_e - p_o).length)
            l2_base = max(0.05, (p_t - p_e).length)
            is_foot = cname.startswith(("foot", "hind", "fore"))
            is_arm = cname.startswith("hand")
            up_obj = _build_limb_segment_mesh(
                scene,
                f"part_{cname}_upper",
                l1_base,
                float(linfo["r_up"]) * UNIT,
                float(linfo["r_mid"]) * UNIT,
                is_lower=False,
                is_foot=False,
                is_arm_upper=is_arm,
                arch=arch,
            )
            lo_obj = _build_limb_segment_mesh(
                scene,
                f"part_{cname}_lower",
                l2_base,
                float(linfo["r_mid"]) * UNIT,
                float(linfo["r_tip"]) * UNIT,
                is_lower=True,
                is_foot=is_foot,
                is_arm_upper=False,
                arch=arch,
            )
            limb_objs[cname] = (up_obj, l1_base, lo_obj, l2_base)
            mesh_records.append((up_obj, cname, diffuse_mats[cname]))
            mesh_records.append((lo_obj, cname, diffuse_mats[cname]))

    att_objs: Dict[str, Any] = {}
    att_obj_mats: Dict[str, Any] = {}
    for att in attachments:
        aid = str(att["id"])
        parent_part = str(att["target_part"])
        att_obj = _build_attachment_mesh(scene, att)
        att_objs[aid] = att_obj
        if att.get("ramp_rgb"):
            att_mat = _make_diffuse_material(
                f"att_{aid}",
                att["ramp_rgb"],
                light_dir_b,
                surface_detail=surface_detail,
                cel_bands=cel_bands,
                detail_scale=detail_scale,
                shade_bias=0.08,
                detail_preset="cloth_draped" if att["shape"] == "cape" else "armored",
                joint_shading=joint_shading,
                use_uv_coords=False,
            )
        elif is_seamless and parent_part in part_ramps and parent_part not in ("torso", "head"):
            # Attachment meshes carry no UV layer, so build an Object-coord variant instead of reusing a limb UV mat.
            if parent_part not in att_obj_mats:
                bias = -0.05 if parent_part.endswith("_l") else 0.0
                att_obj_mats[parent_part] = _make_diffuse_material(
                    f"att_inherit_{parent_part}",
                    part_ramps[parent_part],
                    light_dir_b,
                    surface_detail=surface_detail,
                    cel_bands=cel_bands,
                    detail_scale=detail_scale,
                    shade_bias=bias,
                    detail_preset=detail_preset,
                    joint_shading=joint_shading,
                    use_uv_coords=False,
                )
            att_mat = att_obj_mats[parent_part]
        else:
            att_mat = diffuse_mats.get(parent_part, diffuse_mats["torso"])
        mesh_records.append((att_obj, parent_part, att_mat))

    all_mesh_objs = [rec[0] for rec in mesh_records]
    ground_bottom_ndc = (float(h) - 1.0 - float(ground_y)) / float(h)

    def _apply_frame_pose(k: int, forced_dz: Optional[float] = None) -> Tuple[float, Dict[str, Vector]]:
        fd = frames_data[k]
        # 1. Torso & Head transforms
        t_c = _rig_pt_to_blender(fd["torso_center"], floor_wy)
        h_c = _rig_pt_to_blender(fd["head_center"], floor_wy)
        sx0, sy0, sz0 = f0["torso_radii"]
        sxk, syk, szk = fd["torso_radii"]
        t_sq = (
            float(sxk) / max(1e-5, float(sx0)),
            float(szk) / max(1e-5, float(sz0)),
            float(syk) / max(1e-5, float(sy0)),
        )
        hsx0, hsy0, hsz0 = f0["head_radii"]
        hsxk, hsyk, hszk = fd["head_radii"]
        h_sq = (
            float(hsxk) / max(1e-5, float(hsx0)),
            float(hszk) / max(1e-5, float(hsz0)),
            float(hsyk) / max(1e-5, float(hsy0)),
        )
        torso_obj.matrix_world = _matrix_from_rig_axes(t_c, fd["torso_axes"], t_sq)
        head_obj.matrix_world = _matrix_from_rig_axes(h_c, fd["head_axes"], h_sq)

        anchors_3d: Dict[str, Vector] = {
            "torso_center": t_c.copy(),
            "head": h_c.copy(),
        }

        # 2. Limbs
        if is_seamless:
            for cname, limb_obj in seamless_limb_objs.items():
                linfo = fd["limbs"][cname]
                p_o = _rig_pt_to_blender(linfo["origin"], floor_wy)
                p_e = _rig_pt_to_blender(linfo["elbow"], floor_wy)
                p_t = _rig_pt_to_blender(linfo["target"], floor_wy)
                # Reset matrix_world BEFORE computing/applying floor lift so Passes A/B/C never accumulate dz.
                limb_obj.matrix_world = Matrix.Identity(4)
                _update_continuous_limb_mesh_vertices(
                    limb_obj,
                    p_o,
                    p_e,
                    p_t,
                    float(linfo["r_up"]) * UNIT,
                    float(linfo["r_mid"]) * UNIT,
                    float(linfo["r_tip"]) * UNIT,
                    is_foot=cname.startswith(("foot", "hind", "fore")),
                    arch=arch,
                )
                anchors_3d[cname] = p_t.copy()
        else:
            for cname, (up_obj, l1_base, lo_obj, l2_base) in limb_objs.items():
                linfo = fd["limbs"][cname]
                p_o = _rig_pt_to_blender(linfo["origin"], floor_wy)
                p_e = _rig_pt_to_blender(linfo["elbow"], floor_wy)
                p_t = _rig_pt_to_blender(linfo["target"], floor_wy)
                up_obj.matrix_world = _matrix_from_segment(p_o, p_e, l1_base)
                lo_obj.matrix_world = _matrix_from_segment(p_e, p_t, l2_base)
                anchors_3d[cname] = p_t.copy()

        # Ensure foot_l / foot_r aliases present
        if "foot_l" not in anchors_3d:
            for cand in ("hind_l", "fore_l", "pseudopod_l"):
                if cand in anchors_3d:
                    anchors_3d["foot_l"] = anchors_3d[cand].copy()
                    break
        if "foot_r" not in anchors_3d:
            for cand in ("fore_r", "hind_r", "pseudopod_r"):
                if cand in anchors_3d:
                    anchors_3d["foot_r"] = anchors_3d[cand].copy()
                    break

        # 3. Attachments
        for att_f in fd.get("attachments") or []:
            aid = str(att_f["id"])
            att_obj = att_objs[aid]
            b_pt = _rig_pt_to_blender(att_f["base"], floor_wy)
            t_pt = _rig_pt_to_blender(att_f["tip"], floor_wy)
            diff = t_pt - b_pt
            if diff.length > 1e-6:
                q = diff.normalized().to_track_quat("X", "Y")
                att_obj.matrix_world = Matrix.Translation(b_pt) @ q.to_matrix().to_4x4()
            else:
                att_obj.matrix_world = Matrix.Translation(b_pt)
            for aname, apt in (att_f.get("anchors") or {}).items():
                anchors_3d[str(aname)] = _rig_pt_to_blender(apt, floor_wy)

        # Fallback weapon_tip on humanoid/heavy_boss when no blade/staff attached
        if "weapon_tip" not in anchors_3d and arch in ("humanoid", "heavy_boss"):
            drv = str(job.get("driver_limb", "hand_r"))
            if drv in anchors_3d:
                anchors_3d["weapon_tip"] = anchors_3d[drv].copy()

        bpy.context.view_layer.update()

        # 4. Enforce Z >= 0 (and camera-screen floor bound when elevated) without pushing jumping frames down
        if forced_dz is None:
            min_v, _max_v, min_ndc_y = _compute_world_bounds_and_min_ndc_y(scene, cam_obj, all_mesh_objs)
            dz = 0.0
            if min_v.z < 0.0:
                dz = -min_v.z
            # Guard elevated cameras so lowest projected vertex stays at or above pixel row ground_y
            eff_ndc_needed = ground_bottom_ndc + (0.05 / float(h))
            if min_ndc_y < eff_ndc_needed:
                dz_screen = (eff_ndc_needed - min_ndc_y) * float(h) * UNIT / max(0.25, math.cos(math.radians(elev_deg)))
                if dz_screen > dz:
                    dz = dz_screen
        else:
            dz = forced_dz

        if dz > 1e-7:
            lift = Matrix.Translation(Vector((0.0, 0.0, dz)))
            for obj in all_mesh_objs:
                obj.matrix_world = lift @ obj.matrix_world
            for aname in list(anchors_3d.keys()):
                anchors_3d[aname] = anchors_3d[aname] + Vector((0.0, 0.0, dz))
            bpy.context.view_layer.update()

        return dz, anchors_3d

    render_dir = Path(job["render_dir"])
    for sub in ("diffuse", "normal", "partid"):
        (render_dir / sub).mkdir(parents=True, exist_ok=True)

    n_frames = len(frames_data)
    frame_dz: List[float] = []
    raw_anchors_frames: Dict[str, Any] = {}

    # Pass A: Diffuse (batched across all frames)
    _set_view_transform(scene, "Raw")
    for obj, _pname, dmat in mesh_records:
        _assign_single_material(obj, dmat)
    for k in range(n_frames):
        dz_k, anc3d = _apply_frame_pose(k, forced_dz=None)
        frame_dz.append(dz_k)
        pts_2d: Dict[str, Any] = {}
        for aname, wpt in anc3d.items():
            px, py = _project_world_to_pixel(scene, cam_obj, wpt, w, h)
            pts_2d[aname] = {"x": px, "y": py, "visible": True}
        raw_anchors_frames[f"f{k}"] = {"points": pts_2d}
        scene.render.filepath = str(render_dir / "diffuse" / f"f{k}.png")
        bpy.ops.render.render(write_still=True)

    # Pass B: Normal (`Raw`, exact OpenGL +X/+Y/+Z emission shader)
    _set_view_transform(scene, "Raw")
    for obj in all_mesh_objs:
        _assign_single_material(obj, normal_mat)
    for k in range(n_frames):
        _apply_frame_pose(k, forced_dz=frame_dz[k])
        scene.render.filepath = str(render_dir / "normal" / f"f{k}.png")
        bpy.ops.render.render(write_still=True)

    # Pass C: Part-ID (`Raw`, flat exact RGB emission per semantic part)
    _set_view_transform(scene, "Raw")
    for obj, pname, _dmat in mesh_records:
        _assign_single_material(obj, partid_mats[pname])
    for k in range(n_frames):
        _apply_frame_pose(k, forced_dz=frame_dz[k])
        scene.render.filepath = str(render_dir / "partid" / f"f{k}.png")
        bpy.ops.render.render(write_still=True)

    (render_dir / "raw_anchors.json").write_text(
        json.dumps({"frames": raw_anchors_frames}, indent=2) + "\n",
        encoding="utf-8",
    )
    (render_dir / "render_meta.json").write_text(
        json.dumps(
            {
                "mode": "draft_rig",
                "blender_version": ".".join(str(x) for x in bpy.app.version),
                "engine": str(scene.render.engine),
                "part_id_legend": part_id_legend,
                "action": str(job.get("action", "idle")),
                "joint_shading": joint_shading,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Mode 2: `ingest` (External .blend / .glb / .gltf / .fbx -> 3-Pass Renders)
# ---------------------------------------------------------------------------


def _sanitize_part_name(raw_name: str, used: set) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", raw_name.strip().lower()).strip("_")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"part_{cleaned}" if cleaned else "body"
    if cleaned in _RESERVED_OVERLAY_PARTS:
        cleaned = f"mesh_{cleaned}"
    base = cleaned
    idx = 2
    while cleaned in used or not _PART_IDENT_RE.fullmatch(cleaned):
        cleaned = f"{base}_{idx}"
        idx += 1
    used.add(cleaned)
    return cleaned


def _extract_ingest_anchors(
    scene: Any,
    cam_obj: Any,
    mesh_objs: Sequence[Any],
    armature_objs: Sequence[Any],
    width: int,
    height: int,
) -> Dict[str, Any]:
    """Project armature bones (when available) + mesh bbox extremes into pixel-space anchors."""
    pts: Dict[str, Any] = {}
    bone_rules = (
        ("torso_center", ("hips", "pelvis", "spine", "chest", "torso")),
        ("head", ("head", "neck", "skull")),
        ("foot_l", ("foot.l", "foot_l", "leftfoot", "ankle.l", "l_foot")),
        ("foot_r", ("foot.r", "foot_r", "rightfoot", "ankle.r", "r_foot")),
        ("hand_l", ("hand.l", "hand_l", "lefthand", "wrist.l", "l_hand")),
        ("hand_r", ("hand.r", "hand_r", "righthand", "wrist.r", "r_hand")),
        ("weapon_tip", ("weapon", "sword", "blade", "staff")),
    )
    for arm in armature_objs:
        if arm.pose is None:
            continue
        mw = arm.matrix_world
        for aname, needles in bone_rules:
            if aname in pts:
                continue
            for pb in arm.pose.bones:
                low = pb.name.lower()
                if any(nd in low for nd in needles):
                    pt_w = mw @ (pb.tail if aname == "weapon_tip" else pb.head)
                    px, py = _project_world_to_pixel(scene, cam_obj, pt_w, width, height)
                    pts[aname] = {"x": px, "y": py, "visible": True}
                    break

    min_v, max_v, _ = _compute_world_bounds_and_min_ndc_y(scene, cam_obj, mesh_objs, use_evaluated=True)
    cx = 0.5 * (min_v.x + max_v.x)
    cy = 0.5 * (min_v.y + max_v.y)
    cz = 0.5 * (min_v.z + max_v.z)
    dx = max(1e-4, max_v.x - min_v.x)
    dz = max(1e-4, max_v.z - min_v.z)

    fallback_world = {
        "torso_center": Vector((cx, cy, cz)),
        "head": Vector((cx, cy, min_v.z + 0.82 * dz)),
        "foot_l": Vector((min_v.x + 0.30 * dx, cy, min_v.z)),
        "foot_r": Vector((min_v.x + 0.70 * dx, cy, min_v.z)),
        "weapon_tip": Vector((max_v.x, cy, min_v.z + 0.55 * dz)),
    }
    for aname, wpt in fallback_world.items():
        if aname not in pts:
            px, py = _project_world_to_pixel(scene, cam_obj, wpt, width, height)
            pts[aname] = {"x": px, "y": py, "visible": True}
    return pts


def _apply_ingest_seamless_smoothing(mesh_objs: Sequence[Any], angle_deg: float = 55.0) -> None:
    """Clear custom normals, safely weld split vertices, and smooth edges below `angle_deg`.

    Deduplicates shared `Mesh` datablocks by `id(obj.data)` and skips `remove_doubles` when
    `me.shape_keys is not None` so morph targets are preserved intact.
    """
    angle_rad = math.radians(angle_deg)
    seen_mesh_ids = set()
    for obj in mesh_objs:
        if obj.type != "MESH" or obj.data is None:
            continue
        me = obj.data
        mid = id(me)
        if mid in seen_mesh_ids:
            continue
        seen_mesh_ids.add(mid)

        if "custom_normal" in me.attributes:
            me.attributes.remove(me.attributes["custom_normal"])

        bm = bmesh.new()
        try:
            bm.from_mesh(me)
            if me.shape_keys is None:
                bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
            for f in bm.faces:
                f.smooth = True
            for e in bm.edges:
                if len(e.link_faces) == 2:
                    e.smooth = e.calc_face_angle(0.0) < angle_rad
                else:
                    e.smooth = False
            bm.to_mesh(me)
        finally:
            bm.free()
        me.update()


def _run_ingest_mode(job: Dict[str, Any]) -> None:
    model_path = str(job["model_path"])
    ext = Path(model_path).suffix.lower()
    if ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=model_path, load_ui=False, use_scripts=False)
    elif ext in (".glb", ".gltf"):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=model_path)
    elif ext == ".fbx":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=model_path)
    else:
        raise RuntimeError(f"Unsupported 3D asset extension: {ext!r}")

    scene = bpy.context.scene
    w, h = int(job["canvas_size"][0]), int(job["canvas_size"][1])
    ground_y = int(job["ground_y"])
    n_frames = max(1, int(job["frames"]))
    camera_view = str(job.get("camera_view", "side"))
    joint_shading = str(job.get("joint_shading") or "seamless")
    requested_action = job.get("action")
    palette_rgb = job.get("palette_rgb") or [[40, 44, 60], [90, 130, 120], [160, 200, 150], [240, 240, 230]]

    mesh_objs = [
        obj for obj in scene.objects
        if obj.type == "MESH" and obj.data is not None and len(obj.data.polygons) > 0 and not obj.hide_render
    ]
    if not mesh_objs:
        raise RuntimeError(f"No renderable mesh objects found in {model_path!r}")

    armature_objs = [obj for obj in scene.objects if obj.type == "ARMATURE"]

    # Action selection & frame sampling range
    chosen_action = None
    if requested_action:
        if requested_action in bpy.data.actions:
            chosen_action = bpy.data.actions[requested_action]
            targets = armature_objs or mesh_objs
            if targets:
                tgt = targets[0]
                if tgt.animation_data is None:
                    tgt.animation_data_create()
                tgt.animation_data.action = chosen_action
                if hasattr(tgt.animation_data, "action_slot") and getattr(chosen_action, "slots", None):
                    try:
                        tgt.animation_data.action_slot = chosen_action.slots[0]
                    except Exception:
                        pass
    else:
        for obj in (*armature_objs, *mesh_objs):
            if obj.animation_data is not None and obj.animation_data.action is not None:
                chosen_action = obj.animation_data.action
                break
        if chosen_action is None and len(bpy.data.actions) > 0:
            chosen_action = bpy.data.actions[0]

    if chosen_action is not None and chosen_action.frame_range[1] > chosen_action.frame_range[0]:
        f_start = float(chosen_action.frame_range[0])
        f_end = float(chosen_action.frame_range[1])
    else:
        f_start = float(scene.frame_start)
        f_end = float(scene.frame_end)
        if f_end <= f_start:
            f_end = f_start + float(max(1, n_frames - 1))

    if n_frames == 1:
        sample_frames = [f_start]
    else:
        sample_frames = [
            f_start + (f_end - f_start) * (float(i) / float(n_frames - 1))
            for i in range(n_frames)
        ]

    # Wrap all top-level imported objects under a normalization root empty
    root_empty = bpy.data.objects.new(name="__pixelsmith_ingest_root__", object_data=None)
    scene.collection.objects.link(root_empty)
    top_roots = []
    seen_ids = set()
    for obj in (*armature_objs, *mesh_objs):
        cur = obj
        while cur.parent is not None:
            cur = cur.parent
        if id(cur) not in seen_ids and cur is not root_empty:
            seen_ids.add(id(cur))
            top_roots.append(cur)
    for r_obj in top_roots:
        mw = r_obj.matrix_world.copy()
        r_obj.parent = root_empty
        r_obj.matrix_world = mw

    # Evaluate frame 0 world bounds to normalize uniform scale and plant lowest vertex at Z = 0
    f0_int = int(math.floor(sample_frames[0]))
    scene.frame_set(f0_int, subframe=sample_frames[0] - f0_int)
    bpy.context.view_layer.update()
    min_v0, max_v0, _ = _compute_world_bounds_and_min_ndc_y(scene, None, mesh_objs, use_evaluated=True)
    dx0 = max(1e-5, max_v0.x - min_v0.x)
    dy0 = max(1e-5, max_v0.y - min_v0.y)
    dz0 = max(1e-5, max_v0.z - min_v0.z)

    avail_h_bu = max(8.0, float(ground_y + 1) * 0.80) * UNIT
    avail_w_bu = max(8.0, float(w) * 0.72) * UNIT
    norm_scale = min(avail_h_bu / dz0, avail_w_bu / max(dx0, dy0))

    cx0 = 0.5 * (min_v0.x + max_v0.x)
    cy0 = 0.5 * (min_v0.y + max_v0.y)
    root_empty.scale = (norm_scale, norm_scale, norm_scale)
    root_empty.location = Vector((-cx0 * norm_scale, -cy0 * norm_scale, -min_v0.z * norm_scale))
    bpy.context.view_layer.update()
    base_root_loc = root_empty.location.copy()

    # Configure render & orthographic camera grounded on ground_y
    _configure_render(scene, w, h, view_transform="Standard")
    cam_obj = _setup_ortho_camera(scene, w, h, ground_y, camera_view=camera_view, elevation_deg=0.0)

    # Ensure lighting & fallback lit material for untextured imported meshes
    has_lights = any(obj.type == "LIGHT" for obj in scene.objects)
    if not has_lights:
        sun_d = bpy.data.lights.new(name="__pixelsmith_sun__", type="SUN")
        sun_d.energy = 3.2
        sun_obj = bpy.data.objects.new(name="__pixelsmith_sun__", object_data=sun_d)
        scene.collection.objects.link(sun_obj)
        sun_obj.rotation_euler = (math.radians(45.0), math.radians(-20.0), math.radians(-35.0))

        fill_d = bpy.data.lights.new(name="__pixelsmith_fill__", type="SUN")
        fill_d.energy = 1.2
        fill_obj = bpy.data.objects.new(name="__pixelsmith_fill__", object_data=fill_d)
        scene.collection.objects.link(fill_obj)
        fill_obj.rotation_euler = (math.radians(60.0), math.radians(25.0), math.radians(140.0))

    if joint_shading == "seamless":
        _apply_ingest_seamless_smoothing(mesh_objs, 55.0)

    # Build a crisp fallback diffuse material sorted monotonically dark -> light by perceptual luminance
    fallback_ramp = _build_luminance_ramp(palette_rgb, stops=4)
    fallback_diff_mat = _make_diffuse_material(
        "ingest_fallback",
        fallback_ramp,
        (-0.58, -0.42, 0.70),
        surface_detail=True,
        cel_bands=4,
        detail_scale=1.0,
        joint_shading=joint_shading,
    )
    all_missing_mat = True
    for obj in mesh_objs:
        slot_mats = [slot.material for slot in obj.material_slots]
        if not slot_mats or all(m is None for m in slot_mats):
            _assign_single_material(obj, fallback_diff_mat)
        else:
            all_missing_mat = False

    # Build Part-ID legend: single `"body"` if 1 mesh or >8 meshes, else per-mesh semantic names
    part_id_legend: Dict[str, List[int]] = {}
    obj_part_name: Dict[int, str] = {}
    if len(mesh_objs) == 1 or len(mesh_objs) > 8:
        part_id_legend["body"] = list(_DISTINCT_PARTID_RGBS[0])
        for obj in mesh_objs:
            obj_part_name[id(obj)] = "body"
    else:
        used_names: set = set()
        for idx_m, obj in enumerate(mesh_objs):
            pname = _sanitize_part_name(obj.name, used_names)
            part_id_legend[pname] = list(_DISTINCT_PARTID_RGBS[idx_m % len(_DISTINCT_PARTID_RGBS)])
            obj_part_name[id(obj)] = pname

    normal_mat = _make_normal_material()
    partid_mats = {
        pname: _make_partid_material(pname, rgb)
        for pname, rgb in part_id_legend.items()
    }

    render_dir = Path(job["render_dir"])
    for sub in ("diffuse", "normal", "partid"):
        (render_dir / sub).mkdir(parents=True, exist_ok=True)

    ground_bottom_ndc = (float(h) - 1.0 - float(ground_y)) / float(h)
    frame_dz: List[float] = []
    raw_anchors_frames: Dict[str, Any] = {}

    def _set_sample_frame(k: int, forced_dz: Optional[float] = None) -> float:
        f_val = sample_frames[k]
        f_int = int(math.floor(f_val))
        scene.frame_set(f_int, subframe=f_val - f_int)
        root_empty.location = base_root_loc.copy()
        bpy.context.view_layer.update()

        if forced_dz is None:
            min_v, _max_v, min_ndc_y = _compute_world_bounds_and_min_ndc_y(
                scene, cam_obj, mesh_objs, use_evaluated=True
            )
            dz = 0.0
            if min_v.z < 0.0:
                dz = -min_v.z
            eff_ndc_needed = ground_bottom_ndc + (0.05 / float(h))
            if min_ndc_y < eff_ndc_needed:
                dz_scr = (eff_ndc_needed - min_ndc_y) * float(h) * UNIT
                if dz_scr > dz:
                    dz = dz_scr
        else:
            dz = forced_dz

        if dz > 1e-7:
            root_empty.location = base_root_loc + Vector((0.0, 0.0, dz))
            bpy.context.view_layer.update()
        return dz

    # Pass A: Diffuse
    _set_view_transform(scene, "Raw" if all_missing_mat else "Standard")
    for k in range(n_frames):
        dz_k = _set_sample_frame(k, forced_dz=None)
        frame_dz.append(dz_k)
        pts_2d = _extract_ingest_anchors(scene, cam_obj, mesh_objs, armature_objs, w, h)
        raw_anchors_frames[f"f{k}"] = {"points": pts_2d}
        scene.render.filepath = str(render_dir / "diffuse" / f"f{k}.png")
        bpy.ops.render.render(write_still=True)

    # Pass B: Normal (`Raw`)
    _set_view_transform(scene, "Raw")
    for obj in mesh_objs:
        _assign_single_material(obj, normal_mat)
    for k in range(n_frames):
        _set_sample_frame(k, forced_dz=frame_dz[k])
        scene.render.filepath = str(render_dir / "normal" / f"f{k}.png")
        bpy.ops.render.render(write_still=True)

    # Pass C: Part-ID (`Raw`)
    _set_view_transform(scene, "Raw")
    for obj in mesh_objs:
        _assign_single_material(obj, partid_mats[obj_part_name[id(obj)]])
    for k in range(n_frames):
        _set_sample_frame(k, forced_dz=frame_dz[k])
        scene.render.filepath = str(render_dir / "partid" / f"f{k}.png")
        bpy.ops.render.render(write_still=True)

    resolved_action_name = (
        str(requested_action)
        if requested_action
        else (str(chosen_action.name) if chosen_action is not None else "idle")
    )
    (render_dir / "raw_anchors.json").write_text(
        json.dumps({"frames": raw_anchors_frames}, indent=2) + "\n",
        encoding="utf-8",
    )
    (render_dir / "render_meta.json").write_text(
        json.dumps(
            {
                "mode": "ingest",
                "blender_version": ".".join(str(x) for x in bpy.app.version),
                "engine": str(scene.render.engine),
                "part_id_legend": part_id_legend,
                "action": resolved_action_name,
                "joint_shading": joint_shading,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> int:
    argv = sys.argv
    if "--" in argv:
        user_argv = argv[argv.index("--") + 1 :]
    else:
        user_argv = argv[1:]
    parser = argparse.ArgumentParser(description="Pixelsmith headless Blender 3-pass renderer")
    parser.add_argument("--job", required=True, help="path to JSON render job specification")
    args = parser.parse_args(user_argv)

    job_path = Path(args.job)
    job = json.loads(job_path.read_text(encoding="utf-8"))
    mode = str(job.get("mode", "")).strip()
    if mode == "draft_rig":
        _run_draft_rig_mode(job)
    elif mode == "ingest":
        _run_ingest_mode(job)
    else:
        raise RuntimeError(f"Unknown render_pixel_rig mode: {mode!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

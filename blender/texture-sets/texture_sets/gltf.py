"""Texture-free GLBs. Only edit gathered data and publish validated files."""
from copy import deepcopy
from pathlib import Path
import tempfile

import bpy
import numpy as np


UV_PRECISION = (
    ('SLOT', "Per color code", "Keep each color code's saved Bake0 precision"),
    ('U16', "16-bit", "Store normalized Bake0 UVs. All coordinates must be in 0–1"),
    ('F32', "32-bit", "Keep floating-point Bake0 coordinates, including tiling"),
)


def use_u16(mat, precision):
    return mat.ts_u16 if precision == 'SLOT' else precision == 'U16'


def draw(context, layout):
    if getattr(getattr(context.space_data, "active_operator", None), 'export_format', None) == 'GLB':
        box = layout.box()
        box.label(text="JOYCO • Texture-free GLB", icon='LOCKED')
        box.label(text="Unlit color codes")
        box.prop(context.window_manager, "ts_uv_precision", text="Bake0")


def register_ui(enable):
    try:
        import io_scene_gltf2
    except ImportError:
        return
    draws = getattr(io_scene_gltf2, "exporter_extension_layout_draw", None)
    if draws is not None:
        if enable:
            draws["JOYCO"] = draw
        else:
            draws.pop("JOYCO", None)


def normalize_uv(uv):
    if uv.normalized:
        return
    data = np.frombuffer(uv.buffer_view.data, dtype='<f4')
    if not np.all((data >= 0) & (data <= 1)):
        raise ValueError("Normalized UVs must be inside the unit square")
    uv.buffer_view.data = np.rint(data * 65535).astype('<u2').tobytes()
    uv.normalized = True
    uv.component_type = 5123


def unlit_material(mat):
    """Build the same named, unlit placeholder for native and bundle exports."""
    from io_scene_gltf2.io.com.gltf2_io import Material
    from io_scene_gltf2.io.com.gltf2_io_extensions import Extension

    material = Material.from_dict({
        "name": mat.name.removeprefix("TS."),
        "pbrMetallicRoughness": {"baseColorFactor": list(mat.diffuse_color)},
    })
    material.extensions = {"KHR_materials_unlit": Extension("KHR_materials_unlit", {}, required=False)}
    return material


class glTF2ExportUserExtension:
    is_critical = True

    def __init__(self):
        self.enabled = False
        self.materials = {}
        self.owner = None
        self.stage = None

    def pre_export_hook(self, settings):
        if settings["gltf_format"] != "GLB":
            return
        from . import manifest, targets
        self.enabled = True
        self.precision = bpy.context.window_manager.ts_uv_precision
        self.managed = any(targets.has_set(o) for o in bpy.context.scene.objects)
        self.destination = Path(bpy.path.abspath(settings["gltf_filepath"]))
        if self.destination.suffix.lower() != ".glb" or self.destination.is_symlink():
            raise ValueError("Choose a regular .glb file")
        # Never let an incomplete export, or another extension adding images, replace a good GLB.
        self.stage = tempfile.TemporaryDirectory(dir=self.destination.parent)
        self.output = Path(self.stage.name) / self.destination.name
        settings["gltf_filepath"] = str(self.output)
        settings["gltf_filedirectory"] = self.stage.name + "/"
        self.digest = None
        if self.managed:
            if not bpy.data.is_saved or (not bpy.app.background and bpy.data.is_dirty):
                raise ValueError("Save the blend before exporting a JOYCO GLB with source metadata")
            self.digest = manifest.blend_hash(Path(bpy.data.filepath))
            settings["gltf_texcoords"] = True
        modes = bpy.ops.export_scene.gltf.get_rna_type().properties["export_materials"].enum_items
        settings["gltf_materials"] = "VIEWPORT" if "VIEWPORT" in modes else "EXPORT"
        settings["gltf_image_format"] = "NONE"
        settings["gltf_unused_textures"] = False
        settings["gltf_unused_images"] = False

    def gather_asset_hook(self, asset, settings):
        if self.enabled and self.digest:
            from . import manifest
            asset.extras = {**(asset.extras or {}), "joyco": manifest.stamp(self.digest)}

    def gather_node_mesh_hook(self, hook, obj, settings):
        # Preview can put the same texture material on several distinct color codes.
        self.owner = obj

    def gather_mesh_hook(self, mesh, data, obj, groups, modifiers, materials, settings):
        if not self.enabled or not self.managed:
            return
        from . import manifest, targets
        if not isinstance(data, bpy.types.Mesh):
            raise ValueError(f"{mesh.name}: use a mesh with Bake0")
        if "Bake0" not in data.uv_layers:
            raise ValueError(f"{data.name}: missing Bake0")
        # Blender emits triangle primitives in ascending used slot order in viewport mode.
        indices = iter(targets.used_slots(data))
        preview = self.owner and self.owner.get("ts_preview")
        originals = self.owner.data.materials if preview else materials
        for prim in mesh.primitives:
            if prim.mode not in (4, None):
                raise ValueError(f"{data.name}: JOYCO requires triangle primitives with Bake0")
            i = next(indices, None)
            if i is None or i >= len(originals) or not originals[i] or not prim.material:
                raise ValueError(f"{data.name}: assign a color code to every face")
            source = originals[i].original
            target = source.ts_set
            if not target:
                raise ValueError(f"{data.name}: assign a color code to {source.name}")
            manifest.slot_name(target.name)
            if i >= len(materials) or not materials[i] or prim.material.name != materials[i].name:
                raise ValueError(f"{data.name}: unexpected material order in glTF export")
            if any(targets.uv_name(n) == 'Bake1' and not n.ts_exclude_map
                   for n in targets.nodes(target)) and 'Bake1' not in data.uv_layers:
                raise ValueError(f"{data.name}: missing Bake1")
            if target not in self.materials:
                self.materials[target] = unlit_material(target)
            prim.material = self.materials[target]
            attrs = prim.attributes = prim.attributes.copy()
            coords = {key: attrs.pop(key) for key in list(attrs) if key.startswith("TEXCOORD_")}
            for index, layer in enumerate(manifest.UVS):
                key = f"TEXCOORD_{data.uv_layers.find(layer)}"
                if key in coords:
                    attrs[f"TEXCOORD_{index}"] = coords[key]
            if "TEXCOORD_0" not in attrs:
                raise ValueError(f"{data.name}: export Bake0 UVs")
            if use_u16(target, self.precision):
                attrs["TEXCOORD_0"] = deepcopy(attrs["TEXCOORD_0"])
                normalize_uv(attrs["TEXCOORD_0"])

    def post_export_hook(self, settings):
        if not self.enabled:
            return
        from . import manifest
        try:
            doc = manifest.read_glb(self.output, require_mesh=self.managed)
            if self.managed:
                if doc["asset"].get("extras", {}).get("joyco") != manifest.stamp(self.digest):
                    raise ValueError("Missing JOYCO source metadata")
                slots = manifest.glb_slots(doc)
                if slots.keys() != {m.name for m in self.materials.values()}:
                    raise ValueError("Unexpected GLB material slots")
            self.output.replace(self.destination)
        finally:
            settings["gltf_filepath"] = str(self.destination)
            settings["gltf_filedirectory"] = str(self.destination.parent) + "/"
            self.stage.cleanup()

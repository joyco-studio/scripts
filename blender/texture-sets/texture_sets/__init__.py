"""Texture Sets for Blender and Python agents.

Read agent_guide() for the installed workflow. Inspect list(bindings()) for included slots, source and set materials, images
and UV layers. Use Blender directly or temporarily bind a shared image with

    with texture_sets.prepare(image, destination=working_image) as target:
        bpy.ops.object.bake(type='NORMAL', uv_layer=target.uv_layer)

Run synchronously. See help(prepare) for selection and contribution options.
Sidebar presets are optional. Only the caller decides when to pack or save.
"""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from zipfile import ZipFile

import bpy
from . import bake, bundle, custom, manifest
from .targets import bindings, prepare
from bpy.props import BoolProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ExportHelper


def agent_guide():
    """Return the bundled guide for agents working in Blender Python or MCP."""
    return Path(__file__).with_name("AGENT_GUIDE.md").read_text(encoding="utf-8")


def run_copy(source, script, output, *args):
    # Keep // paths relative to the original directory.
    with tempfile.NamedTemporaryFile(dir=source.parent, suffix=".blend", delete=False) as tmp:
        copy = Path(tmp.name)
    try:
        shutil.copyfile(source, copy)
        result = subprocess.run([
            bpy.app.binary_path, "--background", "--factory-startup", "--disable-autoexec",
            str(copy), "--python-exit-code", "1", "--python", str(Path(__file__).with_name(script)),
            "--", bpy.context.scene.name, str(output), *args,
        ], capture_output=True, text=True, errors="replace")
        if result.returncode:
            print(result.stdout, result.stderr)
            raise ValueError(next((line for line in reversed(result.stderr.splitlines())
                                   if "Error:" in line and not line.startswith("Error: script failed")), "Blender worker failed. See console"))
    finally:
        copy.unlink(missing_ok=True)


def export_copy(source, target):
    if target.suffix.lower() != ".glb" or target.is_symlink():
        raise ValueError("Choose a regular .glb output file")
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        output = Path(folder) / "scene.glb"
        run_copy(source, "worker.py", output)
        manifest.read_glb(output)
        output.replace(target)


class TS_OT_export(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.texture_sets"
    bl_label = "Texture Sets (.glb)"
    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb", options={'HIDDEN'})

    def execute(self, context):
        if not bpy.data.is_saved or (not bpy.app.background and bpy.data.is_dirty):
            self.report({'ERROR'}, "Save your artist file before exporting")
            return {'CANCELLED'}
        try:
            export_copy(Path(bpy.data.filepath), Path(bpy.path.abspath(self.filepath)))
        except (OSError, ValueError, struct.error) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def export_bundle(source, target):
    if target.suffix.lower() != ".zip" or target.is_symlink():
        raise ValueError("Choose a regular .zip output file")
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        root = Path(folder) / "bundle"
        root.mkdir()
        glb = root / (source.stem + ".glb")
        run_copy(source, "worker.py", glb, source.name)
        output = Path(folder) / "bundle.zip"
        with ZipFile(output, 'w') as archive:
            for path in sorted(root.rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(root).as_posix())
        output.replace(target)


class TS_OT_bundle(bpy.types.Operator, ExportHelper):
    bl_idname = "texture_sets.bundle"
    bl_label = "Export GLB + Maps + Manifest (.zip)"
    filename_ext = ".zip"
    filter_glob: StringProperty(default="*.zip", options={'HIDDEN'})

    def execute(self, context):
        if not bpy.data.is_saved or (not bpy.app.background and bpy.data.is_dirty):
            self.report({'ERROR'}, "Save your artist file before exporting")
            return {'CANCELLED'}
        try:
            export_bundle(Path(bpy.data.filepath), Path(bpy.path.abspath(self.filepath)))
        except (OSError, ValueError, struct.error, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class TS_OT_maps(bpy.types.Operator, ExportHelper):
    bl_idname = "texture_sets.maps"
    bl_label = "Export Packed Maps (.zip)"
    filename_ext = ".zip"
    filter_glob: StringProperty(default="*.zip", options={'HIDDEN'})

    def execute(self, context):
        target = Path(bpy.path.abspath(self.filepath))
        if target.suffix.lower() != ".zip" or target.is_symlink():
            self.report({'ERROR'}, "Choose a .zip file")
            return {'CANCELLED'}
        images = {}
        for obj in context.scene.objects:
            if not obj.ts_include or obj.type != 'MESH':
                continue
            for source in obj.data.materials:
                mat = source and source.ts_set
                if not mat or not mat.node_tree:
                    continue
                for node in mat.node_tree.nodes:
                    if node.type != 'TEX_IMAGE' or not node.image:
                        continue
                    image = node.image
                    name = bpy.path.basename(image.filepath)
                    if not name or not image.packed_file or image.is_dirty:
                        self.report({'ERROR'}, f"Save and pack {image.name} first")
                        return {'CANCELLED'}
                    if images.setdefault(name, image) != image:
                        self.report({'ERROR'}, f"Two different images use {name}")
                        return {'CANCELLED'}
        if not images:
            self.report({'ERROR'}, "No packed maps on included baked materials")
            return {'CANCELLED'}
        try:
            with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                output = Path(folder) / "maps.zip"
                with ZipFile(output, 'w') as archive:
                    for name, image in sorted(images.items()):
                        archive.writestr(name, image.packed_file.data)
                output.replace(target)
        except OSError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def restore_preview(obj):
    if obj.get("ts_preview") and obj.is_editable:
        for slot in obj.material_slots:
            slot.link = 'DATA'
        del obj["ts_preview"]


class TS_OT_preview(bpy.types.Operator):
    bl_idname = "texture_sets.preview"
    bl_label = "Toggle Baked Preview"
    bl_options = {'UNDO'}

    def execute(self, context):
        objects = [o for o in context.scene.objects if (o.ts_include or o.get("ts_preview")) and o.type == 'MESH']
        restore = any(o.get("ts_preview") for o in objects)
        if not restore and any(slot.link == 'OBJECT' for o in objects for slot in o.material_slots):
            self.report({'ERROR'}, "Preview requires data-linked materials")
            return {'CANCELLED'}
        for obj in objects:
            if restore:
                restore_preview(obj)
            else:
                for slot in obj.material_slots:
                    target = slot.material and slot.material.ts_set
                    if target:
                        slot.link = 'OBJECT'
                        slot.material = target
                        obj["ts_preview"] = True
        return {'FINISHED'}


class TS_PT_sets(bpy.types.Panel):
    bl_label = "Texture Sets"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Texture Sets"

    def draw(self, context):
        layout = self.layout
        obj = context.object
        if obj:
            layout.prop(obj, "ts_include")
            layout.prop(obj, "ts_contribute")
            if obj.type == 'MESH' and obj.material_slots:
                layout.template_list("MATERIAL_UL_matslots", "", obj, "material_slots", obj, "active_material_index", rows=3)
                mat = obj.data.materials[obj.active_material_index]
                if mat:
                    layout.label(text=mat.name)
                    layout.template_ID(mat, "ts_set")
                    if mat.ts_set:
                        layout.prop(mat.ts_set, "diffuse_color", text="GLB color")
                        bake.draw(layout, mat.ts_set)
                        bundle.draw(layout, mat.ts_set)
                        uv = layout.column(align=True)
                        uv.prop(mat.ts_set, "ts_u16")
                        hint = uv.column(align=True)
                        hint.scale_y = 0.75
                        hint.active = False
                        hint.label(text="Halves Bake0 UV storage.")
                        hint.label(text="Export fails outside 0–1." if mat.ts_set.ts_u16
                                   else "Use only for UVs within 0–1.")
                layout.label(text="Export UVs: Bake0, Bake1 (optional)")
        layout.operator("texture_sets.bake", text="Run All Bake Presets").all_sets = True
        layout.operator("texture_sets.preview")
        layout.operator("export_scene.texture_sets")
        layout.operator("texture_sets.maps")
        layout.operator("texture_sets.bundle")


def menu(self, context):
    self.layout.operator("export_scene.texture_sets")
    self.layout.operator("texture_sets.bundle")


classes = (custom.TS_OT_open_script, bake.TS_OT_bake, TS_OT_export, TS_OT_bundle, TS_OT_maps, TS_OT_preview, TS_PT_sets)


def register():
    bake.properties()
    bundle.properties()
    bpy.types.Material.ts_u16 = BoolProperty(
        name="Export 16-bit Bake0 UVs",
        description=(
            "Store Bake0 UVs in the GLB as normalized 16-bit integers instead of 32-bit floats. "
            "This halves the space used by Bake0 coordinates. "
            "Leave off for tiling outside 0–1 or when you need full precision. "
            "Blender UVs and texture images stay unchanged"
        ),
    )
    bpy.types.Material.ts_set = PointerProperty(type=bpy.types.Material, name="Baked material")
    bpy.types.Object.ts_include = BoolProperty(name="Include in GLB")
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_export.append(menu)


def unregister():
    for obj in bpy.data.objects:
        restore_preview(obj)
    bpy.types.TOPBAR_MT_file_export.remove(menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.ShaderNodeTexImage.ts_map_role
    del bpy.types.ShaderNodeTexImage.ts_set_name
    del bpy.types.Object.ts_contribute
    del bpy.types.Image.ts_bake_script
    del bpy.types.Image.ts_pass
    del bpy.types.Image.ts_exclude
    del bpy.types.Object.ts_include
    del bpy.types.Material.ts_set
    del bpy.types.Material.ts_u16

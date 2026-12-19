"""JOYCO Color Codes & Texture Sets for Blender and Python agents.

GLB slots identify runtime materials. Texture sets contain external maps. Read agent_guide(). Inspect list(bindings()) for mapped meshes’ slots, source and set materials, images
and UV layers. Use Blender directly or temporarily bind a shared image with

    with texture_sets.prepare(image, destination=working_image) as target:
        bpy.ops.object.bake(type='NORMAL', uv_layer=target.uv_layer)

Run synchronously. See help(prepare) for selection and contribution options.
Sidebar presets are optional. Only the caller decides when to pack or save.
"""
from pathlib import Path
import json
import shutil
import struct
import subprocess
import tempfile
from zipfile import ZipFile

import bpy
from . import bake, bundle, custom, gltf, manage, manifest, targets, ui
from .gltf import glTF2ExportUserExtension
from .targets import bindings, has_set, prepare
from .manage import (add_map, add_receivers, assign, assign_slot, create_set, create_slot,
                     describe, describe_slot, list_sets, list_slots, remove_receivers,
                     rename_set, rename_slot, unassign, unassigned, validate)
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


def export_bundle(source, target, precision="SLOT"):
    if target.suffix.lower() != ".zip" or target.is_symlink():
        raise ValueError("Choose a regular .zip output file")
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        root = Path(folder) / "bundle"
        root.mkdir()
        glb = root / (source.stem + ".glb")
        run_copy(source, "worker.py", glb, source.name, precision)
        output = Path(folder) / "bundle.zip"
        with ZipFile(output, 'w') as archive:
            for path in sorted(root.rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(root).as_posix())
        output.replace(target)


class TS_OT_bundle(bpy.types.Operator, ExportHelper):
    bl_idname = "texture_sets.bundle"
    bl_label = "Export GLB + Maps + Manifest (.zip)"
    precision: bpy.props.EnumProperty(name="Bake0 precision", items=gltf.UV_PRECISION)
    filename_ext = ".zip"
    filter_glob: StringProperty(default="*.zip", options={'HIDDEN'})

    def execute(self, context):
        if not bpy.data.is_saved or (not bpy.app.background and bpy.data.is_dirty):
            self.report({'ERROR'}, "Save your artist file before exporting")
            return {'CANCELLED'}
        try:
            export_bundle(Path(bpy.data.filepath), Path(bpy.path.abspath(self.filepath)), self.precision)
        except (OSError, ValueError, struct.error, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class TS_OT_maps(bpy.types.Operator, ExportHelper):
    bl_idname = "texture_sets.maps"
    bl_label = "Export Maps + Manifest (.zip)"
    filename_ext = ".zip"
    filter_glob: StringProperty(default="*.zip", options={'HIDDEN'})

    def execute(self, context):
        target = Path(bpy.path.abspath(self.filepath))
        if target.suffix.lower() != ".zip" or target.is_symlink():
            self.report({'ERROR'}, "Choose a .zip file")
            return {'CANCELLED'}
        try:
            data, images = bundle.packed_maps(context.scene)
            with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                output = Path(folder) / "maps.zip"
                with ZipFile(output, 'w') as archive:
                    archive.writestr("manifest.json", json.dumps(
                        data, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
                    for name, image in sorted(images.items()):
                        archive.writestr(name, image.packed_file.data)
                output.replace(target)
        except (OSError, ValueError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def preview_active(scene):
    return any(obj.get("ts_preview") for obj in scene.objects)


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
        objects = [o for o in context.scene.objects if has_set(o) or o.get("ts_preview")]
        restore = preview_active(context.scene)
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
                        slot.material = targets.preview_material(target)
                        obj["ts_preview"] = True
        return {'FINISHED'}


class TS_PT_sets(bpy.types.Panel):
    bl_label = "Color Codes & Texture Sets"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "JOYCO"

    def draw(self, context):
        layout = self.layout
        ui.follow_selection(context)
        if ui.browser(context) is None:
            return  # The deferred sync creates the window state and redraws.
        active = preview_active(context.scene)
        ui.draw_slots(layout, context, active)
        ui.draw_sets(layout, context, active)
        layout.operator("texture_sets.preview", depress=active,
                        text="Disable Baked Preview" if active else "Enable Baked Preview")
        layout.operator("texture_sets.bake", text="Run All Bake Presets").all_sets = True
        layout.operator("texture_sets.maps")


def menu(self, context):
    self.layout.operator("texture_sets.bundle")


classes = (ui.TS_OT_help, ui.TS_OT_inspect, custom.TS_OT_open_script, bake.TS_OT_bake,
           ui.TS_UL_slots, ui.TS_UL_sets,
           ui.TS_OT_open_image, ui.TS_OT_new_set, ui.TS_OT_new_slot, ui.TS_OT_rename,
           ui.TS_OT_add_map, ui.TS_OT_assign_slot, ui.TS_OT_receiver, ui.TS_OT_select_slot,
           TS_OT_bundle, TS_OT_maps, TS_OT_preview, TS_PT_sets)


def register():
    targets.register_links()
    bake.properties()
    bundle.properties()
    bundle.migrate_maps(None)
    bpy.app.handlers.load_post.append(bundle.migrate_maps)
    bpy.types.Material.ts_u16 = BoolProperty(
        name="Export 16-bit Bake0 UVs",
        description=(
            "Store Bake0 UVs in the GLB as normalized 16-bit integers instead of 32-bit floats. "
            "This halves the space used by Bake0 coordinates. "
            "Leave off for tiling outside 0–1 or when you need full precision. "
            "Blender UVs and texture images stay unchanged"
        ),
    )
    bpy.types.Material.ts_set = PointerProperty(type=bpy.types.Material, name="Color code", poll=ui.is_slot)
    bpy.utils.register_class(ui.TS_PG_browser)
    bpy.types.WindowManager.ts_browsers = bpy.props.CollectionProperty(
        type=ui.TS_PG_browser, options={'SKIP_SAVE'})
    manage.migrate_legacy(None)
    bpy.app.handlers.load_post.append(manage.migrate_legacy)
    bpy.app.handlers.load_post.append(ui.reset_selection)
    bpy.types.WindowManager.ts_uv_precision = bpy.props.EnumProperty(
        name="Bake0 precision", items=gltf.UV_PRECISION, options={'SKIP_SAVE'})
    gltf.register_ui(True)
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_export.append(menu)


def unregister():
    bpy.app.handlers.load_post.remove(ui.reset_selection)
    ui.reset_selection(None)
    if bpy.app.timers.is_registered(ui._refresh_previews):
        bpy.app.timers.unregister(ui._refresh_previews)
    gltf.register_ui(False)
    del bpy.types.WindowManager.ts_uv_precision
    bpy.app.handlers.load_post.remove(manage.migrate_legacy)
    del bpy.types.WindowManager.ts_browsers
    bpy.utils.unregister_class(ui.TS_PG_browser)
    for obj in bpy.data.objects:
        restore_preview(obj)
    bpy.types.TOPBAR_MT_file_export.remove(menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    bpy.app.handlers.load_post.remove(bundle.migrate_maps)
    del bpy.types.ShaderNodeTexImage.ts_exclude_map
    del bpy.types.ShaderNodeTexImage.ts_map_name
    del bpy.types.ShaderNodeTexImage.ts_set_name
    del bpy.types.Image.ts_bake_script
    del bpy.types.Image.ts_pass
    del bpy.types.Image.ts_exclude
    del bpy.types.Material.ts_set
    del bpy.types.Material.ts_u16
    targets.unregister_links()

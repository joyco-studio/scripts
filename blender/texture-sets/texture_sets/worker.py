"""Only run in the disposable background process."""
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import manifest
from gltf import normalize_uv
from targets import has_set, register_links


def prepare(mesh):
    if not mesh.materials:
        raise ValueError(f"{mesh.name}: assign a color code")
    faces = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("material_index", faces)
    targets = []
    slots = np.zeros(len(mesh.materials), dtype=np.int32)
    for index in np.unique(faces):
        source = mesh.materials[int(index)]
        target = source and source.ts_set
        if not source:
            raise ValueError(f"{mesh.name}: empty material slot")
        if not target:
            raise ValueError(f"{mesh.name}: assign a color code to {source.name}")
        manifest.slot_name(target.name)
        if target not in targets:
            targets.append(target)
        slots[index] = targets.index(target)
    mesh.materials.clear()
    for target in targets:
        mesh.materials.append(target)
    mesh.polygons.foreach_set("material_index", slots[faces])
    if "Bake0" not in mesh.uv_layers:
        raise ValueError(f"{mesh.name}: missing Bake0")
    for layer in list(mesh.uv_layers)[::-1]:
        if layer.name not in ("Bake0", "Bake1"):
            mesh.uv_layers.remove(layer)
    if mesh.uv_layers:
        if mesh.uv_layers[0].name != "Bake0":
            raise ValueError(f"{mesh.name}: put Bake0 before Bake1")
        mesh.uv_layers.active_index = 0
        mesh.uv_layers[0].active_render = True


class glTF2ExportUserExtension:
    """Keep small UV islands intact through downstream Draco compression."""

    def gather_asset_hook(self, asset, *args):
        asset.extras = {**(asset.extras or {}), "joyco": manifest.stamp(digest)}

    def gather_mesh_hook(self, mesh, *args):
        for primitive in mesh.primitives:
            if not primitive.material or primitive.material.name not in precise:
                continue
            uv = primitive.attributes['TEXCOORD_0']
            normalize_uv(uv)


precise = set()


def main(scene_name, output, bundle_source=""):
    global digest
    register_links()
    digest = manifest.blend_hash(bpy.data.filepath)
    if bundle_source:
        import bundle
        bundle.properties()
        bundle.migrate_maps(None)
    bpy.types.Material.ts_u16 = bpy.props.BoolProperty()
    bpy.types.Material.ts_set = bpy.props.PointerProperty(type=bpy.types.Material)
    scene = bpy.data.scenes[scene_name]
    bpy.context.window.scene = scene
    objects = [obj for obj in scene.objects if has_set(obj)]
    if not objects:
        raise ValueError("Assign a color code to at least one mesh")
    selected = set(objects)
    for obj in objects:
        selected.update(mod.object for mod in obj.modifiers if mod.type == 'ARMATURE' and mod.object)
    for obj in tuple(selected):
        parent = obj.parent
        while parent:
            if parent.type in {'ARMATURE', 'EMPTY'}:
                selected.add(parent)
            parent = parent.parent
    for obj in scene.objects:
        if obj in selected:
            if obj.name not in bpy.context.view_layer.objects:
                raise ValueError(f"{obj.name}: excluded from view layer")
            obj.hide_select = obj.hide_viewport = False
            obj.hide_set(False)
            if obj.type == 'MESH':
                if obj.get("ts_preview"):
                    for slot in obj.material_slots:
                        slot.link = 'DATA'
                if any(slot.link == 'OBJECT' for slot in obj.material_slots):
                    raise ValueError(f"{obj.name}: use data-linked materials")
        if obj.name in bpy.context.view_layer.objects:
            obj.select_set(obj in selected)
        if obj in selected and not obj.select_get():
            raise ValueError(f"{obj.name}: enable collection selection")
    # Evaluate all modifiers against the original slot indices and UV layers.
    # Like the glTF exporter, leave armatures for skinning.
    evaluated = {}
    for obj in objects:
        if not any(mod.type != 'ARMATURE' for mod in obj.modifiers):
            continue
        armatures = [(mod, mod.show_viewport) for mod in obj.modifiers if mod.type == 'ARMATURE']
        for mod, _ in armatures:
            mod.show_viewport = False
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated[obj] = bpy.data.meshes.new_from_object(
            obj.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph)
        for mod, visible in armatures:
            mod.show_viewport = visible
    for obj, mesh in evaluated.items():
        for mod in list(obj.modifiers):
            if mod.type != 'ARMATURE':
                obj.modifiers.remove(mod)
        obj.data = mesh
    meshes = {obj.data for obj in objects}
    for mesh in meshes:
        prepare(mesh)
    targets = {mat for mesh in meshes for mat in mesh.materials if mat}
    names = {mat.name.removeprefix("TS.") for mat in targets}
    if "" in names or len(names) != len(targets):
        raise ValueError("Choose unique, non-empty exported material names")
    if bundle_source:
        sets = bundle.export_maps(targets, Path(output).parent)
        metrics = bundle.measure(objects, scene)
    for mat in targets:
        # Build a flat PBR material independently of the artist's preview graph.
        if mat.node_tree is None:
            mat.use_nodes = True
        tree = mat.node_tree
        tree.nodes.clear()
        shader = tree.nodes.new("ShaderNodeBsdfPrincipled")
        shader.inputs["Base Color"].default_value = mat.diffuse_color
        shader.inputs["Roughness"].default_value = mat.roughness
        shader.inputs["Metallic"].default_value = mat.metallic
        tree.links.new(shader.outputs[0], tree.nodes.new("ShaderNodeOutputMaterial").inputs[0])
        name = mat.name.removeprefix("TS.")
        mat.rename(name, mode='ALWAYS')
        if mat.ts_u16:
            precise.add(name)
    bpy.context.preferences.addons.new().module = __name__
    bpy.ops.export_scene.gltf(
        filepath=output, export_format='GLB', use_selection=True,
        export_apply=True, export_attributes=True, export_cameras=True,
        export_image_format='NONE', export_bake_animation=True, export_morph=False,
        export_vertex_color='ACTIVE',
    )
    # Blender can swallow hook exceptions. Check every emitted primitive.
    doc = manifest.read_glb(Path(output))
    if doc['asset'].get('extras', {}).get('joyco') != manifest.stamp(digest):
        raise ValueError("Failed to stamp GLB source hash")
    if precise:
        for mesh in doc["meshes"]:
            for primitive in mesh["primitives"]:
                if "material" not in primitive:
                    continue
                name = doc["materials"][primitive["material"]]["name"]
                if name in precise:
                    uv = doc["accessors"][primitive["attributes"]["TEXCOORD_0"]]
                    if uv["componentType"] != 5123 or not uv.get("normalized"):
                        raise ValueError(f"Could not normalize Bake0 for {name}")
    if bundle_source:
        bundle.write(output, bundle_source, digest, sets, metrics, doc)


if __name__ == "__main__":
    main(*sys.argv[sys.argv.index("--") + 1:])

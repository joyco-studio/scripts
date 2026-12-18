"""Only run in the disposable background process."""
import sys

import bpy
import numpy as np


def prepare(mesh):
    if not mesh.materials:
        return
    targets = []
    slots = []
    for source in mesh.materials:
        target = source and source.ts_set
        if source and not target:
            raise ValueError(f"{mesh.name}: assign a baked material to {source.name}")
        if target not in targets:
            targets.append(target)
        slots.append(targets.index(target))
    faces = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("material_index", faces)
    mesh.materials.clear()
    for target in targets:
        mesh.materials.append(target)
    mesh.polygons.foreach_set("material_index", np.array(slots, dtype=np.int32)[faces])
    if mesh.uv_layers and "Bake0" not in mesh.uv_layers:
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
    pending = set()

    def gather_mesh_hook(self, mesh, *args):
        for primitive in mesh.primitives:
            if not primitive.material or primitive.material.name not in precise:
                continue
            uv = primitive.attributes['TEXCOORD_0']
            if not uv.normalized:
                data = np.frombuffer(uv.buffer_view.data, dtype='<f4')
                if not np.all((data >= 0) & (data <= 1)):
                    raise ValueError("Normalized UVs must be inside the unit square")
                uv.buffer_view.data = np.rint(data * 65535).astype('<u2').tobytes()
                uv.normalized = True
                uv.component_type = 5123
            self.pending.discard(primitive.material.name)


precise = set()


def main(scene_name, output):
    bpy.types.Material.ts_u16 = bpy.props.BoolProperty()
    bpy.types.Material.ts_set = bpy.props.PointerProperty(type=bpy.types.Material)
    bpy.types.Object.ts_include = bpy.props.BoolProperty()
    scene = bpy.data.scenes[scene_name]
    bpy.context.window.scene = scene
    meshes = set()
    for obj in scene.objects:
        if obj.ts_include:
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
                meshes.add(obj.data)
        if obj.name in bpy.context.view_layer.objects:
            obj.select_set(obj.ts_include)
        if obj.ts_include and not obj.select_get():
            raise ValueError(f"{obj.name}: enable collection selection")
    for mesh in meshes:
        prepare(mesh)
    targets = {mat for mesh in meshes for mat in mesh.materials if mat}
    names = {mat.name.removeprefix("TS.") for mat in targets}
    if "" in names or len(names) != len(targets):
        raise ValueError("Choose unique, non-empty exported material names")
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
    if precise:
        glTF2ExportUserExtension.pending.update(precise)
        bpy.context.preferences.addons.new().module = __name__
    bpy.ops.export_scene.gltf(
        filepath=output, export_format='GLB', use_selection=True,
        export_apply=True, export_attributes=True, export_cameras=True,
        export_image_format='NONE', export_bake_animation=True, export_morph=False,
        export_vertex_color='ACTIVE',
    )
    if glTF2ExportUserExtension.pending:
        raise ValueError(f"Could not normalize Bake0 for {glTF2ExportUserExtension.pending}")


if __name__ == "__main__":
    main(*sys.argv[sys.argv.index("--") + 1:])

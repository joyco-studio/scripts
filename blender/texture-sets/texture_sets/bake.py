"""A bake recipe lives on the atlas image. Only the worker edits source shaders."""
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, PointerProperty, StringProperty


def properties():
    bpy.types.Object.ts_contribute = BoolProperty(
        name="Contribute to bakes", default=True,
        description="Disable for movable props that receive lighting but must leave no shadow behind",
    )
    bpy.types.Image.ts_exclude = PointerProperty(
        type=bpy.types.Collection, name="Exclude contributors",
        description="Exclude this collection and its children from this map's lighting",
    )
    bpy.types.Image.ts_pass = EnumProperty(name="Bake method", items=[
        ('KEEP', "Keep existing", "Leave this image untouched"),
        ('BASE_COLOR', "Base color", "Principled base color including metals, without lighting"),
        ('COLOR', "Diffuse color", "Diffuse albedo without lighting"),
        ('LIGHT', "Diffuse light", "Direct and indirect diffuse lighting without albedo"),
        ('COMBINED', "Combined", "Use the scene's combined bake settings"),
        ('NORMAL', "Normal", "Tangent-space normals"),
        ('ROUGHNESS', "Roughness", "Surface roughness"),
        ('EMIT', "Emission", "Shader emission"),
        ('AO', "Ambient occlusion", "Ambient occlusion"),
        ('TRANSFER_COLOR', "Transfer base color", "Resize baked image tiles using the source and destination UVs"),
        ('TRANSFER_NORMAL', "Transfer normals", "Resize baked normals and normalize each vector"),
        ('TRANSFER_MR', "Transfer roughness + metal", "Pack white, roughness and metallic into RGB"),
        ('ATLAS', "Atlas recipe", "Transfer regions or reproject saved lighting"),
    ])


def nodes(material):
    if material.node_tree:
        for node in material.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image:
                yield node


def draw(layout, material):
    header, body = layout.panel("texture_sets.bake", default_closed=True)
    header.label(text="Bake maps")
    if body:
        images = dict.fromkeys(node.image for node in nodes(material))
        if not images:
            body.label(text="Add an Image Texture to the set")
            return
        for image in images:
            body.label(text=image.name, icon='IMAGE_DATA')
            row = body.row(align=True)
            row.prop(image, "ts_pass", text="")
            if image.ts_pass != 'KEEP':
                row.operator("texture_sets.bake", text="Bake").image_name = image.name
                if image.ts_pass == 'ATLAS':
                    source = image.get('ts_atlas', {}).get('source')
                    body.label(text=f"Source: {source.name}" if source else "Missing atlas source")
                elif not image.ts_pass.startswith('TRANSFER_'):
                    body.prop(image, "ts_exclude", text="Exclude")
        if any(i.ts_pass != 'KEEP' for i in images):
            body.operator("texture_sets.bake", text="Bake Set").material_name = material.name


def used_slots(mesh):
    indices = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("material_index", indices)
    return [int(i) for i in np.unique(indices) if i < len(mesh.materials)]


def plan(scene, image):
    # Only the disposable worker may change viewport settings. Match the
    # render stack before discovering which faces will receive this pass.
    for obj in scene.objects:
        if obj.type == 'MESH' and obj.ts_include:
            for mod in obj.modifiers:
                if mod.show_viewport != mod.show_render:
                    mod.show_viewport = mod.show_render
                if mod.show_render and mod.type in {'SUBSURF', 'MULTIRES'}:
                    mod.levels = mod.render_levels
    depsgraph = bpy.context.evaluated_depsgraph_get()
    slots = {}
    sets = set()
    for obj in scene.objects:
        if obj.type != 'MESH' or not obj.ts_include:
            continue
        # Modifiers can add faces. Read the original data slots so preview
        # overrides never replace the source shaders used for baking.
        mesh = obj.evaluated_get(depsgraph).data
        slots[obj] = [i for i in used_slots(mesh) if i < len(obj.data.materials)]
        for i in slots[obj]:
            mat = obj.data.materials[i]
            if mat and mat.ts_set:
                sets.add(mat.ts_set)
    links = [(mat, node) for mat in sets for node in nodes(mat) if node.image == image]
    if not links or image.ts_pass == 'KEEP':
        raise ValueError("Choose a bake pass on an included texture set")
    layers = set()
    for mat, node in links:
        vector = node.inputs["Vector"]
        source = vector.links[0].from_node if vector.is_linked else None
        if not source or source.type != 'UVMAP' or source.uv_map not in {'Bake0', 'Bake1'}:
            raise ValueError(f"{mat.name}: connect Bake0 or Bake1 directly to {node.name}")
        layers.add(source.uv_map)
    if len(layers) != 1:
        raise ValueError("All materials sharing this atlas must use the same bake UV")
    uv = layers.pop()
    targets = {mat for mat, _ in links}
    receivers = {}
    for obj, indices in slots.items():
        materials = (obj.data.materials[i] for i in indices)
        if not any(mat and mat.ts_set in targets for mat in materials):
            continue
        if uv not in obj.data.uv_layers:
            raise ValueError(f"{obj.name}: missing {uv}")
        receivers[obj] = indices
    return links, receivers, uv


def materials(scene):
    return {mat.ts_set for obj in scene.objects if obj.type == 'MESH' and obj.ts_include
            for mat in obj.data.materials if mat and mat.ts_set}


def bake_maps(images):
    """Stage all maps before changing any links. Each pass starts with the saved scene."""
    from . import run_copy

    if not bpy.data.is_saved or (not bpy.app.background and bpy.data.is_dirty):
        raise ValueError("Save the recipe and scene before baking")
    images = list(dict.fromkeys(images))
    if not images:
        raise ValueError("Select at least one Cycles pass")
    # Keep every reference to a shared atlas together. Only the worker
    # determines which objects actually contribute faces to it.
    sets = materials(bpy.context.scene)
    jobs = {}
    for image in images:
        if image.is_dirty or image.source not in {'FILE', 'GENERATED'} or not all(image.size):
            raise ValueError(f"{image.name}: use a saved or packed, single-image target")
        links = [(mat, node) for mat in sets for node in nodes(mat) if node.image == image]
        if not links or image.ts_pass == 'KEEP':
            raise ValueError("Choose a bake pass on an included texture set")
        if any(not mat.is_editable for mat, _ in links):
            raise ValueError("Make the baked materials local before baking")
        ext = '.exr' if image.is_float or image.ts_pass in {'LIGHT', 'COMBINED'} else '.png'
        name = Path(bpy.path.basename(image.filepath) or image.name).with_suffix(ext).name
        if name in jobs:
            raise ValueError(f"Duplicate bake output {name}")
        jobs[name] = (image, links)

    staged = {}
    try:
        with tempfile.TemporaryDirectory() as folder:
            for name, (image, links) in jobs.items():
                output = Path(folder) / ("atlas" + Path(name).suffix)
                run_copy(Path(bpy.data.filepath), "bake.py", output, image.name, bpy.context.view_layer.name)
                result = bpy.data.images.load(str(output), check_existing=False)
                staged[image] = result
                result.colorspace_settings.name = color_space(image)
                result.alpha_mode = image.alpha_mode
                if tuple(result.size) != tuple(image.size):
                    raise ValueError("Unexpected bake dimensions")
                result.pack()
                if not result.packed_file:
                    raise ValueError("Could not pack the bake")
                result.filepath_raw = "//TextureSets/" + name
                result.name = name
                if 'ts_atlas' in image:
                    result['ts_atlas'] = image['ts_atlas'].to_dict()
                result.ts_pass = image.ts_pass
                result.ts_exclude = image.ts_exclude
        for image, links in jobs.values():
            for _, node in links:
                node.image = staged[image]
    except Exception:
        for image, links in jobs.values():
            for _, node in links:
                if node.image != image:
                    node.image = image
        for result in staged.values():
            bpy.data.images.remove(result)
        raise
    return list(staged.values())


def color_space(image):
    if image.ts_pass in {'LIGHT', 'NORMAL', 'ROUGHNESS', 'AO', 'TRANSFER_NORMAL', 'TRANSFER_MR'}:
        return 'Non-Color'
    if image.ts_pass == 'COMBINED':
        return 'Linear Rec.709'
    return image.colorspace_settings.name


class TS_OT_bake(bpy.types.Operator):
    bl_idname = "texture_sets.bake"
    bl_label = "Bake Texture Set Map"
    bl_options = {'UNDO'}
    all_sets: BoolProperty(default=False, options={'SKIP_SAVE'})
    image_name: StringProperty(options={'SKIP_SAVE'})
    material_name: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        try:
            if self.all_sets or self.material_name:
                sets = materials(context.scene) if self.all_sets else [bpy.data.materials[self.material_name]]
                results = bake_maps(n.image for mat in sets for n in nodes(mat) if n.image.ts_pass != 'KEEP')
            else:
                results = bake_maps([bpy.data.images[self.image_name]])
        except (OSError, KeyError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Packed {len(results)} map(s). Preview before saving")
        return {'FINISHED'}


def base_color(tree, name):
    output = tree.get_output_node('CYCLES')
    links = output.inputs['Surface'].links if output else ()
    if not links or links[0].from_node.type != 'BSDF_PRINCIPLED':
        raise ValueError(f"{name}: Base color requires a Principled BSDF connected to Surface")
    color = links[0].from_node.inputs['Base Color']
    emit = tree.nodes.new("ShaderNodeEmission")
    if color.is_linked:
        tree.links.new(color.links[0].from_socket, emit.inputs['Color'])
    else:
        emit.inputs['Color'].default_value = color.default_value
    tree.links.new(emit.outputs[0], output.inputs['Surface'])


def worker(scene_name, output, image_name, layer_name):
    properties()
    bpy.types.Material.ts_set = PointerProperty(type=bpy.types.Material)
    bpy.types.Object.ts_include = BoolProperty()
    scene = bpy.data.scenes[scene_name]
    bpy.context.window.scene = scene
    layer = scene.view_layers[layer_name]
    bpy.context.window.view_layer = layer
    scene.render.engine = 'CYCLES'
    image = bpy.data.images[image_name]
    links, receivers, uv = plan(scene, image)
    targets = {mat for mat, _ in links}
    if image.ts_pass == 'ATLAS' or image.ts_pass.startswith('TRANSFER_'):
        # Blender runs this file directly in a disposable process.
        sys.path.insert(0, str(Path(__file__).parent))
        if image.ts_pass == 'ATLAS':
            from atlas import build
            return build(image, receivers, targets, uv, output)
        from transfer import transfer
        return transfer(image, receivers, targets, uv, scene.render.bake.margin, output)
    excluded = set(image.ts_exclude.all_objects) if image.ts_exclude else set()
    for obj in scene.objects:
        if obj.get("ts_preview"):
            for slot in obj.material_slots:
                slot.link = 'DATA'
        if not obj.ts_contribute or obj in excluded:
            if obj not in receivers:
                obj.hide_render = True
            else:
                for ray in ('shadow', 'diffuse', 'glossy', 'transmission', 'volume_scatter'):
                    setattr(obj, 'visible_' + ray, False)
    for obj in layer.objects:
        obj.select_set(False)
    atlas = bpy.data.images.new("Bake result", *image.size, float_buffer=output.endswith('.exr'))
    atlas.colorspace_settings.name = color_space(image)
    scratch = bpy.data.images.new("Other slots", 8, 8)
    prepared = set()
    for obj, indices in receivers.items():
        if obj.name not in layer.objects or obj.hide_render:
            raise ValueError(f"{obj.name}: enable receiver in this render layer")
        obj.hide_set(False)
        obj.select_set(True)
        if not obj.select_get():
            raise ValueError(f"{obj.name}: enable selection")
        for index in indices:
            slot = obj.material_slots[index]
            mat = slot.material
            if not mat or slot.link != 'DATA' or not mat.node_tree:
                raise ValueError(f"{obj.name}: use data-linked shader materials")
            if mat in prepared:
                continue
            prepared.add(mat)
            tree = mat.node_tree
            if image.ts_pass == 'BASE_COLOR' and mat.ts_set in targets:
                base_color(tree, mat.name)
            node = tree.nodes.new("ShaderNodeTexImage")
            node.image = atlas if mat.ts_set in targets else scratch
            tree.nodes.active = node
    layer.objects.active = next(iter(receivers))
    kind = 'EMIT' if image.ts_pass == 'BASE_COLOR' else image.ts_pass
    options = {}
    if image.ts_pass in {'COLOR', 'LIGHT'}:
        options['pass_filter'] = {'COLOR'} if image.ts_pass == 'COLOR' else {'DIRECT', 'INDIRECT'}
    status = bpy.ops.object.bake(
        type='DIFFUSE' if options else kind, **options, uv_layer=uv,
        target='IMAGE_TEXTURES', use_clear=True, use_selected_to_active=False,
        normal_space='TANGENT', margin=scene.render.bake.margin, margin_type=scene.render.bake.margin_type,
    )
    if status != {'FINISHED'} or not atlas.is_dirty:
        raise ValueError("Cycles did not write the atlas")
    atlas.file_format = 'OPEN_EXR' if output.endswith('.exr') else 'PNG'
    atlas.filepath_raw = output
    atlas.save()


if __name__ == "__main__" and bpy.app.background:
    worker(*sys.argv[sys.argv.index("--") + 1:])

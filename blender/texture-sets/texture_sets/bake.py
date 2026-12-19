"""Optional bake presets and their isolated background worker."""
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path
import sys
import tempfile

import bpy
from bpy.props import BoolProperty, EnumProperty, PointerProperty, StringProperty

if __package__:
    from . import custom
    from .targets import bind, direct_nodes, graph_owners, has_set, nodes, plan
else:
    # Blender executes the background worker as a standalone script.
    sys.path.insert(0, str(Path(__file__).parent))
    import custom
    from targets import bind, direct_nodes, graph_owners, has_set, nodes, plan, register_links


def properties():
    bpy.types.Image.ts_exclude = PointerProperty(
        type=bpy.types.Collection, name="Exclude contributors",
        description="Exclude this collection and its children from this map's lighting",
    )
    bpy.types.Image.ts_bake_script = PointerProperty(
        type=bpy.types.Text, name="Bake Script",
        description="Internal Blender Text defining bake(context). Only run reviewed, trusted code",
    )
    bpy.types.Image.ts_pass = EnumProperty(name="Optional preset", items=[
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
        ('CUSTOM', "Custom script", "Generate pixels with an internal Blender Text"),
    ])


def draw(layout, material):
    header, body = layout.panel("texture_sets.bake", default_closed=True)
    header.label(text="Bake presets")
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
                label = "Run Script" if image.ts_pass == 'CUSTOM' else "Bake"
                row.operator("texture_sets.bake", text=label).image_name = image.name
                if image.ts_pass == 'CUSTOM':
                    script = body.row(align=True)
                    script.prop(image, "ts_bake_script", text="")
                    if image.ts_bake_script:
                        script.operator("texture_sets.open_script", text="Open Script").image_name = image.name
                if image.ts_pass == 'ATLAS':
                    source = image.get('ts_atlas', {}).get('source')
                    body.label(text=f"Source: {source.name}" if source else "Missing atlas source")
            if image.ts_pass != 'ATLAS' and not image.ts_pass.startswith('TRANSFER_'):
                body.prop(image, "ts_exclude", text="Exclude")
        if any(i.ts_pass != 'KEEP' for i in images):
            body.operator("texture_sets.bake", text="Bake Set").material_name = material.name


def materials(scene):
    return {mat.ts_set for obj in scene.objects if has_set(obj)
            for mat in obj.data.materials if mat and mat.ts_set}


def recipe_inputs(image, jobs):
    recipe = image.get('ts_atlas', {})
    return {key: recipe[key] for key in ('source', 'color', 'background')
            if recipe.get(key) in jobs}


def bake_maps(images, *, allow_scripts=False):
    """Stage all maps from one snapshot of the open scene before changing any links."""
    from . import run_copy

    images = list(dict.fromkeys(images))
    if not images:
        raise ValueError("No active bake presets. Choose a pass or Custom script under Bake presets")
    # Keep every reference to a shared atlas together. Only the worker
    # determines which objects actually contribute faces to it.
    graphs = {owner for slot in materials(bpy.context.scene) for owner in graph_owners(slot)}
    jobs = {}
    filenames = set()
    approvals = {}
    for image in images:
        if image.ts_pass == 'CUSTOM':
            if not allow_scripts:
                raise ValueError("Review the embedded Python scripts and explicitly allow execution")
            approvals[image] = custom.script_digest(image)
        if image.is_dirty or image.source not in {'FILE', 'GENERATED'} or not all(image.size):
            raise ValueError(f"{image.name}: use a saved or packed, single-image target")
        links = [(mat, node) for mat in graphs for node in direct_nodes(mat) if node.image == image]
        if not links or image.ts_pass == 'KEEP':
            raise ValueError("Choose a preset on an assigned texture set")
        for owner, node in links:
            if not owner.is_editable or not node.id_data.is_editable:
                raise ValueError(f"Make {owner.name} local before baking {image.name}")
        ext = '.exr' if image.is_float or image.ts_pass in {'LIGHT', 'COMBINED'} else '.png'
        name = Path(bpy.path.basename(image.filepath) or image.name).with_suffix(ext).name
        if name in filenames:
            raise ValueError(f"Duplicate bake output {name}")
        filenames.add(name)
        jobs[image] = (name, links)

    inputs = {image: recipe_inputs(image, jobs) if image.ts_pass == 'ATLAS' else {}
              for image in jobs}
    try:
        order = list(TopologicalSorter({img: deps.values() for img, deps in inputs.items()}).static_order())
    except CycleError as exc:
        raise ValueError("Circular atlas recipe inputs") from exc

    staged = {}
    outputs = {}
    changed = []
    try:
        with tempfile.TemporaryDirectory() as folder:
            # Capture the exact Text blocks and settings the artist just reviewed.
            # Saving a copy preserves the open file, even for a new or edited scene.
            snapshot = Path(folder) / "recipe.blend"
            saved = bpy.ops.wm.save_as_mainfile(
                filepath=str(snapshot), copy=True, relative_remap=True, check_existing=False)
            if saved != {'FINISHED'}:
                raise ValueError("Could not create the temporary bake snapshot")
            for index, image in enumerate(order):
                name, _ = jobs[image]
                output = Path(folder) / (str(index) + Path(name).suffix)
                paths = {key: outputs[src] for key, src in inputs[image].items()}
                run_copy(snapshot, "bake.py", output, image.name,
                         bpy.context.view_layer.name, json.dumps(paths), approvals.get(image, ""))
                outputs[image] = str(output)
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
                # Preserve script inputs and atlas recipes across replacement.
                for key, value in image.items():
                    result[key] = value
                result.ts_bake_script = image.ts_bake_script
                result.ts_pass = image.ts_pass
                result.ts_exclude = image.ts_exclude
        # Refresh references even for recipes outside this batch. Keep the
        # original images intact in case they are still used elsewhere.
        owners = {staged.get(node.image, node.image) for mat in graphs for node in direct_nodes(mat)}
        for owner in owners:
            if not owner.is_editable or 'ts_atlas' not in owner:
                continue
            recipe = owner['ts_atlas']
            for key, old in recipe_inputs(owner, jobs).items():
                recipe[key] = staged[old]
                changed.append((recipe, key, old))
        for image, (_, links) in jobs.items():
            for _, node in links:
                node.image = staged[image]
    except Exception:
        for recipe, key, old in changed:
            recipe[key] = old
        for image, (_, links) in jobs.items():
            for _, node in links:
                if node.image != image:
                    node.image = image
        for result in staged.values():
            bpy.data.images.remove(result)
        raise
    return [staged[image] for image in images]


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

    allow_scripts: BoolProperty(name="I trust these scripts", options={'SKIP_SAVE'})

    def images(self, context):
        if self.all_sets or self.material_name:
            sets = materials(context.scene) if self.all_sets else [bpy.data.materials[self.material_name]]
            return list(dict.fromkeys(n.image for mat in sets for n in nodes(mat) if n.image.ts_pass != 'KEEP'))
        return [bpy.data.images[self.image_name]]

    def invoke(self, context, event):
        self.allow_scripts = False
        try:
            self.scripts = custom.scripts_for(self.images(context))
        except (KeyError, ValueError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        if self.scripts:
            return context.window_manager.invoke_props_dialog(
                self, width=460, title="Run embedded Python?", confirm_text="Run Bake", cancel_default=True)
        return self.execute(context)

    def draw(self, context):
        self.layout.label(text="Scripts can access files and run commands on this computer.", icon='ERROR')
        for name in self.scripts:
            image = bpy.data.images.get(name)
            if image and image.ts_bake_script:
                self.layout.label(text=f"{image.ts_bake_script.name}  →  {name}")
        self.layout.prop(self, "allow_scripts")

    def execute(self, context):
        allow = self.allow_scripts
        self.allow_scripts = False
        try:
            images = self.images(context)
            if hasattr(self, 'scripts') and self.scripts != custom.scripts_for(images):
                raise ValueError("Bake scripts changed. Review them again")
            results = bake_maps(images, allow_scripts=allow)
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


def worker(scene_name, output, image_name, layer_name, inputs, approved_digest):
    properties()
    register_links()
    bpy.types.Material.ts_set = PointerProperty(type=bpy.types.Material)
    scene = bpy.data.scenes[scene_name]
    bpy.context.window.scene = scene
    layer = scene.view_layers[layer_name]
    bpy.context.window.view_layer = layer
    image = bpy.data.images[image_name]
    if approved_digest and image.ts_pass != 'CUSTOM':
        raise ValueError("Bake method changed. Review the scene again")
    if image.ts_pass != 'CUSTOM':
        scene.render.engine = 'CYCLES'
    target = plan(scene, image)
    if image.ts_pass == 'ATLAS' or image.ts_pass.startswith('TRANSFER_'):
        if image.ts_pass == 'ATLAS':
            from atlas import build
            for key, path in json.loads(inputs).items():
                image['ts_atlas'][key] = bpy.data.images.load(path, check_existing=False)
            return build(image, target.receivers, target.materials, target.uv_layer, output)
        from transfer import transfer
        return transfer(image, target.receivers, target.materials, target.uv_layer, scene.render.bake.margin, output)
    atlas = bpy.data.images.new("Bake result", *image.size, alpha=image.ts_pass == 'CUSTOM',
                                float_buffer=output.endswith('.exr'))
    atlas.colorspace_settings.name = color_space(image)
    if image.ts_pass == 'CUSTOM':
        atlas.alpha_mode = image.alpha_mode
        custom.run(target, atlas, approved_digest)
    else:
        if image.ts_pass == 'BASE_COLOR':
            for mat in scene_materials(target.receivers):
                if mat.ts_set in target.materials and mat.node_tree:
                    base_color(mat.node_tree, mat.name)
        with bind(target, atlas):
            bake_preset(scene, image, atlas, target.uv_layer)
    atlas.file_format = 'OPEN_EXR' if output.endswith('.exr') else 'PNG'
    atlas.filepath_raw = output
    atlas.save()


def scene_materials(receivers):
    return {obj.data.materials[i] for obj, indices in receivers.items()
            for i in indices if obj.data.materials[i]}


def bake_preset(scene, image, atlas, uv):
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


if __name__ == "__main__" and bpy.app.background:
    worker(*sys.argv[sys.argv.index("--") + 1:])

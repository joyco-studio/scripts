"""Read texture set relationships and temporarily bind native Blender image targets."""
from contextlib import ExitStack, contextmanager
from typing import NamedTuple

import bpy
import numpy as np


class TS_PG_receiver(bpy.types.PropertyGroup):
    group: bpy.props.PointerProperty(type=bpy.types.Material)


def register_links():
    # Register the same RNA layout in the editor and both isolated workers.
    bpy.utils.register_class(TS_PG_receiver)
    bpy.types.Material.ts_receivers = bpy.props.CollectionProperty(type=TS_PG_receiver)
    bpy.types.Material.ts_uv = bpy.props.EnumProperty(
        name="Atlas UV", items=[("Bake0", "Bake0", ""), ("Bake1", "Bake1", "")])


def unregister_links():
    del bpy.types.Material.ts_uv
    del bpy.types.Material.ts_receivers
    bpy.utils.unregister_class(TS_PG_receiver)


def receivers(slot):
    """Authoring links only. Never used to select runtime shaders."""
    return [link.group for link in slot.ts_receivers if link.group is not None]


def preview_material(slot):
    groups = receivers(slot)
    return groups[0] if groups else slot


def graph_owners(material):
    """Materials whose node trees own the slot's bake destinations."""
    yield material
    yield from receivers(material)


def nodes(material):
    """Image nodes on a set, or the union received by a slot (including legacy graphs)."""
    for owner in graph_owners(material):
        yield from direct_nodes(owner)


def direct_nodes(material):
    if material.node_tree:
        for node in material.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image:
                yield node


class Binding(NamedTuple):
    object: bpy.types.Object
    slot: int
    source: bpy.types.Material | None
    material: bpy.types.Material | None
    node: bpy.types.Node | None
    image: bpy.types.Image | None
    uv_layer: str | None


def uv_name(node):
    vector = node.inputs["Vector"]
    source = vector.links[0].from_node if vector.is_linked else None
    return source.uv_map if source and source.type == 'UVMAP' else None


def has_set(obj):
    """Check original material slots, including during baked preview."""
    return obj.type == 'MESH' and any(mat and mat.ts_set for mat in obj.data.materials)


def bindings():
    """Read mapped meshes’ slots and direct image nodes, even unused slots and Keep maps."""
    for obj in bpy.context.scene.objects:
        if not has_set(obj):
            continue
        for index, source in enumerate(obj.data.materials):
            material = source.ts_set if source else None
            images = list(nodes(material)) if material else []
            for node in images or [None]:
                yield Binding(obj, index, source, material, node,
                              node.image if node else None, uv_name(node) if node else None)


def used_slots(mesh):
    indices = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("material_index", indices)
    return [int(i) for i in np.unique(indices) if i < len(mesh.materials)]


def temporary(stack, owner, key, value):
    old = getattr(owner, key)
    if old != value:
        stack.callback(setattr, owner, key, old)
        setattr(owner, key, value)


class Target(NamedTuple):
    image: bpy.types.Image
    receivers: dict[bpy.types.Object, list[int]]
    materials: set[bpy.types.Material]
    uv_layer: str


def plan(scene, image, uv_layer=None):
    # Match render visibility for slot discovery, including render-only faces.
    with ExitStack() as stack:
        for obj in scene.objects:
            if has_set(obj):
                for mod in obj.modifiers:
                    temporary(stack, mod, 'show_viewport', mod.show_render)
                    if mod.show_render and mod.type in {'SUBSURF', 'MULTIRES'}:
                        temporary(stack, mod, 'levels', mod.render_levels)
        return evaluated_target(scene, image, uv_layer)


def evaluated_target(scene, image, uv_layer):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    slots = {}
    sets = set()
    for obj in scene.objects:
        if not has_set(obj):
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
    if not links:
        raise ValueError("Choose an image used by faces on an assigned texture set")
    if not uv_layer:
        layers = {uv_name(node) for _, node in links}
        if len(layers) != 1 or not all(layers):
            raise ValueError("Connect a common UV Map directly to each atlas node or pass uv_layer")
        uv_layer = layers.pop()
    targets = {mat for mat, _ in links}
    receivers = {}
    for obj, indices in slots.items():
        materials = (obj.data.materials[i] for i in indices)
        if not any(mat and mat.ts_set in targets for mat in materials):
            continue
        if uv_layer not in obj.data.uv_layers:
            raise ValueError(f"{obj.name}: missing {uv_layer}")
        receivers[obj] = indices
    return Target(image, receivers, targets, uv_layer)


def apply_contributors(stack, scene, target):
    collection = target.image.ts_exclude
    excluded = set(collection.all_objects) if collection else set()
    for obj in scene.objects:
        if obj in excluded:
            if obj not in target.receivers:
                temporary(stack, obj, 'hide_render', True)
            else:
                for ray in ('shadow', 'diffuse', 'glossy', 'transmission', 'volume_scatter'):
                    temporary(stack, obj, 'visible_' + ray, False)


@contextmanager
def prepare(image, *, destination=None, select=True, contributors=True, uv_layer=None):
    """Temporarily bind image targets for a synchronous Blender bake.

    Accept a configured image or its name, including Keep maps. Pass the yielded
    target.uv_layer to bpy.ops.object.bake. Pixels are written in place unless
    destination is supplied. select=False preserves a custom source selection.
    """
    if isinstance(image, str):
        image = bpy.data.images[image]
    target = plan(bpy.context.scene, image, uv_layer)
    with bind(target, destination or image, select, contributors):
        yield target._replace(image=destination or image)


@contextmanager
def bind(target, destination, select=True, contributors=True):
    scene, layer = bpy.context.scene, bpy.context.view_layer
    with ExitStack() as stack:
        for obj in scene.objects:
            if obj.get("ts_preview"):
                for slot in obj.material_slots:
                    temporary(stack, slot, 'link', 'DATA')
        if contributors and target.image.ts_exclude:
            apply_contributors(stack, scene, target)
        if select:
            for obj in layer.objects:
                if obj.select_get():
                    stack.callback(obj.select_set, True)
                    obj.select_set(False)
        prepared = set()
        scratch = None
        for obj, indices in target.receivers.items():
            if obj.name not in layer.objects or obj.hide_render:
                raise ValueError(f"{obj.name}: enable receiver in this render layer")
            if select:
                if obj.hide_get():
                    stack.callback(obj.hide_set, True)
                    obj.hide_set(False)
                stack.callback(obj.select_set, False)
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
                if mat.ts_set not in target.materials and scratch is None:
                    scratch = bpy.data.images.new("Other slots", 8, 8)
                    stack.callback(bpy.data.images.remove, scratch)
                stack.callback(setattr, tree.nodes, 'active', tree.nodes.active)
                node = tree.nodes.new("ShaderNodeTexImage")
                stack.callback(tree.nodes.remove, node)
                node.select = True
                node.image = destination if mat.ts_set in target.materials else scratch
                tree.nodes.active = node
        if select:
            temporary(stack, layer.objects, 'active', next(iter(target.receivers)))
        yield

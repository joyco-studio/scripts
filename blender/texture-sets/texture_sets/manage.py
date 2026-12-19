"""TS.<slot> color codes and TX.<set> texture groups have independent lifecycles."""
import re

import bpy
from mathutils import Color

from . import bundle, manifest, targets


def _find(prefix, name):
    key = prefix + manifest.check_name(name)
    mat = bpy.data.materials.get(key)
    if not mat:
        raise ValueError(f"Unknown {key}")
    return mat


def _available(prefix, name):
    key = prefix + manifest.check_name(name)
    if key in bpy.data.materials:
        raise ValueError(f"{key} already exists")
    if len(key) > 63:
        raise ValueError("Use at most 60 characters")
    return key


def list_slots():
    """All color codes, including procedural slots with no images."""
    return sorted(m.name[3:] for m in bpy.data.materials if m.name.startswith("TS."))


def list_sets():
    """Independent texture groups and any inline maps in older scenes."""
    groups = {m.name[3:] for m in bpy.data.materials if m.name.startswith("TX.")}
    for mat in bpy.data.materials:
        if mat.name.startswith("TS."):
            groups.update(name for name, _, _ in bundle.map_entries(mat))
    return sorted(groups)


def create_slot(name, color=(0.8, 0.8, 0.8, 1.0)):
    """Create a flat GLB identifier. Colors are linear RGBA or sRGB #RRGGBB."""
    if isinstance(color, str):
        if not re.fullmatch("#[0-9a-fA-F]{6}", color):
            raise ValueError("Use #RRGGBB")
        rgb = Color([int(color[i:i+2], 16)/255 for i in (1, 3, 5)])
        color = (*rgb.from_srgb_to_scene_linear(), 1)
    if len(color) != 4 or not all(0 <= v <= 1 for v in color):
        raise ValueError("Use four color components in 0–1")
    mat = bpy.data.materials.new(_available("TS.", name))
    mat.diffuse_color = color
    mat.use_fake_user = True
    return mat


def create_set(name, uv="Bake0"):
    """Create a texture group. No GLB material is created."""
    if uv not in manifest.UVS:
        raise ValueError("Choose Bake0 or Bake1")
    if name in list_sets():
        raise ValueError(f"Texture set {name} already exists")
    mat = bpy.data.materials.new(_available("TX.", name))
    mat.use_nodes = True
    mat.use_fake_user = True
    mat.ts_uv = uv
    return mat


def _rename(prefix, name, new_name):
    mat = _find(prefix, name)
    if not mat.is_editable:
        raise ValueError(f"{mat.name} is read-only")
    if name != new_name:
        mat.name = _available(prefix, new_name)
    return mat


def rename_set(name, new_name):
    if name != new_name and new_name in list_sets():
        raise ValueError(f"Texture set {new_name} already exists")
    return _rename("TX.", name, new_name)


def rename_slot(name, new_name):
    return _rename("TS.", name, new_name)


def _receivers(name, slots, remove):
    group = _find("TX.", name)
    if isinstance(slots, str):
        slots = [slots]
    codes = [_find("TS.", s) for s in dict.fromkeys(slots)]
    if not codes or not all(m.is_editable for m in codes):
        raise ValueError("Choose editable color codes")
    if any(o.get('ts_preview') for o in bpy.context.scene.objects):
        raise ValueError("Disable baked preview before editing receivers")
    for mat in codes:
        links = targets.receivers(mat)
        if remove:
            for i in reversed(range(len(mat.ts_receivers))):
                if mat.ts_receivers[i].group == group:
                    mat.ts_receivers.remove(i)
        elif group not in links:
            mat.ts_receivers.add().group = group


def add_receivers(name, slots):
    """Bake this set for the given color codes. First link supplies the preview."""
    _receivers(name, slots, False)


def remove_receivers(name, slots):
    _receivers(name, slots, True)


def slot_sets(slot):
    """Names used for authoring, including older inline maps."""
    return sorted({m.name[3:] for m in targets.receivers(slot)} |
                  {key for key, _, _ in bundle.map_entries(slot)})


def sources_by_slot(name, scene=None):
    """Original Blender materials grouped by receiving color code, even in preview."""
    scene = scene if scene is not None else bpy.context.scene
    codes = {m: set() for m in bpy.data.materials
             if m.name.startswith("TS.") and name in slot_sets(m)}
    for obj in scene.objects:
        if obj.type == 'MESH':
            for source in obj.data.materials:
                if source and source.ts_set in codes:
                    codes[source.ts_set].add(source.name)
    return {slot.name[3:]: sorted(names) for slot, names in codes.items()}


def describe_slot(name):
    mat = _find("TS.", name)
    rows = [r for r in targets.bindings() if r.material == mat]
    return dict(name=name, color=list(mat.diffuse_color),
                objects=sorted({r.object.name for r in rows}),
                sources=sorted({r.source.name for r in rows}),
                bake_sets=slot_sets(mat))


def describe(name):
    """Inspect texture data independently of runtime material selection."""
    mat = bpy.data.materials.get("TX." + manifest.check_name(name))
    grouped = sources_by_slot(name)
    images = list(targets.direct_nodes(mat)) if mat else []
    for slot in bpy.data.materials:
        if not slot.name.startswith("TS."):
            continue
        inline = [n for k, n, _ in bundle.map_entries(slot) if k == name]
        images.extend(inline)
    if not mat and not images:
        raise ValueError(f"Unknown texture set {name}")
    uv = mat.ts_uv if mat else targets.uv_name(images[0])
    rows = [r for r in targets.bindings() if r.material and r.material.name[3:] in grouped]
    return dict(name=name, uv=uv, receivers=sorted(grouped), sources_by_slot=grouped,
                objects=sorted({r.object.name for r in rows}),
                sources=sorted({r.source.name for r in rows}),
                maps=[dict(image=n.image.name, uv=targets.uv_name(n), name=n.ts_map_name,
                           excluded=n.ts_exclude_map, color_space=n.image.colorspace_settings.name,
                           float_buffer=n.image.is_float) for n in images])


def unassigned():
    """Return scene meshes with missing slots, materials or mappings."""
    return [o for o in bpy.context.scene.objects if o.type == 'MESH'
            and (not o.data.materials or any(not m or not m.ts_set for m in o.data.materials))]


def _map(objects, target, replace):
    objects = set(objects)
    if not objects:
        raise ValueError("Choose at least one mesh")
    scene_objects = set(bpy.context.scene.objects)
    changes = set()
    for obj in objects:
        if obj.type != 'MESH' or obj not in scene_objects or not obj.is_editable:
            raise ValueError(f"{obj.name}: choose an editable mesh in this scene")
        if not obj.material_slots:
            raise ValueError(f"{obj.name}: add a source material first")
        for slot in obj.material_slots:
            if slot.link != 'DATA' or obj.get("ts_preview"):
                raise ValueError(f"{obj.name}: disable baked preview and use data-linked slots")
            source = slot.material
            if not source:
                raise ValueError(f"{obj.name}: fill empty material slots first")
            if source == target:
                raise ValueError(f"{source.name}: cannot map a material to itself")
            if source.ts_set == target:
                continue
            if not source.is_editable:
                raise ValueError(f"{source.name} is read-only")
            if source.ts_set and not replace:
                raise ValueError(f"{source.name} already maps to {source.ts_set.name}. Use replace=True to change it")
            changes.add(source)
    # A source pointer applies across scenes, even to hidden meshes.
    for other in bpy.data.objects if changes else ():
        if other not in objects and other.type == 'MESH':
            for source in other.data.materials:
                if source in changes:
                    raise ValueError(f"{source.name} shared with {other.name}. Include it or make an independent copy")
    for source in changes:
        source.ts_set = target


def assign_slot(name, objects, *, replace=False):
    """Map all their source slots. Reject implicit reassignment."""
    _map(objects, _find("TS.", name), replace)


assign = assign_slot


def unassign(objects):
    """Clear all source mappings on these meshes."""
    _map(objects, None, True)


def add_map(set_name, name, size, *, uv_layer=None, color_space="Non-Color", float_buffer=False):
    """Create a square image and UV-linked destination. Leave shader wiring to the caller."""
    mat = _find("TX.", set_name)
    if uv_layer is None:
        uv_layer = mat.ts_uv
    if uv_layer != mat.ts_uv:
        raise ValueError(f"{set_name} uses {mat.ts_uv}. Create a separate set for {uv_layer}")
    if not mat.is_editable or not mat.node_tree:
        raise ValueError(f"{mat.name}: use an editable node material")
    manifest.check_name(name)
    if uv_layer not in manifest.UVS:
        raise ValueError(f"Choose a UV from {manifest.UVS}")
    if not isinstance(float_buffer, bool):
        raise ValueError("float_buffer must be True or False")
    if type(size) is not int or size <= 0:
        raise ValueError("Use a positive integer image size")
    for node in targets.nodes(mat):
        if targets.uv_name(node) == uv_layer and not node.ts_exclude_map and node.ts_map_name == name:
            raise ValueError(f"{mat.name} already has {name} on {uv_layer}")
    extension = "exr" if float_buffer else "png"
    filename = f"{set_name}-{uv_layer.lower()}-{name}.{extension}"
    if len(filename) > 63 or any(i.name == filename or bpy.path.basename(i.filepath).casefold() == filename
                                 for i in bpy.data.images):
        raise ValueError(f"Choose a shorter or unique map name for {filename}")
    tree = mat.node_tree
    uv = next((n for n in tree.nodes if n.type == 'UVMAP' and n.uv_map == uv_layer), None)
    image = bpy.data.images.new(filename, size, size, alpha=False, float_buffer=float_buffer)
    created = []
    try:
        image.file_format = 'OPEN_EXR' if float_buffer else 'PNG'
        image.filepath_raw = "//TextureSets/" + filename
        image.colorspace_settings.name = color_space
        node = tree.nodes.new('ShaderNodeTexImage')
        created.append(node)
        node.image = image
        node.ts_map_name = name
        node.label = name
        node.location = (-600, -340 * (len(list(targets.nodes(mat))) - 1))
        if not uv:
            uv = tree.nodes.new('ShaderNodeUVMap')
            created.append(uv)
            uv.uv_map = uv_layer
            uv.location = (-900, node.location.y)
        tree.links.new(uv.outputs["UV"], node.inputs["Vector"])
        # Mark generated pixels dirty so pack() uses memory, never an existing disk file.
        image.pixels[0] = 0.0
        return image
    except Exception:
        for node in created:
            tree.nodes.remove(node)
        bpy.data.images.remove(image)
        raise


def validate():
    """Return setup issues on mapped meshes, without evaluating modifiers or writing files."""
    issues = []
    materials = set()
    meshes = [o for o in bpy.context.scene.objects if targets.has_set(o)]
    if not meshes:
        issues.append("Assign a color code to at least one mesh")
    for obj in meshes:
        if not obj.data.materials:
            issues.append(f"{obj.name}: missing source material")
        if not obj.get("ts_preview") and any(slot.link == 'OBJECT' for slot in obj.material_slots):
            issues.append(f"{obj.name}: use data-linked material slots")
        layers = [layer.name for layer in obj.data.uv_layers if layer.name in manifest.UVS]
        if layers == ["Bake1", "Bake0"]:
            issues.append(f"{obj.name}: put Bake0 before Bake1")
        required = {"Bake0"}
        for i, source in enumerate(obj.data.materials):
            if not source or not source.ts_set:
                issues.append(f"{obj.name}: unmapped slot {i}")
                continue
            mat = source.ts_set
            materials.add(mat)
            required.update(targets.uv_name(n) for n in targets.nodes(mat) if not n.ts_exclude_map)
        for uv in sorted(required & set(manifest.UVS)):
            if uv not in layers:
                issues.append(f"{obj.name}: missing {uv}")
    try:
        bundle.collect_maps(sorted(materials, key=lambda m: m.name))
    except ValueError as exc:
        issues.append(str(exc))
    return issues


@bpy.app.handlers.persistent
def migrate_legacy(_):
    """Split unambiguous combined materials in memory. Keep custom graphs intact."""
    if not getattr(bpy.data, 'materials', None):
        return
    by_target = {}
    for source in bpy.data.materials:
        if source.ts_set:
            by_target.setdefault(source.ts_set, []).append(source)
    for old, sources in by_target.items():
        if not old.name.startswith("TS.") or old.ts_receivers or not old.is_editable:
            continue
        entries = list(bundle.map_entries(old))
        groups = {(key, uv) for key, node, uv in entries}
        if len(groups) != 1 or any(not s.is_editable for s in sources):
            continue
        name, uv = groups.pop()
        slot = old.name[3:]
        if uv not in manifest.UVS or "TX." + name in bpy.data.materials or len(name) > 60:
            continue
        try:
            manifest.check_name(name)
            manifest.check_name(slot)
        except ValueError:
            continue
        # Move the original graph, retaining links, drivers, scripts and active preview.
        old.name = "TX." + name
        old.ts_uv = uv
        old.use_fake_user = True
        code = create_slot(slot)
        code.diffuse_color = old.diffuse_color
        code.ts_u16 = old.ts_u16
        code.ts_receivers.add().group = old
        for source in sources:
            source.ts_set = code

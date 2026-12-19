"""Collect the initial manifest from the same evaluated meshes used for GLB export."""
import json
from pathlib import Path

import bpy

if __package__:
    from . import manifest, targets
else:
    import manifest
    import targets


def properties():
    bpy.types.ShaderNodeTexImage.ts_map_name = bpy.props.StringProperty(
        name="Map name", description="Manifest key, for example color or interaction-mask")
    bpy.types.ShaderNodeTexImage.ts_exclude_map = bpy.props.BoolProperty(
        name="Exclude from manifest", description="Omit this node from the manifest bundle")
    bpy.types.ShaderNodeTexImage.ts_set_name = bpy.props.StringProperty(
        name="Manifest set", description="Leave empty to derive the texture set name from the exported slot")


def draw(layout, material):
    header, body = layout.panel("texture_sets.manifest", default_closed=True)
    header.label(text="Manifest maps")
    if body:
        for node in targets.nodes(material):
            body.label(text=node.image.name, icon='IMAGE_DATA')
            body.prop(node.image.colorspace_settings, "name", text="Color Space")
            body.prop(node, "ts_exclude_map")
            if not node.ts_exclude_map:
                body.prop(node, "ts_map_name")
                if material.name.startswith("TS."):
                    body.prop(node, "ts_set_name", text="Set")


@bpy.app.handlers.persistent
def migrate_maps(_):
    """Read the former enum's stored integer only when loading an older setup."""
    if not getattr(bpy.data, "materials", None):
        return
    node_type = bpy.types.ShaderNodeTexImage
    node_type.ts_map_role = bpy.props.IntProperty(options={'HIDDEN'})
    node_type.ts_custom_role = bpy.props.StringProperty(options={'HIDDEN'})
    try:
        for mat in bpy.data.materials:
            if not mat.is_editable:
                continue
            for node in targets.nodes(mat):
                old = node.ts_map_role
                if not old:
                    continue
                if old == 5 and not node.is_property_set("ts_exclude_map"):
                    node.ts_exclude_map = True
                elif not node.is_property_set("ts_map_name"):
                    if old == 6:
                        node.ts_map_name = node.ts_custom_role
                    elif 1 <= old <= 4:
                        node.ts_map_name = ("color", "orm", "normal", "lightmap")[old - 1]
                node.property_unset("ts_map_role")
                node.property_unset("ts_custom_role")
    finally:
        del node_type.ts_map_role
        del node_type.ts_custom_role


def packed_filename(image, files):
    filename = bpy.path.basename(image.filepath)
    if not filename or filename in ('.', '..') or any(c in filename for c in '/\\:'):
        raise ValueError(f"{image.name}: choose a map filename")
    if len(image.packed_files) != 1 or image.source not in {'FILE', 'GENERATED'}:
        raise ValueError(f"{image.name}: pack a single image before exporting")
    if files.setdefault(filename.casefold(), image) != image:
        raise ValueError(f"Two different images use {filename}")
    return filename


def map_entries(material):
    """Resolve a texture group or a legacy material with inline map names."""
    explicit = material.name.startswith("TX.")
    base = material.name[3:]
    entries = [(n, targets.uv_name(n)) for n in targets.direct_nodes(material)]
    # Keep implicit Bake1 names stable when toggling an exclusion.
    split = len({uv for _, uv in entries if uv in manifest.UVS}) > 1
    for node, uv in entries:
        if explicit:
            name = base
        else:
            name = node.ts_set_name or (base + "-bake1" if split and uv == "Bake1" else base)
        yield name, node, uv


def collect_maps(materials):
    sets, files = {}, {}
    # A runtime-only variant may use a second set without any Blender bake receiver.
    owners = {m for m in bpy.data.materials if m.name.startswith("TX.")}
    for slot in materials:
        manifest.slot_name(slot.name)
        owners.add(slot)
        owners.update(targets.receivers(slot))
    for mat in sorted(owners, key=lambda m: m.name):
        if not mat.name.startswith(("TX.", "TS.")):
            raise ValueError(f"{mat.name}: invalid texture group")
        for name, node, uv in map_entries(mat):
            if node.ts_exclude_map:
                continue
            image = node.image
            if uv not in manifest.UVS:
                raise ValueError(f"{mat.name}: connect Bake0 or Bake1 directly to {node.name}")
            if mat.name.startswith("TX.") and uv != mat.ts_uv:
                raise ValueError(f"{name}: expected {mat.ts_uv} on {node.name}")
            manifest.check_name(name)
            group = sets.setdefault(name, {"uv": uv, "maps": {}})
            if group["uv"] != uv:
                raise ValueError(f"{name}: use separate set names for Bake0 and Bake1")
            if not node.ts_map_name:
                raise ValueError(f"{image.name}: enter a map name or exclude it in Manifest maps")
            key = manifest.check_name(node.ts_map_name)
            filename = packed_filename(image, files)
            path = 'maps/' + filename
            if group["maps"].setdefault(key, path) != path:
                raise ValueError(f"{name}: multiple files for {key}")
    return sets, files


def packed_maps(scene):
    """Read the open scene without invoking the GLB exporter or saving the blend."""
    objects = {}
    for obj in scene.objects:
        if obj.type == 'MESH':
            for source in obj.data.materials:
                if source and source.ts_set:
                    objects.setdefault(source.ts_set, set()).add(obj.name)
    materials = sorted(objects, key=lambda m: m.name)
    sets, files = collect_maps(materials)
    slots = {}
    for mat in materials:
        name = mat.name.removeprefix("TS.")
        if name in slots:
            raise ValueError(f"Duplicate slot {name}")
        slots[name] = {"color": list(mat.diffuse_color), "objects": sorted(objects[mat])}
    data = {"schema": manifest.MAPS_SCHEMA, "version": 1, "slots": slots, "sets": sets}
    paths = {}
    for image in files.values():
        if image.is_dirty:
            raise ValueError(f"Save and pack {image.name} first")
        name = bpy.path.basename(image.filepath)
        paths['maps/' + name] = image
    if not paths:
        raise ValueError("No packed maps to export on assigned materials")
    return data, paths


def export_maps(materials, folder):
    sets, files = collect_maps(materials)
    if files:
        (folder / 'maps').mkdir()
        for image in files.values():
            (folder / 'maps' / bpy.path.basename(image.filepath)).write_bytes(image.packed_file.data)
    return sets


def coverage(triangles):
    """Area of the UV union, clipped to the unit square, counting shared islands once.

    Between vertices and edge crossings the covered width varies linearly.
    Integrate at the midpoint of each such band. This avoids ambiguous face
    ownership in a triangulation with many coincident or overlapping islands.
    """
    from collections import defaultdict
    events = defaultdict(list)
    seen = set()

    def edge(p, q):
        slope = (q[1] - p[1]) / (q[0] - p[0])
        return slope, p[1] - slope * p[0]

    for tri in triangles:
        key = tuple(sorted((float(p[1]), float(p[0])) for p in tri))
        if key in seen:
            continue
        seen.add(key)
        a, b, c = key
        if a[0] >= 1 or c[0] <= 0 or a[0] == c[0]:
            continue
        outer = edge(a, c)
        for p, q in ((a, b), (b, c)):
            start, stop = max(0, p[0]), min(1, q[0])
            if start < stop:
                pair = (outer, edge(p, q))
                events[start].append((pair, 1))
                events[stop].append((pair, -1))

    def width(y):
        intervals = []
        for (m, x), (n, z) in active:
            u, v = m*y + x, n*y + z
            intervals.append((min(u, v), max(u, v)))
        total = right = 0
        for u, v in sorted(intervals):
            if u >= 1:
                break
            total += max(0, min(1, v) - max(right, u))
            right = max(right, v)
        return total

    active = defaultdict(int)
    area = 0
    levels = sorted(events)
    for lo, hi in zip(levels, levels[1:]):
        for pair, change in events[lo]:
            active[pair] += change
            if not active[pair]:
                del active[pair]
        if not active:
            continue
        # Edge order changes only at crossings, including the clipping sides.
        lines = {(0, 0), (0, 1)}
        for pair in active:
            lines.update(pair)
        cuts = {lo, hi}
        ordered = sorted((m*lo + x, m*hi + x, m, x) for m, x in lines)
        for i, (_, end, m, x) in enumerate(ordered):
            j = i
            while j and ordered[j-1][1] > end:
                _, _, n, z = ordered[j-1]
                if m != n:
                    y = (z-x)/(m-n)
                    if lo < y < hi:
                        cuts.add(y)
                ordered[j-1], ordered[j] = ordered[j], ordered[j-1]
                j -= 1
        cuts = sorted(cuts)
        area += sum((b-a)*width((a+b)/2) for a, b in zip(cuts, cuts[1:]))
    return min(1.0, area)


def measure(objects, scene):
    areas, islands, seen = {}, {}, set()
    for obj in objects:
        mesh = obj.data
        if not mesh.polygons:
            continue
        if "Bake0" not in mesh.uv_layers:
            raise ValueError(f"{obj.name}: missing Bake0")
        uv = mesh.uv_layers["Bake0"].uv
        for mat in mesh.materials:
            if mat and any(not node.ts_exclude_map and targets.uv_name(node) == 'Bake1'
                           for node in targets.nodes(mat)) and "Bake1" not in mesh.uv_layers:
                raise ValueError(f"{obj.name}: missing Bake1")
        world = obj.matrix_world.to_3x3()
        for tri in mesh.loop_triangles:
            mat = mesh.materials[tri.material_index] if mesh.materials else None
            if not mat:
                raise ValueError(f"{obj.name}: assign a texture set to every face")
            name = mat.name.removeprefix('TS.')
            a, b, c = (mesh.vertices[i].co for i in tri.vertices)
            areas[name] = areas.get(name, 0.0) + (world @ (b - a)).cross(world @ (c - a)).length / 2
            if mesh not in seen:
                islands.setdefault(name, []).append(tuple(uv[i].vector.copy() for i in tri.loops))
        seen.add(mesh)
    return {key: {"area": value * scene.unit_settings.scale_length ** 2,
                  "uvCoverage": coverage(islands[key])} for key, value in areas.items()}


def write(output, blend, digest, sets, metrics, doc):
    path = Path(output)
    slots = manifest.glb_slots(doc)
    if slots.keys() != metrics.keys():
        raise ValueError("Exported GLB slots differ from measured material slots")
    for name, slot in slots.items():
        slot.update(metrics[name])
    data = {"schema": manifest.SCHEMA, "version": manifest.VERSION,
            "source": {"blend": blend, "blendHash": digest, "glb": path.name},
            "slots": slots, "sets": sets}
    manifest.validate(data, path.parent)
    (path.parent / 'manifest.json').write_text(
        json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')

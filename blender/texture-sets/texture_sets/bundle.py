"""Collect the initial manifest from the same evaluated meshes used for GLB export."""
import json
from pathlib import Path

import bpy
from mathutils.geometry import area_tri, delaunay_2d_cdt

if __package__:
    from . import manifest, targets
else:
    import manifest
    import targets


def properties():
    bpy.types.ShaderNodeTexImage.ts_map_role = bpy.props.EnumProperty(
        name="Manifest map",
        items=[('AUTO', "Auto", "Use the node label or bake preset"),
               *((key, key, "") for key in manifest.ROLES),
               ('SKIP', "Exclude", "Omit this node from the manifest bundle")])
    bpy.types.ShaderNodeTexImage.ts_set_name = bpy.props.StringProperty(
        name="Manifest set", description="Leave empty to derive the texture set name from the exported slot")


def draw(layout, material):
    header, body = layout.panel("texture_sets.manifest", default_closed=True)
    header.label(text="Manifest maps")
    if body:
        for node in targets.nodes(material):
            body.label(text=node.image.name, icon='IMAGE_DATA')
            body.prop(node, "ts_map_role", text="Map")
            if node.ts_map_role != 'SKIP':
                body.prop(node, "ts_set_name", text="Set")


def role(node):
    if node.ts_map_role != 'AUTO':
        return node.ts_map_role
    label = node.label.strip().lower()
    if label in manifest.ROLES:
        return label
    preset = node.image.ts_pass
    inferred = {'BASE_COLOR': 'color', 'COLOR': 'color', 'TRANSFER_COLOR': 'color',
                'TRANSFER_MR': 'orm', 'NORMAL': 'normal', 'TRANSFER_NORMAL': 'normal', 'LIGHT': 'lightmap'}
    if preset not in inferred:
        raise ValueError(f"{node.image.name}: choose a map role or Exclude in Manifest maps")
    return inferred[preset]


def export_maps(materials, folder):
    sets, files = {}, {}
    for mat in materials:
        if not mat.name.startswith("TS."):
            raise ValueError(f"{mat.name}: prefix the baked material name with TS.")
        slot = manifest.check_name(mat.name.removeprefix("TS."))
        entries = [(node, targets.uv_name(node)) for node in targets.nodes(mat) if node.ts_map_role != 'SKIP']
        split = len({uv for node, uv in entries}) > 1
        for node, uv in entries:
            image = node.image
            if uv not in manifest.UVS:
                raise ValueError(f"{mat.name}: connect Bake0 or Bake1 directly to {node.name}")
            name = node.ts_set_name or (slot + "-bake1" if split and uv == "Bake1" else slot)
            manifest.check_name(name)
            group = sets.setdefault(name, {"uv": uv, "maps": {}})
            if group["uv"] != uv:
                raise ValueError(f"{name}: use separate set names for Bake0 and Bake1")
            key = role(node)
            filename = bpy.path.basename(image.filepath)
            if not filename or filename in ('.', '..') or any(c in filename for c in '/\\:'):
                raise ValueError(f"{image.name}: choose a map filename")
            if len(image.packed_files) != 1 or image.source not in {'FILE', 'GENERATED'}:
                raise ValueError(f"{image.name}: pack a single image before exporting")
            if files.setdefault(filename.casefold(), image) != image:
                raise ValueError(f"Two different images use {filename}")
            path = 'maps/' + filename
            if group["maps"].setdefault(key, path) != path:
                raise ValueError(f"{name}: multiple files for {key}")
    if files:
        (folder / 'maps').mkdir()
        for image in files.values():
            (folder / 'maps' / bpy.path.basename(image.filepath)).write_bytes(image.packed_file.data)
    return sets


def coverage(triangles):
    """Union clipped to the unit square. Overlaps and repeated islands count once."""
    points, faces = [], []
    for a, b, c in triangles:
        cross = (b - a).cross(c - a)
        if not cross:
            continue
        i = len(points)
        points.extend((a, b, c) if cross > 0 else (a, c, b))
        faces.append((i, i + 1, i + 2))
    if not faces:
        return 0.0
    square = len(faces)
    faces.append(tuple(range(len(points), len(points) + 4)))
    points.extend([(0, 0), (1, 0), (1, 1), (0, 1)])
    verts, _, tris, _, _, origins = delaunay_2d_cdt(points, [], faces, 1, 1e-9)
    area = sum(area_tri(verts[a], verts[b], verts[c]) for (a, b, c), ids in zip(tris, origins)
               if square in ids and len(ids) > 1)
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
            if mat and any(node.ts_map_role != 'SKIP' and targets.uv_name(node) == 'Bake1'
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

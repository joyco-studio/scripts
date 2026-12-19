"""End-to-end bundle export, GLB provenance and downstream validation."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).parent))
import texture_sets as ts
from texture_sets import manifest


def packed(name, folder):
    image = bpy.data.images.new(name, 8, 8)
    image.file_format = 'PNG'
    image.filepath_raw = str(folder / name)
    image.save()
    image.pack()
    return image


def plane(name, slot, color):
    bpy.ops.mesh.primitive_plane_add(size=2)
    obj = bpy.context.object
    obj.name = name
    mesh = obj.data
    mesh.uv_layers.active.name = 'Bake0'
    for loop in mesh.uv_layers.active.uv:
        loop.vector.x *= .5
    mesh.uv_layers.new(name='Bake1')
    source = bpy.data.materials.new("Artist")
    mesh.materials.append(source)
    mat = source.ts_set = bpy.data.materials.new('TS.' + slot)
    mat.diffuse_color = (.25, .5, 1, 1)
    if not mat.node_tree:
        mat.use_nodes = True
    node = attach(mat, color, 'Bake0')
    node.ts_map_name = 'color'
    return obj, mat, node


def attach(mat, image, layer):
    tree = mat.node_tree
    uv = tree.nodes.new('ShaderNodeUVMap')
    uv.uv_map = layer
    node = tree.nodes.new('ShaderNodeTexImage')
    node.image = image
    tree.links.new(uv.outputs[0], node.inputs[0])
    return node


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError as exc:
        print('Expected error', exc)
        return
    raise AssertionError("Invalid export accepted")


def test(folder):
    def tri(*points):
        return tuple(Vector(p) for p in points)
    a = tri((0, 0), (1, 0), (0, 1))
    b = tri((0, 0), (1, 1), (1, 0))
    assert abs(ts.bundle.coverage([a, a, b]) - .75) < 1e-6
    assert abs(ts.bundle.coverage([tri((-1, 0), (1, 0), (1, 2))]) - 1) < 1e-6

    nested = tri((.1, .1), (.2, .1), (.1, .2))
    assert abs(ts.bundle.coverage([nested] * 300 + [a]) - .5) < 1e-6
    source, target = folder / 'studio.blend', folder / 'assets.zip'
    color = packed("atlas.png", folder)
    light = packed("light.png", folder)
    light.ts_pass = 'LIGHT'
    obj, mat, base = plane('lampara', 'brass', color)
    base.ts_set_name = "props"
    lamp = attach(mat, light, 'Bake1')
    lamp.ts_set_name = "light"
    lamp.ts_map_name = "lightmap"
    obj.scale.x = 2
    second = obj.copy()
    second.name = 'manija'
    second.scale.x = 1
    bpy.context.scene.collection.objects.link(second)
    floor, stone, _ = plane('piso', 'stone', color)
    # Only the brass objects need the second UV channel.
    floor.data.uv_layers.remove(floor.data.uv_layers['Bake1'])
    bpy.context.scene.unit_settings.scale_length = .5
    bpy.ops.texture_sets.preview()
    assert "include_manifest" not in bpy.ops.texture_sets.maps.get_rna_type().properties
    maps_zip = folder / "only-maps.zip"
    assert bpy.ops.texture_sets.maps(filepath=str(maps_zip)) == {'FINISHED'}
    with ZipFile(maps_zip) as archive:
        assert sorted(archive.namelist()) == ['manifest.json', 'maps/atlas.png', 'maps/light.png']
        assert archive.read('maps/atlas.png') == color.packed_file.data
        archive.extractall(folder / "only-maps")
        maps_doc = json.loads(archive.read('manifest.json'))
    manifest.validate_maps(maps_doc, folder / "only-maps")
    assert maps_doc['slots']['brass']['objects'] == ['lampara', 'manija']
    assert all("sets" not in slot for slot in maps_doc["slots"].values())
    assert ts.manifest.typescript(maps_doc) == (
        "export type MaterialSlot = 'brass' | 'stone'\n"
        "export type TextureSet = 'light' | 'props' | 'stone'\n")
    lamp.ts_exclude_map = True
    assert bpy.ops.texture_sets.maps(filepath=str(maps_zip)) == {'FINISHED'}
    with ZipFile(maps_zip) as archive:
        assert sorted(archive.namelist()) == ['manifest.json', 'maps/atlas.png']
    lamp.ts_exclude_map = False
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    digest = sha256(source.read_bytes()).hexdigest()[:12]
    assert bpy.ops.texture_sets.bundle(filepath=str(target), precision='U16') == {'FINISHED'}
    assert sha256(source.read_bytes()).hexdigest()[:12] == digest
    root = folder / 'unpacked'
    with ZipFile(target) as archive:
        assert sorted(archive.namelist()) == ['manifest.json', 'maps/atlas.png', 'maps/light.png',
                                             'studio.glb']
        assert archive.read('maps/atlas.png') == color.packed_file.data
        archive.extractall(root)
    data = json.loads((root / 'manifest.json').read_text())
    assert data['schema'] == 'joyco.texture-sets' and data['version'] == 1
    assert data['source'] == {'blend': source.name, 'glb': 'studio.glb', 'blendHash': digest}
    assert data['slots']['brass'] == {'area': 3, 'uvCoverage': .5, 'objects': ['lampara', 'manija'],
                                     'color': [.25, .5, 1, 1]}, data
    assert data['slots']['stone']['area'] == 1
    assert data['sets']['props'] == data['sets']['stone'] == {'uv': 'Bake0', 'maps': {'color': 'maps/atlas.png'}}
    assert data['sets']['light'] == {'uv': 'Bake1', 'maps': {'lightmap': 'maps/light.png'}}
    assert maps_doc['sets'] == data['sets']
    glb = manifest.read_glb(root / 'studio.glb')
    for mesh in glb['meshes']:
        for primitive in mesh['primitives']:
            assert glb['accessors'][primitive['attributes']['TEXCOORD_0']]['normalized']
    manifest.validate(data, root, ['brass/lampara'], source)
    glb['materials'][0]['extensions'].pop('KHR_materials_unlit')
    reject(manifest.glb_slots, glb)
    reject(manifest.validate, data, root, ['brass/piso'])
    wrong = deepcopy(data)
    wrong['source']['blendHash'] = '0' * 12
    reject(manifest.validate, wrong, root)
    wrong = deepcopy(data)
    del wrong['slots']['stone']
    reject(manifest.validate, wrong, root)
    (root / 'maps/atlas.png').unlink()
    reject(manifest.validate, data, root)

    before = target.read_bytes()
    lamp.ts_set_name = 'props'
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    reject(ts.export_bundle, source, target)
    lamp.ts_set_name = ''
    base.ts_set_name = ''
    base.ts_map_name = ""
    base.label = "color"
    color.ts_pass = 'COLOR'
    reject(ts.bundle.collect_maps, [mat])
    base.ts_map_name = "tint"
    defaults = ts.bundle.export_maps([mat], folder)
    assert defaults['brass']['maps'] == {'tint': 'maps/atlas.png'}
    assert defaults['brass']['uv'] == 'Bake0' and defaults['brass-bake1']['uv'] == 'Bake1'
    assert target.read_bytes() == before
    stone.name = 'TS.stone.001'
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    reject(ts.export_bundle, source, target)
    assert target.read_bytes() == before
    # A downstream edit cannot introduce a UV channel missing from the GLB.
    stone.name = 'TS.stone'
    lamp.ts_exclude_map = True
    bpy.ops.texture_sets.preview()
    ts.manage.migrate_legacy(None)
    ts.create_set("alternate")
    shared = attach(bpy.data.materials["TX.alternate"], color, 'Bake0')
    shared.ts_map_name = 'color'
    wind = ts.add_map("stone", "wind", 8, float_buffer=True)
    assert wind.is_float and wind.colorspace_settings.name == 'Non-Color'
    wind.pixels[0:3] = [-2.5, 0.25, 4.0]
    wind.pack()
    obj.data.uv_layers.remove(obj.data.uv_layers['Bake1'])
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    ts.export_bundle(source, target)
    single = folder / 'single-uv'
    with ZipFile(target) as archive:
        archive.extractall(single)
    edited = json.loads((single / 'manifest.json').read_text())
    manifest.validate(edited, single)
    assert 'alternate' not in edited['slots']
    assert edited['sets']['alternate']['maps']['color'] == 'maps/atlas.png'
    maps = edited['sets']['stone']['maps']
    assert maps['wind'] == 'maps/stone-bake0-wind.exr'
    exported = bpy.data.images.load(str(single / maps['wind']))
    assert exported.is_float and list(exported.pixels[:3]) == [-2.5, 0.25, 4.0]
    maps['bad name'] = maps.pop('wind')
    reject(manifest.validate, edited, single)
    maps['wind'] = maps.pop('bad name')
    edited['sets']['stone']['uv'] = 'Bake1'
    reject(manifest.validate, edited, single)
    print("PASS: manifest, shared maps, slots, area, UV union, source hash, validation and rollback")


if __name__ == '__main__':
    assert bpy.app.background and not bpy.data.is_saved
    ts.register()
    with tempfile.TemporaryDirectory() as folder:
        test(Path(folder))
    ts.unregister()

"""Exercise the stock glTF exporter with the extension loaded."""
from pathlib import Path
import sys
import json
import struct
import tempfile
import bpy

sys.path.insert(0, str(Path(__file__).parent))
import texture_sets as ts


def test(folder):
    import io_scene_gltf2
    assert "JOYCO" in io_scene_gltf2.exporter_extension_layout_draw
    obj = bpy.context.object
    scene = bpy.context.scene
    source = obj.data.materials[0]
    assert bpy.ops.texture_sets.new_set(name="copper") == {'FINISHED'}
    group = ts.ui.selected_set(bpy.context)
    assert group.name == "TX.copper"
    assert bpy.ops.texture_sets.new_slot(name="copper") == {'FINISHED'}
    mat = ts.ui.selected_slot(bpy.context)
    assert bpy.ops.texture_sets.receiver() == {'FINISHED'}
    tex = ts.add_map("copper", "color", 16)
    tex.pack()
    tree = group.node_tree
    node = next(ts.targets.nodes(group))
    shader = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
    tree.links.new(node.outputs["Color"], shader.inputs["Base Color"])
    assert mat.name == "TS.copper"
    assert bpy.ops.texture_sets.assign_slot() == {'FINISHED'}
    assert source.ts_set == mat
    mat.diffuse_color = (.25, .5, 1, 1)
    mat.ts_u16 = True
    obj.data.uv_layers.new(name='Bake0')
    obj.data.uv_layers.new(name='Bake1')
    obj.modifiers.new('Shell', 'SOLIDIFY')
    path = folder / "native.glb"

    def export(**options):
        assert bpy.ops.export_scene.gltf(filepath=str(path), export_format='GLB', **options) == {'FINISHED'}
        return ts.manifest.read_glb(path)

    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "scene.blend"))
    doc = export(export_cameras=True, export_apply=True)
    assert doc['cameras']
    assert [m['name'] for m in doc['materials']] == ['copper'], doc['materials']
    assert doc['materials'][0]['pbrMetallicRoughness']['baseColorFactor'] == [.25, .5, 1, 1]
    assert 'KHR_materials_unlit' in doc['extensionsUsed']
    for entry in doc['materials']:
        assert entry['extensions']['KHR_materials_unlit'] == {}
        assert set(entry['pbrMetallicRoughness']) == {'baseColorFactor'}
    prim, = doc['meshes'][0]['primitives']
    assert doc['accessors'][prim['indices']]['count'] == 72
    attrs = prim['attributes']
    assert 'TEXCOORD_1' in attrs and 'TEXCOORD_2' not in attrs
    assert doc['accessors'][attrs['TEXCOORD_0']]['normalized']
    # Precision overrides are export settings, not edits to the source material.
    wm = bpy.context.window_manager
    for precision, component in [('F32', 5126), ('U16', 5123)]:
        wm.ts_uv_precision = precision
        other = export()
        attributes = other['meshes'][0]['primitives'][0]['attributes']
        assert other['accessors'][attributes['TEXCOORD_0']]['componentType'] == component
        assert other['accessors'][attributes['TEXCOORD_1']]['componentType'] == 5126
        assert mat.ts_u16
    wm.ts_uv_precision = 'SLOT'
    # Different source slots sharing a color code reuse the same exported material.
    obj.data.materials.append(source.copy())
    obj.data.polygons[0].material_index = 1
    selected = export(use_selection=True, export_cameras=True)
    assert not selected.get('cameras')
    assert [m['name'] for m in selected['materials']] == ['copper']
    assert all(p['material'] == 0 for p in selected['meshes'][0]['primitives'])
    obj.data.polygons[0].material_index = 0
    obj.data.materials.pop(index=1)
    assert not ts.preview_active(scene)
    bpy.ops.texture_sets.preview()
    assert ts.preview_active(scene)
    doc = export(export_cameras=True, export_texcoords=False, export_apply=False)
    assert doc['cameras']
    assert doc['materials'][0]['name'] == 'copper'
    prim, = doc['meshes'][0]['primitives']
    assert 'TEXCOORD_0' in prim['attributes']
    assert doc['accessors'][prim['indices']]['count'] == 36
    bpy.ops.texture_sets.preview()
    assert not ts.preview_active(scene)
    ts.create_slot("polished")
    ts.add_receivers("copper", ["polished"])
    second = source.copy()
    second.ts_set = bpy.data.materials["TS.polished"]
    obj.data.materials.append(second)
    obj.data.polygons[0].material_index = 1
    bpy.ops.texture_sets.preview()
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "scene.blend"))
    assert ts.describe("copper")["sources_by_slot"] == {
        "copper": [source.name], "polished": [second.name]}
    doc = export(export_unused_images=True, export_unused_textures=True)
    assert {m["name"] for m in doc["materials"]} == {"copper", "polished"}
    assert doc["asset"]["extras"]["joyco"]["blendHash"] == ts.manifest.blend_hash(folder / 'scene.blend')
    # Simulate an extension injecting an image after Blender gathered materials.
    previous = path.read_bytes()
    extension = ts.glTF2ExportUserExtension()
    settings = {"gltf_format": "GLB", "gltf_filepath": str(path)}
    extension.pre_export_hook(settings)
    doc["images"] = [{"uri": "leak.png"}]
    data = json.dumps(doc).encode()
    extension.output.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, len(data)+20, len(data), b"JSON") + data)
    try:
        extension.post_export_hook(settings)
    except ValueError as error:
        assert "texture-free" in str(error)
    else:
        raise AssertionError("A textured GLB was accepted")
    assert path.read_bytes() == previous and not extension.output.exists()
    bpy.ops.texture_sets.preview()
    assert obj.data.materials[0] == source and len(obj.data.uv_layers) == 3
    assert bpy.ops.texture_sets.assign_slot(clear=True) == {'FINISHED'} and not source.ts_set
    print("PASS: stock exporter, native settings, preview, UVs and set assignment")


if __name__ == "__main__":
    assert bpy.app.background and not bpy.data.is_saved
    ts.register()
    addon = bpy.context.preferences.addons.new()
    addon.module = ts.__name__
    with tempfile.TemporaryDirectory() as folder:
        test(Path(folder))
    bpy.context.preferences.addons.remove(addon)
    ts.unregister()

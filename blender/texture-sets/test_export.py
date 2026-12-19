"""Run with blender -b --factory-startup --python-exit-code 1 -P test_export.py"""
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import tempfile

import bpy

sys.path.insert(0, str(Path(__file__).parent))
import texture_sets


def test_export(folder):
    mesh = bpy.context.object.data
    original = mesh.materials[0]
    target = bpy.data.materials.new("TS.shared")
    target.diffuse_color = (0.25, 0.5, 1, 1)
    target.ts_u16 = True
    original.ts_set = target
    mesh.materials.append(original.copy())
    mesh.polygons[0].material_index = 1
    mesh.uv_layers.new(name="Bake0")
    mesh.uv_layers.new(name="Bake1")
    parent = bpy.data.objects.new("Group", None)
    bpy.context.scene.collection.objects.link(parent)
    bpy.context.object.parent = parent
    source = folder / "artist.blend"
    output = folder / "game.glb"
    bpy.ops.texture_sets.preview()
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    before = source.read_bytes()
    texture_sets.export_copy(source, output)
    glb = output.read_bytes()
    length = struct.unpack_from("<I", glb, 12)[0]
    doc = json.loads(glb[20:20 + length])
    assert doc["asset"]["extras"]["joyco"] == {
        "schema": "joyco.texture-sets", "version": 1, "blendHash": sha256(before).hexdigest()[:12]}
    assert "Group" in {node.get("name") for node in doc["nodes"]}
    assert not doc.get("images") and not doc.get("textures")
    assert [m["name"] for m in doc["materials"]] == ["shared"]
    assert doc["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"] == [0.25, 0.5, 1, 1]
    assert 'KHR_materials_unlit' in doc['extensionsUsed']
    for entry in doc['materials']:
        assert entry['extensions']['KHR_materials_unlit'] == {}
        assert set(entry['pbrMetallicRoughness']) == {'baseColorFactor'}
    primitive, = doc["meshes"][0]["primitives"]
    attrs = primitive["attributes"]
    assert "TEXCOORD_1" in attrs and "TEXCOORD_2" not in attrs
    assert doc["accessors"][attrs["TEXCOORD_0"]]["normalized"]
    assert source.read_bytes() == before
    bpy.ops.texture_sets.preview()
    assert bpy.context.object.material_slots[0].material == original
    assert len(mesh.uv_layers) == 3
    # Solidify must offset slot 0 to slot 1 (also shared), never slot 2.
    mesh.polygons[0].material_index = 0
    other = original.copy()
    other.ts_set = bpy.data.materials.new("TS.unused")
    other.ts_set.ts_u16 = True
    mesh.materials.append(other)
    bpy.context.object.modifiers.new("Shell", 'SOLIDIFY').material_offset = 1
    modified = folder / "modified.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(modified))
    texture_sets.export_copy(modified, output)
    glb = output.read_bytes()
    length = struct.unpack_from("<I", glb, 12)[0]
    doc = json.loads(glb[20:20 + length])
    assert [m["name"] for m in doc["materials"]] == ["shared"]
    primitive, = doc["meshes"][0]["primitives"]
    assert doc["accessors"][primitive["indices"]]["count"] == 72
    original.ts_set = None
    invalid = folder / "unmapped.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(invalid))
    before = invalid.read_bytes()
    for dest in [output, source]:
        try:
            texture_sets.export_copy(invalid, dest)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid export succeeded")
        assert invalid.read_bytes() == before and output.read_bytes() == glb
    assert set(folder.iterdir()) == {source, modified, invalid, output}
    original.ts_set = target
    bpy.ops.texture_sets.preview()
    obj = bpy.context.object
    assert obj.material_slots[0].link == 'OBJECT'
    texture_sets.unregister()
    assert obj.material_slots[0].link == 'DATA' and not obj.get("ts_preview")
    print("PASS: preview, UVs, colors, grouping, isolation and failure cleanup")


if __name__ == "__main__":
    assert bpy.app.background and not bpy.data.is_saved
    texture_sets.register()
    with tempfile.TemporaryDirectory() as path:
        test_export(Path(path))

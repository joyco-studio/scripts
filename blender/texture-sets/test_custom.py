"""Run embedded Text procedures in disposable workers and reload their packed results."""
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import texture_sets
from test_bake import receiver

DISTANCE = """
import bpy

def bake(context):
    assert context.uv_layer == 'Bake1'
    assert len(context.materials) == 1
    obj, = context.receivers
    distance = obj.location.z * context.source['gain']
    assert context.source['params']['offsets'][1] == 7
    assert context.source['params']['receiver'] == obj
    obj.location.z = -10
    w, h = context.image.size
    context.image.pixels[:] = (distance, 0.25, 0.75, 0.5) * (w * h)
"""

NATIVE = """
import bpy

def bake(context):
    bpy.context.scene.render.engine = 'CYCLES'
    bpy.context.scene.cycles.samples = 1
    with context.prepare():
        assert bpy.ops.object.bake(type='NORMAL', normal_space='OBJECT',
                                   uv_layer=context.uv_layer) == {'FINISHED'}
"""


def rejected(images, message, allow=True):
    before = set(bpy.data.images)
    try:
        texture_sets.bake.bake_maps(images, allow_scripts=allow)
    except ValueError as exc:
        assert message in str(exc), exc
    else:
        raise AssertionError(f"Expected {message}")
    assert set(bpy.data.images) == before


def test(folder):
    obj, node = receiver('Panel', 3, 2)
    mat = obj.data.materials[0].ts_set
    image = node.image
    image.alpha_mode = 'CHANNEL_PACKED'
    image.ts_pass = 'CUSTOM'
    image['gain'] = 2.0
    image['params'] = {'offsets': [5, 7], 'receiver': obj}
    path = str(folder / 'scripts.blend')
    rejected([image], 'choose a bake script')
    script = bpy.data.texts.new("distance.py")
    script.write(DISTANCE)
    image.ts_bake_script = script
    assert not bpy.data.is_saved
    assert bpy.ops.texture_sets.bake(all_sets=True, allow_scripts=True) == {'FINISHED'}
    assert not bpy.data.is_saved and not bpy.data.filepath
    image = node.image
    area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
    with bpy.context.temp_override(area=area):
        assert bpy.ops.texture_sets.open_script(image_name=image.name) == {'FINISHED'}
        assert area.spaces.active.text == script
        area.type = 'VIEW_3D'
    bpy.ops.wm.save_as_mainfile(filepath=path)
    rejected([image], 'explicitly allow', allow=False)
    try:
        bpy.ops.texture_sets.bake(all_sets=True)
    except RuntimeError as exc:
        assert 'explicitly allow' in str(exc)
    else:
        raise AssertionError("Script ran without approval")
    approved = texture_sets.custom.script_digest(image)
    script.clear()
    script.write(DISTANCE.replace("0.25", "0.5"))
    before = Path(path).read_bytes()
    assert approved != texture_sets.custom.script_digest(image)
    assert bpy.ops.texture_sets.bake(all_sets=True, allow_scripts=True) == {'FINISHED'}
    assert np.allclose(node.image.pixels[:4], [6, .5, .75, .5])
    assert bpy.data.filepath == path and before == Path(path).read_bytes()
    image = node.image
    script.clear()
    script.write(DISTANCE)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    before = Path(path).read_bytes()
    assert bpy.ops.texture_sets.bake(image_name=image.name, allow_scripts=True) == {'FINISHED'}
    assert obj.location.z == 3 and before == Path(path).read_bytes()
    assert node.image != image and node.image.packed_file
    assert node.image.ts_bake_script == script
    assert np.allclose(node.image.pixels[:4], [6, .25, .75, .5])

    other = mat.node_tree.nodes.new("ShaderNodeTexImage")
    mat.node_tree.links.new(node.inputs[0].links[0].from_socket, other.inputs[0])
    other.image = bpy.data.images.new("normal.png", 32, 32)
    other.image.colorspace_settings.name = 'Non-Color'
    other.image.ts_pass = 'CUSTOM'
    other.image.ts_bake_script = bad = bpy.data.texts.new("normal.py")
    bad.write("def bake(context): pass")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    rejected([other.image], "No pixels written")
    bad.clear()
    bad.write("def bake(context):\n    raise RuntimeError('failed intentionally')")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    originals = [node.image, other.image]
    rejected(originals, 'failed intentionally')
    assert [node.image, other.image] == originals
    bad.clear()
    bad.write(NATIVE)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    assert bpy.ops.texture_sets.bake(material_name=mat.name, allow_scripts=True) == {'FINISHED'}
    assert np.allclose(other.image.pixels[:4], [.5, .5, 1, 1], atol=.01)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    nodes = list(texture_sets.bake.nodes(bpy.data.materials['TS.Panel']))
    assert {n.image.ts_bake_script.name for n in nodes} == {'distance.py', 'normal.py'}
    assert all(n.image.ts_pass == 'CUSTOM' and n.image.packed_file for n in nodes)
    rejected([n.image for n in nodes], 'explicitly allow', allow=False)
    assert bpy.ops.texture_sets.bake(all_sets=True, allow_scripts=True) == {'FINISHED'}
    distance = next(n.image for n in nodes if n.image.ts_bake_script.name == 'distance.py')
    assert distance['gain'] == 2.0
    assert np.allclose(distance.pixels[:4], [6, .25, .75, .5])
    print("PASS: script approval, saved Text references, native and custom maps, rollback and replay")


if __name__ == '__main__':
    assert bpy.app.background and not bpy.data.is_saved
    texture_sets.register()
    with tempfile.TemporaryDirectory() as folder:
        test(Path(folder))
    texture_sets.unregister()

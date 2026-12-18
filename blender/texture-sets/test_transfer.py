"""Regression test for transferring an existing bake without shading it again."""
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import texture_sets
from texture_sets.transfer import resize_axis


def source_image(tree, folder, name, rgb, size=8):
    image = bpy.data.images.new(name, size, size, alpha=False)
    image.colorspace_settings.name = 'Non-Color'
    image.pixels[:] = (*[v / 255 for v in rgb], 1) * (size * size)
    image.filepath_raw = str(folder / (name + '.png'))
    image.file_format = 'PNG'
    image.save()
    node = tree.nodes.new('ShaderNodeTexImage')
    node.image = bpy.data.images.load(image.filepath_raw, check_existing=False)
    node.image.colorspace_settings.name = 'Non-Color'
    return node.outputs[0]


def test(folder):
    stripe = np.array([0, 0, 0, 255, 255, 255, 0, 0], np.uint8)[:, None, None]
    assert resize_axis(stripe, 5).ravel().tolist() == [0, 31, 255, 189, 0]
    bpy.context.scene.render.bake.margin = 1
    bpy.ops.mesh.primitive_plane_add()
    obj = bpy.context.object
    obj.ts_include = True
    src = bpy.data.materials.new("Artist")
    obj.data.materials.append(src)
    target = src.ts_set = bpy.data.materials.new("TS.atlas")
    for mat in (src, target):
        if not mat.node_tree:
            mat.use_nodes = True
    tree = src.node_tree
    shader = tree.nodes.get("Principled BSDF")
    tree.links.new(source_image(tree, folder, 'color', (33, 78, 221)), shader.inputs['Base Color'])
    normal = tree.nodes.new('ShaderNodeNormalMap')
    tree.links.new(source_image(tree, folder, 'normal', (128, 128, 192)), normal.inputs[1])
    tree.links.new(normal.outputs[0], shader.inputs['Normal'])
    split = tree.nodes.new('ShaderNodeSeparateColor')
    tree.links.new(source_image(tree, folder, 'packed', (0, 55, 77)), split.inputs[0])
    for index, name in enumerate(('Roughness', 'Metallic'), 1):
        tree.links.new(split.outputs[index], shader.inputs[name])

    uv = obj.data.uv_layers.new(name='Bake0')
    obj.data.uv_layers[0].active_render = True
    for loop in uv.uv:
        loop.vector = tuple((v * 6 + 1) / 16 for v in loop.vector)
    tree = target.node_tree
    vector = tree.nodes.new('ShaderNodeUVMap')
    vector.uv_map = 'Bake0'
    expected = {'COLOR': (33, 78, 221), 'NORMAL': (128, 128, 255), 'MR': (255, 55, 77)}
    for kind in expected:
        node = tree.nodes.new('ShaderNodeTexImage')
        node.image = bpy.data.images.new(kind + '.png', 16, 16, alpha=False)
        node.image.colorspace_settings.name = 'Non-Color'
        node.image.ts_pass = 'TRANSFER_' + kind
        tree.links.new(vector.outputs[0], node.inputs[0])
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'tiles.blend'))
    assert bpy.ops.texture_sets.bake(material_name=target.name) == {'FINISHED'}
    for node in texture_sets.bake.nodes(target):
        pixels = np.rint(np.array(node.image.pixels[:]).reshape(16, 16, 4)[:, :, :3] * 255)
        kind = node.image.ts_pass.removeprefix('TRANSFER_')
        assert np.all(pixels[:8, :8] == expected[kind]), (kind, pixels[0, 0])
        assert not pixels[8:].any() and not pixels[:, 8:].any()
    # Resample the scalar images independently before packing the channels.
    artist = src.node_tree
    metal = source_image(artist, folder, 'metal', (99, 99, 99), size=4)
    artist.links.new(metal, shader.inputs['Metallic'])
    mr = next(n for n in texture_sets.bake.nodes(target) if n.image.ts_pass == 'TRANSFER_MR')
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'mixed.blend'))
    texture_sets.bake.bake_maps([mr.image])
    packed = np.rint(np.array(mr.image.pixels[:]).reshape(16, 16, 4) * 255)
    assert np.all(packed[:8, :8, :3] == (255, 55, 99))
    print("PASS: transfer from blank targets, filter, padding, normals and channel packing")


if __name__ == '__main__':
    assert bpy.app.background and not bpy.data.is_saved
    texture_sets.register()
    with tempfile.TemporaryDirectory() as folder:
        test(Path(folder))
    texture_sets.unregister()

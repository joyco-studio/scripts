"""Exercise stored source images, exact region copies and reprojection in Blender."""
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import texture_sets
from texture_sets.atlas import dilate, patches
from test_bake import receiver


def target(mat, name, **recipe):
    tree = mat.node_tree
    tex = tree.nodes.new('ShaderNodeTexImage')
    tree.links.new(next(n for n in tree.nodes if n.type == 'UVMAP').outputs[0], tex.inputs[0])
    image = bpy.data.images.new(name, 8, 8)
    image.ts_pass = 'ATLAS'
    image.colorspace_settings.name = 'Non-Color'
    image['ts_atlas'] = recipe
    tex.image = image
    return tex


def test(folder):
    desk, kept = receiver("Desk", 0, 1)
    kept.image.ts_pass = 'KEEP'
    mat = desk.data.materials[0].ts_set
    mesh = desk.data
    uv = mesh.uv_layers['Bake1']
    for name in ('ColorUV', 'LightUV'):
        attr = mesh.attributes.new(name, 'FLOAT_VECTOR', 'CORNER')
        for corner, point in zip(attr.data, uv.uv):
            u, v = point.vector
            corner.vector = (u, 1 - v, 0)
    light = bpy.data.images.new("light", 8, 8, float_buffer=True)
    light.pixels[:] = (1, 1, 1, 1) * 64
    light.pack()
    color = bpy.data.images.new("color", 8, 8)
    color.colorspace_settings.name = 'Non-Color'
    color.pixels[:] = [c for y in range(8) for x in range(8) for c in (x/8, y/8, 1, 1)]
    color.pack()
    expected = np.array(color.pixels[:]).reshape(8, 8, 4)
    # Copy a top-left crop with one pixel of edge padding.
    region = [1, 1, 2, 2, 1, 1, 2, 2]
    tile = target(mat, 'tile.png', source=color, regions=region, padding=1)
    combined = target(mat, 'lit.png', source=light, color=color, color_uv='ColorUV',
                      light_uv='LightUV', padding=0, gain=1., alpha=True)
    encoded = target(mat, 'log.png', source=light, light_uv='LightUV', padding=1, stops=10)
    try:
        patches(dict(source=color, regions=region * 2), 8, 8)
    except ValueError as exc:
        assert 'Overlapping' in str(exc)
    else:
        raise AssertionError("Overlapping regions accepted")
    source = folder / 'source.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    before = source.read_bytes()
    assert bpy.ops.texture_sets.bake(all_sets=True) == {'FINISHED'}
    assert before == source.read_bytes()
    assert kept.image.ts_pass == 'KEEP'
    assert np.allclose(np.array(combined.image.pixels[:]).reshape(8, 8, 4), expected, atol=1/255)
    assert abs(encoded.image.pixels[0] - np.log2(129)/10) < 1/255
    assert np.allclose(np.array(tile.image.pixels[:]).reshape(8, 8, 4)[7, 0], expected[6, 1], atol=1/255)
    # Submit the consumer first. It must see this run's pixels, even though
    # the two workers load separate copies of the originally saved blend.
    copy = target(mat, 'copy.png', source=tile.image, regions=[0, 0, 8, 8, 0, 0, 8, 8])
    tile.image['ts_atlas']['regions'] = [3, 3, 2, 2, 1, 1, 2, 2]
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    texture_sets.bake.bake_maps([copy.image, tile.image])
    assert copy.image['ts_atlas']['source'] == tile.image
    assert np.allclose(copy.image.pixels[:], tile.image.pixels[:])
    assert np.allclose(np.array(copy.image.pixels[:]).reshape(8, 8, 4)[7, 0], expected[4, 3], atol=1/255)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    texture_sets.bake.bake_maps([tile.image])
    assert copy.image['ts_atlas']['source'] == tile.image
    tile.image['ts_atlas']['source'] = copy.image
    try:
        texture_sets.bake.bake_maps([tile.image, copy.image])
    except ValueError as exc:
        assert 'Circular' in str(exc)
    else:
        raise AssertionError("Circular recipes accepted")
    tile.image['ts_atlas']['source'] = color
    saved = folder / 'baked.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(saved))
    bpy.ops.wm.open_mainfile(filepath=str(saved), load_ui=False)
    for node in texture_sets.bake.nodes(bpy.data.materials['TS.Desk']):
        if node.image.ts_pass == 'ATLAS':
            assert node.image['ts_atlas']['source'].packed_file
            assert node.image.packed_file
    mask = np.zeros((5, 5), bool)
    mask[2, 2] = True
    padded = mask.astype('u1')
    dilate(padded, mask, 1)
    assert padded.sum() == 5
    print("PASS: all sets, region padding, lit color, log light, saved recipes")


if __name__ == '__main__':
    assert bpy.app.background and not bpy.data.is_saved
    texture_sets.register()
    with tempfile.TemporaryDirectory() as folder:
        test(Path(folder))
    texture_sets.unregister()

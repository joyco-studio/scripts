"""Exercise the public helpers without a saved scene or a configured bake preset."""
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from test_bake import receiver
import texture_sets


def test():
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 1
    layer = bpy.context.view_layer
    prop = layer.objects.active
    a, left = receiver("Left", 2, 1)
    b, right = receiver("Right", 4, 1)
    right.image = image = left.image
    image.ts_pass = 'KEEP'
    for obj, offset in ((a, 0), (b, .5)):
        for loop in obj.data.uv_layers["Bake1"].uv:
            loop.vector.x = offset + loop.vector.x / 2
    image.ts_exclude = bpy.data.collections.new("Excluded")
    image.ts_exclude.objects.link(prop)
    image.ts_exclude.objects.link(a)
    source = a.data.materials[0]
    tree = source.node_tree
    tree.nodes.active = tree.nodes["Principled BSDF"]
    bpy.ops.object.select_all(action='DESELECT')
    prop.select_set(True)
    layer.objects.active = prop
    assert bpy.ops.texture_sets.preview() == {'FINISHED'}

    assert bpy.types.TS_PT_sets.__module__ == texture_sets.__name__
    rows = list(texture_sets.bindings())
    assert {r.object for r in rows} == {a, b}
    assert all(r.image == image and r.uv_layer == "Bake1" for r in rows)
    assert all(r.source.ts_set == r.material == r.object.material_slots[r.slot].material for r in rows)
    output = bpy.data.images.new("Working normals", 64, 64, float_buffer=True)
    output.colorspace_settings.name = 'Non-Color'
    original = image.pixels[:]

    def state():
        return (layer.objects.active, set(bpy.context.selected_objects), prop.hide_render,
                a.visible_shadow, a.material_slots[0].link, a.material_slots[0].material,
                tree.nodes.active, [(n.name, n.select) for n in tree.nodes], set(bpy.data.images))

    before = state()
    with texture_sets.prepare(image.name, destination=output) as target:
        assert set(target.receivers) == {a, b} == set(bpy.context.selected_objects)
        assert target.image == output and tree.nodes.active.image == output
        assert prop.hide_render and not a.visible_shadow
        assert a.material_slots[0].material == source
        assert bpy.ops.object.bake(type='NORMAL', normal_space='OBJECT', margin=0,
                                   uv_layer=target.uv_layer) == {'FINISHED'}
    assert state() == before, (state(), before)
    assert image.pixels[:] == original and image.ts_pass == 'KEEP'
    pixels = np.array(output.pixels[:]).reshape(64, 64, 4)
    assert np.allclose(pixels[32, [16, 48], :3], [.5, .5, 1], atol=.01)

    try:
        with texture_sets.prepare(image, select=False, contributors=False, uv_layer="UVMap") as target:
            assert target.uv_layer == "UVMap" and tree.nodes.active.image == image
            assert bpy.context.selected_objects == [prop] and layer.objects.active == prop
            assert not prop.hide_render and a.visible_shadow
            raise RuntimeError("cancel")
    except RuntimeError as exc:
        assert str(exc) == 'cancel'
    assert state() == before
    # Project one source onto the active receiver without clearing the other island.
    prop.select_set(False)
    a.select_set(True)
    b.select_set(True)
    layer.objects.active = a
    output.pixels[:] = [0.0] * len(output.pixels)
    before = state()
    with texture_sets.prepare(image, destination=output, select=False, contributors=False) as target:
        assert bpy.ops.object.bake(type='NORMAL', normal_space='OBJECT', margin=0,
                                   use_selected_to_active=True, cage_extrusion=3,
                                   use_clear=False, uv_layer=target.uv_layer) == {'FINISHED'}
    assert state() == before
    pixels = np.array(output.pixels[:]).reshape(64, 64, 4)
    assert np.allclose(pixels[32, 16, :3], [.5, .5, 1], atol=.01), pixels[32, 16]
    assert np.allclose(pixels[32, 48, :3], 0)
    print("PASS: native object normals, shared atlas, selection, preview and failure cleanup")


if __name__ == "__main__":
    assert bpy.app.background and not bpy.data.is_saved
    texture_sets.register()
    test()
    texture_sets.unregister()

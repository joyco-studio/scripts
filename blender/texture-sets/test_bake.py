"""blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_bake.py"""
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import texture_sets


def receiver(name, z, size):
    bpy.ops.mesh.primitive_plane_add(size=size, location=(0, 0, z))
    obj = bpy.context.object
    obj.name = name
    obj.data.uv_layers.new(name="Bake1")
    source = bpy.data.materials.new(name)
    obj.data.materials.append(source)
    if not source.node_tree:
        source.use_nodes = True
    source.node_tree.nodes["Principled BSDF"].inputs['Base Color'].default_value = (0.8, 0.2, 0.1, 1)
    material = bpy.data.materials.new("TS." + name)
    if not material.node_tree:
        material.use_nodes = True
    tree = material.node_tree
    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = 'Bake1'
    node = tree.nodes.new("ShaderNodeTexImage")
    tree.links.new(uv.outputs[0], node.inputs[0])
    image = bpy.data.images.new(name + ".exr", 64, 64, float_buffer=True)
    image.colorspace_settings.name = 'Non-Color'
    image.ts_pass = 'LIGHT'
    image.pack()
    node.image = image
    source.ts_set = material
    return obj, next(texture_sets.bake.nodes(material))


def test(folder):
    scene = bpy.context.scene
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    scene.world = None
    scene.cycles.samples = 3
    scene.cycles.max_bounces = 0
    scene.cycles.use_denoising = False
    scene.render.bake.margin = 1
    bpy.ops.object.light_add(type='SUN')
    bpy.context.object.data.energy = 3
    desk, floor = receiver("Desk", 0, 4)
    item, top = receiver("Pickable", 1, 2)
    desk.data.materials.append(None)  # Leftover slot with no assigned faces.
    source = desk.data.materials[0]
    item.data.materials.append(source)  # An unused set must not make this a receiver.
    source.ts_set.name = "TS.desk"
    item.data.materials[0].ts_set.name = "TS.pickable"
    floor.ts_map_name = top.ts_map_name = "light"
    original = floor.image
    original_bytes = original.pixels[:]
    path = folder / "scene.blend"

    def run(node):
        bpy.ops.wm.save_as_mainfile(filepath=str(path))
        before = path.read_bytes()
        result, = texture_sets.bake.bake_maps([node.image])
        assert path.read_bytes() == before
        assert node.image == result and result.packed_file
        assert desk.data.materials[0] == source and source.ts_set
        return np.array(result.pixels[:]).reshape(64, 64, 4)[32, 32, :3]

    shadow = run(floor)
    item.visible_shadow = False
    clear = run(floor)
    lit = run(top)
    print("LIGHT", shadow, clear, lit, flush=True)
    assert shadow.max() < 0.02 and clear.min() > 0.2 and lit.min() > 0.2
    assert original.pixels[:] == original_bytes
    assert not item.hide_render and not item.visible_shadow
    item.visible_shadow = True
    blockers = bpy.data.collections.new("Movable")
    scene.collection.children.link(blockers)
    blockers.objects.link(item)
    floor.image.ts_exclude = blockers
    assert np.allclose(run(floor), clear, atol=.01)
    assert floor.image.ts_exclude == blockers
    assert bpy.ops.texture_sets.maps(filepath=str(folder / 'maps.zip')) == {'FINISHED'}
    with ZipFile(folder / 'maps.zip') as maps:
        print('MAPS', maps.namelist())
        assert set(maps.namelist()) == {'manifest.json', 'maps/Pickable.exr', 'maps/Desk.exr'}
    # The same image can be shared by two different baked materials.
    top.image = floor.image
    for obj, offset in ((desk, 0), (item, .5)):
        for loop in obj.data.uv_layers["Bake1"].uv:
            loop.vector.x = offset + loop.vector.x / 2
    mask = item.modifiers.new("Viewport only", 'MASK')
    mask.vertex_group = item.vertex_groups.new(name="Empty").name
    mask.show_render = False
    # Both meshes must receive light even while the movable prop cannot cast it.
    run(floor)
    pixels = np.array(floor.image.pixels[:]).reshape(64, 64, 4)
    assert mask.show_viewport and not mask.show_render
    assert top.image == floor.image
    assert np.allclose(pixels[32, [16, 48], :3], clear, atol=.01), pixels[32, [16, 48]]

    target = source.ts_set
    color = target.node_tree.nodes.new("ShaderNodeTexImage")
    color.ts_map_name = "color"
    color.image = bpy.data.images.new("color.png", 64, 64)
    color.image.ts_pass = 'BASE_COLOR'
    source.node_tree.nodes["Principled BSDF"].inputs['Metallic'].default_value = 1
    target.node_tree.links.new(floor.inputs[0].links[0].from_socket, color.inputs[0])
    before = floor.image, color.image
    # A failed worker must leave both images unchanged.
    item.hide_render = True
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    try:
        texture_sets.bake.bake_maps(reversed(before))
    except ValueError as exc:
        assert "enable receiver" in str(exc), exc
    else:
        raise AssertionError("Hidden receiver was ignored")
    assert (floor.image, color.image) == before
    item.hide_render = False
    assert bpy.ops.texture_sets.preview() == {'FINISHED'}
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    assert bpy.ops.texture_sets.bake(material_name=target.name) == {'FINISHED'}
    assert floor.image != before[0] and color.image != before[1]
    assert color.image.packed_file and floor.image.packed_file
    assert desk.material_slots[0].material == target
    assert bpy.ops.texture_sets.preview() == {'FINISHED'}
    assert desk.material_slots[0].material == source
    pixels = np.array(color.image.pixels[:]).reshape(64, 64, 4)
    assert pixels[32, 16, 0] > .5 and pixels[32, 48, 0] < .01
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    target = bpy.data.materials["TS.desk"]
    light, albedo = texture_sets.bake.nodes(target)
    assert light.image.ts_exclude.name == "Movable"
    assert light.image.ts_pass == 'LIGHT' and albedo.image.ts_pass == 'BASE_COLOR'
    assert bpy.ops.texture_sets.maps(filepath=str(folder / 'baked.zip')) == {'FINISHED'}
    with ZipFile(folder / 'baked.zip') as maps:
        assert set(maps.namelist()) == {'manifest.json', 'maps/Desk.exr', 'maps/color.png'}, maps.namelist()
        assert maps.read('maps/color.png').startswith(b'\x89PNG')
    # Only the underside generated by Solidify uses the atlas material.
    panel, underside = receiver("Panel", 3, 1)
    panel.data.materials.append(panel.data.materials[0])
    panel.data.materials[0] = bpy.data.materials["Pickable"]
    solidify = panel.modifiers.new("Thickness", 'SOLIDIFY')
    solidify.material_offset = 1
    solidify.show_viewport = False
    underside.image.ts_pass = 'BASE_COLOR'
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    result, = texture_sets.bake.bake_maps([underside.image])
    assert np.array(result.pixels[:]).reshape(64, 64, 4)[32, 32, 0] > .5
    print("PASS: lighting, shared scene isolation, collection exclusions and packed maps")


if __name__ == "__main__":
    assert bpy.app.background and not bpy.data.is_saved
    texture_sets.register()
    with tempfile.TemporaryDirectory() as folder:
        test(Path(folder))
    texture_sets.unregister()

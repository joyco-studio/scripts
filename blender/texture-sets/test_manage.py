"""Exercise the agent API in a factory scene."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

import bpy

sys.path.insert(0, str(Path(__file__).parent))
import texture_sets as ts


def rejects(message, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError as exc:
        assert message in str(exc), exc
    else:
        raise AssertionError(f"Expected {message}")


def test_legacy_maps():
    # Write a file using the previous enum layout, then load it with the new API.
    node_type = bpy.types.ShaderNodeTexImage
    keys = ("AUTO", "color", "orm", "normal", "lightmap", "SKIP", "CUSTOM")
    node_type.ts_map_role = bpy.props.EnumProperty(items=[(k, k, "") for k in keys])
    node_type.ts_custom_role = bpy.props.StringProperty()
    mat = ts.create_set("legacy")
    for key in keys:
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.new(key, 4, 4)
        node.ts_map_role = key
        if key == "CUSTOM":
            node.ts_custom_role = "wind"
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "legacy.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        del node_type.ts_map_role
        del node_type.ts_custom_role
        bpy.ops.wm.open_mainfile(filepath=path)
    maps = {entry["image"]: entry for entry in ts.describe("legacy")["maps"]}
    assert maps["AUTO"]["name"] == "" and maps["SKIP"]["excluded"]
    assert maps["CUSTOM"]["name"] == "wind"
    assert all(maps[k]["name"] == k for k in keys[1:5])
    assert not hasattr(node_type, "ts_map_role")


def test_selection():
    """Run the deferred sidebar sync explicitly in background Blender."""
    context = bpy.context
    obj = context.object
    source = obj.data.materials[0]
    code = ts.create_slot("skin")
    other = ts.create_slot("control")
    first = ts.create_set("dairy")
    second = ts.create_set("light", uv="Bake1")
    ts.add_receivers("dairy", ["skin"])
    ts.add_receivers("light", ["skin"])
    source.ts_set = code

    def redraw():
        ts.ui.follow_selection(context)
        if bpy.app.timers.is_registered(ts.ui._sync_pending):
            bpy.app.timers.unregister(ts.ui._sync_pending)
            ts.ui._sync_pending()
        return ts.ui.selected_slot(context), ts.ui.selected_set(context)

    assert redraw() == (code, first)
    bpy.ops.texture_sets.inspect(material=other.name)
    bpy.ops.texture_sets.inspect(material=second.name)
    assert redraw() == (other, second)  # Manual browsing survives a redraw.
    # Background Blender has a single window. Exercise the second window's
    # RNA storage with a distinct pointer and the same real WindowManager.
    another = SimpleNamespace(window_manager=context.window_manager,
                              window=SimpleNamespace(as_pointer=lambda: 42))
    state = ts.ui.browser(another, create=True)
    state.slot_index = bpy.data.materials.find(code.name)
    state.set_index = bpy.data.materials.find(first.name)
    ts.create_slot("a-first")
    ts.create_set("a-first")
    assert redraw() == (other, second)
    assert ts.ui.selected_slot(another) == code
    assert ts.ui.selected_set(another) == first
    obj.data.materials.append(bpy.data.materials.new("Plain"))
    obj.active_material_index = 1
    assert redraw() == (None, None)
    assert ts.ui.browser(another) is None  # Closed windows are pruned.
    obj.data.materials[1].ts_set = other
    assert redraw() == (other, None)
    bpy.ops.texture_sets.preview()
    obj.active_material_index = 0
    assert obj.active_material == first
    assert redraw() == (code, first)
    bpy.ops.texture_sets.preview()
    context.view_layer.objects.active = None
    assert redraw() == (None, None)
    context.view_layer.objects.active = obj
    assert redraw() == (code, first)


def test_excluded_inline():
    slot = ts.create_slot("inline")
    slot.use_nodes = True
    for name, layer in (("finish", "Bake0"), ("shine", "Bake1")):
        uv = slot.node_tree.nodes.new("ShaderNodeUVMap")
        uv.uv_map = layer
        node = slot.node_tree.nodes.new("ShaderNodeTexImage")
        slot.node_tree.links.new(uv.outputs["UV"], node.inputs["Vector"])
        node.ts_map_name = "color"
        node.ts_set_name = name
        node.image = bpy.data.images.new(name + ".png", 4, 4)
        if name == "finish":
            node.image.filepath_raw = "//finish.png"
            node.image.pixels[0] = 0
            node.image.pack()
    node.ts_exclude_map = True
    bpy.context.object.data.materials[0].ts_set = slot
    ts.manage.migrate_legacy(None)
    assert "shine" in ts.list_sets()
    assert ts.describe_slot("inline")["bake_sets"] == ["finish", "shine"]
    assert ts.describe("shine")["maps"][0]["excluded"]
    # Excluded destinations remain inspectable even when they are unpacked.
    assert "shine" not in ts.bundle.collect_maps([slot])[0]


def test_linked_receiver():
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "library.blend")
        mat = ts.create_set("linked")
        image = ts.add_map("linked", "color", 8)
        image.ts_pass = 'BASE_COLOR'
        image.pack()
        bpy.data.libraries.write(path, {mat})
        bpy.data.materials.remove(mat)
        bpy.data.images.remove(image)
        with bpy.data.libraries.load(path, link=True) as (_, data):
            data.materials = ["TX.linked"]
        ts.create_slot("local")
        bpy.context.object.data.materials[0].ts_set = bpy.data.materials["TS.local"]
        ts.add_receivers("linked", ["local"])
        image = next(ts.targets.nodes(data.materials[0])).image
        with patch.object(ts, "run_copy") as worker:
            rejects("Make TX.linked local", ts.bake.bake_maps, [image])
            worker.assert_not_called()


def test():
    a = bpy.context.object
    source = bpy.data.materials.new("Wood")
    a.data.materials.clear()
    a.data.materials.append(source)
    b = a.copy()
    b.data = a.data.copy()
    bpy.context.collection.objects.link(b)
    assert "ts.create_set" in ts.agent_guide()
    group = ts.create_set("props")
    assert ts.list_slots() == []
    mat = ts.create_slot("props", color="#ff8844")
    ts.add_receivers("props", slots=["props"])
    assert ts.list_sets() == ["props"]
    rejects("already exists", ts.create_set, "props")
    rejects("Invalid name", ts.create_set, "Props")
    rejects(b.name, ts.assign, "props", [a])
    assert not source.ts_set and not list(ts.bindings())
    ts.assign("props", objects=[a, b])
    assert source.ts_set == mat and {r.object for r in ts.bindings()} == {a, b}
    assert ts.describe("props")["sources_by_slot"] == {"props": ["Wood"]}
    assert bpy.ops.texture_sets.inspect(material="TX.props") == {'FINISHED'}
    assert ts.ui.selected_set(bpy.context) == group
    assert bpy.ops.texture_sets.inspect(material="TS.props") == {'FINISHED'}
    assert ts.ui.selected_slot(bpy.context) == mat
    assert ts.describe("props")["objects"] == sorted([a.name, b.name])
    assert not ts.unassigned() and len(ts.validate()) == 2
    for obj in (a, b):
        obj.data.uv_layers.new(name="Bake0")
    assert bpy.ops.texture_sets.preview() == {'FINISHED'}
    assert ts.describe("props")["sources_by_slot"] == {"props": ["Wood"]}
    rejects("preview", ts.unassign, [a, b])
    assert bpy.ops.texture_sets.preview() == {'FINISHED'}
    ts.create_set("other")
    ts.create_slot("other")
    rejects("replace=True", ts.assign, "other", [a, b])
    assert source.ts_set == mat
    rejects("already exists", ts.rename_set, "props", "other")
    ts.rename_set("props", "furniture")
    assert source.ts_set.name == "TS.props"
    ts.rename_slot("props", "plastic")
    ts.create_set("lighting", uv="Bake1")
    ts.add_receivers("lighting", ["plastic"])
    assert ts.describe_slot("plastic")["bake_sets"] == ["furniture", "lighting"]
    rejects("Bake0", ts.add_map, "furniture", "lightmap", 16, uv_layer="Bake1")
    rejects("positive", ts.add_map, "furniture", "orm", 0)
    rejects("Invalid name", ts.add_map, "furniture", "../foo", 16)
    for name in ("color", "normal", "orm", "lightmap"):
        uv = "Bake1" if name == "lightmap" else "Bake0"
        image = ts.add_map("lighting" if uv == "Bake1" else "furniture", name=name, size=16, uv_layer=uv)
        assert image.colorspace_settings.name == 'Non-Color'
        assert list(image.size) == [16, 16]
        assert any(r.image == image and r.uv_layer == uv and r.node.ts_map_name == name for r in ts.bindings())
        assert any("pack" in issue for issue in ts.validate())
        image.pack()
    mask = ts.add_map("furniture", "interaction-mask", 16, color_space="sRGB")
    assert mask.colorspace_settings.name == "sRGB" and not mask.is_float
    mask.pack()
    rejects("already has", ts.add_map, "furniture", "interaction-mask", 16)
    rejects("already has", ts.add_map, "furniture", "color", 16)
    assert len(ts.describe("furniture")["maps"]) == 4
    assert len(ts.validate()) == 2, ts.validate()
    for obj in (a, b):
        obj.data.uv_layers.new(name="Bake1")
    assert not ts.validate(), ts.validate()
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
    assert not ts.validate(), ts.validate()
    assert len(ts.describe("furniture")["maps"]) == 4
    assert "interaction-mask" in {m["name"] for m in ts.describe("furniture")["maps"]}
    a, b = [bpy.data.objects[n] for n in ts.describe("furniture")["objects"]]
    source = a.data.materials[0]
    ts.assign("other", [a, b], replace=True)
    assert source.ts_set.name == "TS.other"
    assert ts.describe("furniture")["sources_by_slot"] == {"plastic": []}
    assert ts.describe("other")["sources_by_slot"] == {}
    rejects("shared", ts.unassign, [a])
    ts.unassign(objects=[a, b])
    assert set(ts.unassigned()) == {a, b} and not source.ts_set
    assert not list(ts.bindings()) and not ts.bake.materials(bpy.context.scene)
    assert bpy.ops.texture_sets.preview() == {'FINISHED'}
    assert not a.get("ts_preview") and not b.get("ts_preview")
    print("PASS: set management, shared sources, UV maps and validation")


if __name__ == "__main__":
    assert bpy.app.background and not bpy.data.is_saved
    ts.register()
    test()
    test_excluded_inline()
    test_legacy_maps()
    test_linked_receiver()
    test_selection()
    ts.unregister()

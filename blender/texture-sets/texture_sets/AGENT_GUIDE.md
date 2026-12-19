# JOYCO Color Codes & Texture Sets

Work with two independent namespaces. A **color code** is a GLB slot identifier (`TS.brass` → `brass`). Each color code exports with `KHR_materials_unlit` (Three.js `MeshBasicMaterial`). Its swatch helps artists inspect geometry. A **texture set** (`TX.props` → `props`) describes external files and one UV channel. Bake receivers only affect Blender. The application binds slots to runtime materials and those materials choose sets. Never infer this relationship from matching names or colors.

## Inspect before editing

```python
import bpy, sys
ts = sys.modules[bpy.types.TS_PT_sets.__module__]
for name in ts.list_slots():
    print(ts.describe_slot(name))  # color, original materials, objects and bake links
for name in ts.list_sets():
    print(ts.describe(name))       # sources_by_slot groups Blender materials by color code
rows = list(ts.bindings())
print([o.name for o in ts.unassigned()], ts.validate())
```

Use `ts.describe_slot(code)["bake_sets"]` for the reverse direction. Inspect each custom script for its pixel inputs. Bake receivers identify destinations.

Each binding uses the original data slot, including during preview. `r.source.ts_set` is the historical RNA name for the **color code** (`r.material`). Inspect `r.node`, `r.image`, `r.uv_layer` and `r.node.id_data` for the actual texture graph. A procedural slot can have no maps. Some older files keep inline nodes with per-node names. Group work by image datablock across all sets. Check `image.get("ts_atlas")`, color space, UVs, resolution, shader wiring and scripts before changes. KEEP skips preset runs only.

## Manage groups in the open scene

```python
ts.create_slot("brass", color="#db971e")
ts.create_slot("paint", color="#6152bf")
ts.assign_slot("brass", objects=[bpy.data.objects["Handle"]])
ts.assign_slot("paint", objects=[bpy.data.objects["Door"]])
ts.create_set("props", uv="Bake0")
ts.add_receivers("props", slots=["brass", "paint"])
color = ts.add_map("props", "color", size=1024, color_space="sRGB")
ts.create_set("light", uv="Bake1")
ts.add_receivers("light", slots=["paint"])
light = ts.add_map("light", "lightmap", size=512, float_buffer=True)
```

- Substitute actual objects. `assign_slot` maps all source slots and rejects accidental edits to other users. Disable preview first. Use `replace=True` for intentional changes. Use `ts.unassign(objects)` to clear source assignments. A single source slot can be assigned with `source.ts_set = bpy.data.materials["TS.brass"]` after reviewing every user.
- `ts.rename_slot` and `ts.rename_set` are independent. `ts.remove_receivers("props", slots=["paint"])` changes Blender links only. The first linked group supplies the preview. Add mesh UVs separately, preserve artist UVs, wire preview shaders, fill maps and pack them. Byte PNG and Non-Color are defaults. `float_buffer=True` uses EXR. Names start with a lowercase letter and allow lowercase letters, digits and hyphens.
- `ts.validate()` checks mapped meshes and map configuration. Also inspect unassigned meshes, evaluated geometry, UV overlaps and pixels. Never silently discard UVs or change material identities to reduce file size.

## Connect application code

1. Read the actual GLB slots and `manifest.json`. Validate before and after optimization with the bundled `manifest.py manifest.json --blend scene.blend --variant brass/Handle --types names.d.ts`. Pass each real variant separately. Preserve `asset.extras.joyco`, original object names and both bake UVs. For glTF Transform use `prune({keepAttributes:true, keepLeaves:true, keepExtras:true})`. Never reattach images to GLBs.
2. Inspect the project's material registry and shader conventions. Use generated `MaterialSlot` and `TextureSet` types. Implement the registry in application code, including TSL, shader nodes or other framework materials. A procedural slot can require zero sets. Reuse decoded maps across different shaders. Let code choose additional sets on other UVs.
3. Load external paths relative to the manifest. Use channel 0 for Bake0 and 1 for Bake1. Set glTF texture flipY to false in Three.js. Apply color spaces and packed channel meanings explicitly. Check UV availability per receiver. Fail on missing names or files.
4. Resolve `slot/original-object-name` before the base slot. Validate variants against slot objects. Use the bundled `runtime.mjs` helper for GLTFLoader or implement equivalent logic in the framework. Keep names from GLB JSON even when the loader sanitizes them. Never encode runtime shader choices or object variants in the manifest. Test the final scene and every variant.

## Bake into a working image

For example, with Cycles active and a configured normal map, select the intended image from the inventory and run synchronously in Object Mode.

```python
image = bpy.data.images["props_normal.png"]  # Substitute the actual image name.
working = bpy.data.images.new("Normal preview", *image.size, float_buffer=True)
working.colorspace_settings.name = 'Non-Color'
with ts.prepare(image, destination=working) as target:
    print(target.receivers, target.materials)
    result = bpy.ops.object.bake(type='NORMAL', normal_space='OBJECT',
                                 uv_layer=target.uv_layer, margin=8)
    assert result == {'FINISHED'}
```

The example chooses object-space normals. Match the actual shader's conventions. The helper uses editable, data-linked shader materials. It selects receivers and binds temporary nodes. It restores those changes on exit. Omitting `destination` writes directly to the configured image. Pixel edits survive errors.

- For selected-to-active, set up the sources and active receiver yourself and pass `select=False` to prepare. For a partial rebake, start from the existing pixels and pass `use_clear=False` to Blender. Verify the untouched islands.
- An optional image-specific `ts_exclude` collection suppresses lighting contributions while allowing receivers to be baked. Pass `contributors=False` to manage visibility yourself. Pass `uv_layer=` to prepare for a custom UV mapping.
- Check each receiver's pixels and preview the result before replacing shared links. The native helper leaves linking, packing and saving to the caller. Sidebar presets run from a temporary snapshot of the open scene and swap in packed results. Manifest bundles read the saved file.

## Save and replay a custom image procedure

Use **Custom script** when an image needs project-specific Python. Each destination stores a pointer to a local, internal Blender Text block. Multiple destinations can share a script. Inspect existing assignments and source with `image.ts_bake_script` and `text.as_string()` before editing. Never execute unfamiliar code just because a scene contains it.

For example, this Text computes each pixel's distance from the center of the atlas in UV units. Use a **Non-Color** image, preferably float for numerical data.

```python
def bake(context):
    import numpy as np

    width, height = context.image.size
    x = (np.arange(width, dtype='f4') + 0.5) / width - 0.5
    y = (np.arange(height, dtype='f4') + 0.5) / height - 0.5
    rgba = np.ones((height, width, 4), dtype='f4')
    rgba[:, :, :3] = np.hypot(y[:, None], x)[..., None]
    context.image.pixels.foreach_set(rgba.ravel())
    context.image.update()
```

To assign the reviewed source above, use the destination from the inventory and a string containing the complete Python code.

```python
text = bpy.data.texts.new("bake_distance.py")
text.use_module = False
text.write(python_source)
image.ts_bake_script = text
image.ts_pass = 'CUSTOM'
```

Pack or save any edited source images first. The batch captures the current scene and internal Texts once, including unsaved edits. Save the working blend afterward to keep the recipes and results. After reviewing the exact script and obtaining permission to run it, call `bpy.ops.texture_sets.bake(image_name=image.name, allow_scripts=True)`. For a set or all sets this flag authorizes **every** custom script in that request. Inspect every assignment first. A worker runs Python with normal user permissions, including file and network access.

- `context.image` is the fresh output. Write pixels into it and finish synchronously. The extension handles saving, packing and relinking. `context.source` is the configured destination from the snapshot. Inspect its name, settings and custom properties for inputs.
- `context.receivers`, `context.materials` and `context.uv_layer` describe the shared atlas. Use `bpy.context` for Blender's own scene context.
- To run a native bake, set the required render engine, then use `with context.prepare():` around `bpy.ops.object.bake(..., uv_layer=context.uv_layer)`. This optional helper binds the output and applies the image’s exclusion collection. It accepts `select=False` and `contributors=False`. Direct pixel procedures choose their own inputs.
- Each script runs once per distinct destination in a separate copy of the snapshot. Do not rely on execution order or edits from other scripts. Failures leave the artist's map links unchanged. External side effects cannot be rolled back.
- After success, re-read the destination from its material node. The replacement keeps its script reference. Inspect the pixels before saving. The extension does not track when scripts or inputs become stale.

## Export

- Save the blend and pack edited maps first. Run `bpy.ops.texture_sets.bundle(filepath="/path/to/studio.zip")` for the complete v1 manifest, GLB, source stamp and external maps. The worker reads the saved file. Inspect the resulting files and validate them.
- Native `bpy.ops.export_scene.gltf(filepath="/path/to/scene.glb", export_format="GLB")` uses Blender’s export filters. The enabled plugin enforces texture-free GLBs. Native Bake0 precision uses `bpy.context.window_manager.ts_uv_precision` (SLOT, U16 or F32). Bundle export accepts the same identifiers as `precision=`. SLOT preserves each material’s `ts_u16` flag. Use the bundle when geometry metrics are needed.
- `bpy.ops.texture_sets.maps(filepath="/path/to/maps.zip")` exports a standalone map inventory without GLB metadata. Check `node.ts_map_name` and `node.ts_exclude_map`. Legacy inline graphs may also use `node.ts_set_name`.

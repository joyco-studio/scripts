# Texture Sets in the current Blender scene

Texture Sets describes where results belong. Choose the native Blender operation that fits the asset. You can use the mappings alone, prepare temporary image targets, or replay an existing sidebar preset.

## Inspect before editing

```python
import bpy, sys
ts = sys.modules[bpy.types.TS_PT_sets.__module__]
rows = list(ts.bindings())
for r in rows:
    print(r.object.name, r.slot, r.source, r.material, r.image, r.uv_layer,
          r.object.ts_contribute, r.image and r.image.ts_exclude)
```

- Each row starts at an included mesh's original data slot, even during baked preview. Follow `r.source.ts_set` to its baked material (`r.material`). Inspect `r.node` for the destination Image Texture. Unmapped slots and indirect UV connections can produce `None`. Unused slots are included in this inventory.
- Group by image datablock across materials. A shared image may contain islands from multiple objects. Check the actual UV layout, image size, color space and shader connections. GLB export uses Bake0 and optionally Bake1. Preserve the artist UVs.
- Check `image.ts_pass` for optional presets. KEEP skips preset runs. It does not protect pixels from native baking. Check `image.get("ts_atlas")` for existing atlas inputs before changing their layout.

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
- By default, `ts_contribute=False` and the image's `ts_exclude` collection suppress lighting contributions while allowing receivers to be baked. Pass `contributors=False` to manage visibility yourself. Pass `uv_layer=` to prepare for a custom UV mapping.
- Check each receiver's pixels and preview the result before replacing shared links. The native helper leaves linking, packing and saving to the caller. Sidebar presets instead read the saved scene in a background copy and swap in packed results. A GLB export reads the saved file.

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

Save the working blend before running. After reviewing the exact script and obtaining permission to run it, call `bpy.ops.texture_sets.bake(image_name=image.name, allow_scripts=True)`. For a set or all sets this flag authorizes **every** custom script in that request. Inspect every assignment first. A worker runs Python with normal user permissions, including file and network access.

- `context.image` is the fresh output. Write pixels into it and finish synchronously. The extension handles saving, packing and relinking. `context.source` is the configured destination from the saved scene. Inspect its name, settings and custom properties for inputs.
- `context.receivers`, `context.materials` and `context.uv_layer` describe the shared atlas. Use `bpy.context` for Blender's own scene context.
- To run a native bake, set the required render engine, then use `with context.prepare():` around `bpy.ops.object.bake(..., uv_layer=context.uv_layer)`. This optional helper binds the output and applies contribution settings. It accepts `select=False` and `contributors=False`. Direct pixel procedures choose their own inputs.
- Each script runs once per distinct destination in a separate copy of the saved scene. Do not rely on execution order or edits from other scripts. Failures leave the artist's map links unchanged. External side effects cannot be rolled back.
- After success, re-read the destination from its material node. The replacement keeps its script reference. Inspect the pixels before saving. The extension does not track when scripts or inputs become stale.

## Export a JOYCO texture set bundle

Inspect `row.node.ts_map_role` and `row.node.ts_set_name` for mapped nodes in `ts.bindings()`. Set the role to `color`, `orm`, `normal`, `lightmap` or `SKIP`. `AUTO` recognizes an exact map label or a supported bake preset. Each set uses one directly connected UV Map (Bake0 or Bake1). Names default to the GLB slot without `TS.`, with `-bake1` for the second UV when both are used. Override per node to share sets or keep stable names across atlas changes.

After saving and packing, run `bpy.ops.texture_sets.bundle(filepath="/path/to/studio.zip")`. The worker reads the saved file. Inspect `manifest.json`, the GLB and the maps. Keep slot names and texture set names independent. Application code owns material choices and per-object variants. After changing map paths or grouping, run the bundled `manifest.py` validator on the unpacked manifest.

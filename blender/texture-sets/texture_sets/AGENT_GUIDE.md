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

## Preserve a reusable procedure

When a custom procedure should travel with the scene, store its reviewed Python source in an internal Blender Text block, for example `bake_TS.props.py`. Include the intended set, input images, UVs and output handling in the script. Check existing `bpy.data.texts` before creating or replacing anything. Keep automatic execution disabled and save the working blend when requested.

This is a naming convention. The extension does not record arbitrary Python calls, associate scripts automatically, or track freshness. Inspect embedded code before running it and only execute trusted procedures within the user's requested scope.

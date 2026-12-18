# Texture Sets

Install the ZIP with **Preferences → Add-ons → Install from Disk**. Open the **Texture Sets** tab in the 3D View sidebar.

1. Check **Include in GLB** on every exported object, including cameras, armatures and empty pose markers. Alt-click the checkbox for the selected objects. Keep their collections selectable in the active view layer.
2. Keep the artist UVs. Create **Bake0** for the atlas and optionally **Bake1** for lighting or a second state, in that order. Use the baking workflow below or pack images from an existing bake.
3. Create a normal Blender material for each set. For example, **TS.brass** exports as **brass**. Connect the baked images through named UV Map nodes. Its viewport color, metallic and roughness define the flat GLB material. Enable **Export 16-bit Bake0 UVs** to halve the storage used by Bake0 coordinates in the GLB. Both U and V must stay within 0–1 or export fails. Leave it off for tiling outside that range or to retain 32-bit float precision.
4. On each original material, choose its baked material in the sidebar. This mapping applies everywhere the source material is shared. Make an independent copy of a source material for faces that use a different set.
5. **Toggle Baked Preview** uses object slots to display the baked material. Material Preview shows the node graph. Solid shading with Material color shows the GLB colors. Toggle back before editing slots or source shaders. This requires data-linked source slots.
6. Save the artist file, then use **File → Export → Texture Sets (.glb)**. **Export Packed Maps (.zip)** collects direct Image Texture nodes from the baked materials. Image filenames must be unique. Repack edited images first.

Export reads the saved file. A background Blender process works on a temporary sibling copy so relative paths still resolve. The UI waits for it to finish. The add-on replaces the chosen GLB only after it checks the output. It never saves the artist file. A headless export reads the disk version even if there are changes in memory.

UV layout, channel packing, mobile variants and game-specific shaders remain separate. The GLB export applies modifiers, includes cameras, custom attributes, skins and sampled animation, and omits morph targets. Use the normal exporter for assets needing other settings.

## Export a JOYCO v1 manifest

Use **File → Export → Export GLB + Maps + Manifest (.zip)** or the equivalent sidebar button. Save the blend with the images packed first. The ZIP contains the texture-free GLB named after the blend, `manifest.json` and a `maps/` folder of original packed files. Export stages and checks everything before replacing the ZIP. The standalone GLB and map exports remain available.

- Name baked materials `TS.<slot>`. Slot and set names must match `^[a-z][a-z0-9-]*$`. Each exported mesh needs Bake0 and a material on every face.
- Connect a **UV Map** node directly to each destination Image Texture. Open **Manifest maps** on the baked material to set the role and optional set name per node.
- **Auto** recognizes the node labels `color`, `orm` (R occlusion, G roughness, B metallic), `normal` and `lightmap`. Otherwise it uses the base/diffuse color, normal, diffuse light or transfer preset. For other bakes choose the role explicitly or select **Exclude**. Export preserves the packed bytes and does not repack channels or transcode to KTX2.
- Blank set names follow the slot. If a material uses both UVs, the Bake1 group defaults to `<slot>-bake1`. Override the names to use, for example, `props` on Bake0 and `light` on Bake1. Multiple sets can reference one packed image. A set cannot mix UVs or assign two distinct files to one role.
- The `slots` table reflects GLB material names, base colors and object names. Surface area is measured in square meters after modifiers and world transforms. UV coverage is the union of Bake0 triangles clipped to the unit square. Overlapping islands count once. The `sets` table is independent. Choose which sets a shader uses in application code.
- Each GLB carries `asset.extras.joyco` with the schema, version and first 12 hex digits of the saved blend's SHA-256. A matching hash identifies a shared source file. It does not authenticate the exported pixels.

### Validate in a build

After unpacking or editing the manifest, run the included standard-library validator with Python 3.11+ from this repository. Supply the source blend to detect stale exports and repeat `--variant` for each application variant. The plugin cannot discover the application's material registry on its own.

```sh
python3 blender/texture-sets/texture_sets/manifest.py output/manifest.json \
  --blend studio.blend --variant plastic/visor
```

The validator checks the v1 names, GLB metadata, slots, objects, colors, UV channels present on GLB meshes and relative map files. Application code checks that each chosen set matches its specific mesh. A failed check returns a nonzero exit code.

## Agent discovery

The extension ships its [agent guide](texture_sets/AGENT_GUIDE.md). Install the discovery skill separately from [JOYCO Agent Skills](https://github.com/joyco-studio/skills) for agents that can run Python in Blender.

```sh
pnpx skills add joyco-studio/skills --skill blender-texture-sets
```

From Blender Python, read the guide shipped with the enabled version without locating the repository.

```python
import bpy, sys
ts = sys.modules[bpy.types.TS_PT_sets.__module__]
print(ts.agent_guide())
```

## Native baking with Python or MCP

Start by inspecting the current scene. The extension exposes Blender objects directly, so an agent can follow material links, examine shaders, inspect UVs and check the current lighting setup. These helpers work on the open scene, including unsaved changes. No preset is required.

```python
import bpy
import sys

# Resolve the enabled extension even when its repository name varies.
texture_sets = sys.modules[bpy.types.TS_PT_sets.__module__]
for row in texture_sets.bindings():
    print(row.object.name, row.slot, row.source, row.material, row.image,
          row.uv_layer, row.object.ts_contribute, row.image and row.image.ts_exclude)
```

Each row describes a data-linked source slot on an included mesh and a direct Image Texture node on its baked material. The inventory includes unused slots and **Keep existing** images. Missing mappings and indirect UV connections appear as `None`. Inspect `row.node` and `row.material.node_tree` for custom graphs. For a custom workflow such as baking to vertex colors, use this inventory alone and run Blender normally.

For an image bake, `prepare` temporarily activates target nodes on the original shaders, directs unrelated slots to a scratch image and selects the receivers that share the atlas. It honors contribution settings and suspends baked preview. Pass the resolved UV layer to Blender. Choose your own engine, passes, shading, samples and bake options.

```python
# Example for a scene already using Cycles. Pick the actual image from bindings().
image = bpy.data.images["props_normal.png"]
working = bpy.data.images.new("Normal preview", *image.size, float_buffer=True)
working.colorspace_settings.name = 'Non-Color'
with texture_sets.prepare(image, destination=working) as target:
    print(target.receivers, target.materials)
    result = bpy.ops.object.bake(type='NORMAL', normal_space='OBJECT',
                                 uv_layer=target.uv_layer, margin=8)
    assert result == {'FINISHED'}
```

Inspect the working image before replacing any set links. The helper never saves, packs or swaps the result. **Omitting `destination` writes to the configured image in place**, even with **Keep existing**. Pixel changes survive exceptions. Use a separate destination for experiments.

- `target.receivers` maps each receiving object to its used slot indices. `target.materials` holds the participating set materials. `target.image` is the actual destination.
- Use `select=False` for custom selection and active object, including selected-to-active baking. Set up the source and receiver yourself. For a partial bake on a shared atlas preserve the other islands, for example with `use_clear=False` on an existing image.
- Use `contributors=False` to leave render and ray visibility alone. Supply `uv_layer="MyUV"` to override direct UV Map discovery. GLB export still uses Bake0 and Bake1.
- Run the bake synchronously inside the block. Temporary nodes, selection, visibility and preview overrides are restored when the block exits, including on errors. Work in Object Mode with editable data-linked materials. Avoid saving, reloading or deleting scene data inside the block.

## Optional sidebar presets

For repeatable jobs, choose a preset on the image. Its size controls the bake resolution. Its **Optional preset** and optional **Exclude** collection are saved in the blend. Existing maps default to **Keep existing**, including externally baked images.

1. In the baked material, connect a **UV Map** node named for the UV layer (`Bake0` or `Bake1`) directly to each destination **Image Texture** vector input. Keep the shader's original texture coordinates on the source materials. Arrange non-overlapping islands for all receivers of each atlas before baking.
2. Under **Texture Sets → Bake presets**, choose the pass per image. **Base color** reads the Base Color input of a Principled BSDF connected to the material output, including metallic surfaces. **Diffuse light** uses direct and indirect diffuse illumination without albedo. Other choices include diffuse color, combined, tangent normals, roughness, emission and AO.
3. Set samples and bake margin in Blender. Save the blend, then use **Bake** for one image, **Bake Set** for all enabled images on that material, or **Run All Bake Presets** for every enabled map on included objects. Shared images run once. Keep all receiving meshes selectable and renderable. The active view layer, frame, lights and world come from the saved scene.
4. Inspect with **Toggle Baked Preview**. Undo to reject the result or save to keep it. Pack or save any painted edits before rebaking. The worker reads the last saved file even in background mode.

**Movable props.** Leave **Include in GLB** on for the headphones. Turn off **Contribute to bakes** on them, or put them in a collection and choose that collection in **Exclude** on just the desk lightmap. Bake the desk and headphones. The desk gets no permanent headphone shadow. The headphones receive light on their own map. If both use the same map, both are baked together with the excluded prop's secondary ray visibility disabled. Excluding a receiver also disables its own shadowing. Lights and occluders can contribute without being exported.

**Shared atlases.** All included meshes whose set points to the same image participate, even across different set materials. All references must agree on the bake UV. Other material slots use temporary scratch targets. A partial rebake of one object on a shared sheet would erase the other islands, so membership comes from the material links rather than the viewport selection.

Each pass runs in a fresh background Blender copy. The interface waits for completion. Only after all passes succeed does the add-on swap in new packed images. The original files stay on disk. Float, light and combined results use EXR. Other results use PNG. The old files are never overwritten automatically. Leave custom channel packs and encoded game lightmaps on **Keep existing** unless you have a separate conversion step.

### Custom scripts stored in the blend

1. In Blender's Text Editor, create an internal Text block defining `def bake(context):`. Leave **Register** off. See the [distance map example and Python API](texture_sets/AGENT_GUIDE.md#save-and-replay-a-custom-image-procedure).
2. On a destination image in **Texture Sets → Bake presets**, choose **Custom script** and select the Text. **Open Script** shows it in the Text Editor. Save the blend.
3. Choose **Run Script**, **Bake Set** or **Run All Bake Presets**. Review every script listed before approving. The extension never runs these scripts on file open. **Only run trusted code.** The temporary Blender process has access to your files and can run commands on your computer.
4. Inspect the packed result and save to keep it. The script stays attached to the replacement image. Several images can share one Text. A shared destination runs once per batch.

Scripts write to a fresh `context.image` using Python, NumPy or Blender's baker. Use **Non-Color** for data and **Channel Packed** for independent RGBA values. Choose float images for values outside 0–1. A failed batch leaves the original map links in place. Files or other resources modified directly by a script are outside this rollback.

### Transfer existing bakes

For an existing set of baked image textures, choose **Transfer base color**, **Transfer normals** or **Transfer roughness + metal**. These methods copy full texture tiles, including pixels outside the mesh islands. Use Cycles when lighting, procedural shaders or the UV layout have changed in a way that requires shading the surface again.

- The source material must use a Principled BSDF connected to Surface. Connect the source images directly, through a tangent Normal Map for normals or through RGB Separate Color for packed scalar channels. Input coordinates can use a UV Map, the active render UVs or an identity Mapping node.
- The destination UVs must scale and offset the source UVs into integer pixel rectangles. Use positive scales, no rotation or wrapping. The scene bake margin extends the edge pixels on all four sides. Leave that space free around each tile. A shared source tile can be used by multiple meshes.
- The transfer filters the encoded RGB values with Lanczos-3, normalizes resized normals, and writes white, roughness and metallic into R, G and B respectively. Outputs are 8-bit RGB PNGs. Source images must be opaque, file-backed (packed is fine), and either byte images or 16-bit PNGs. Use **Keep existing** for cutouts and custom channel encodings.
- Set `image.ts_pass` to `TRANSFER_COLOR`, `TRANSFER_NORMAL` or `TRANSFER_MR` to configure this from Python. For example, a 2048² atlas with 1024² tiles and 8 px margins uses 1008² interiors. The lower left tile maps each source UV component to `(8 + 1008 * uv) / 2048`. Save the recipe, then use **Bake Set**.

### Atlas recipes

Use **Atlas recipe** to build a map from existing source images in the blend. This is useful when moving a group of UV islands, combining lighting with base color or storing lighting for a shader that decodes log RGB. The source images are Blender datablocks. Pack them before saving the working file. Create a byte destination image and connect it directly to the set's UV Map node, as for other bakes.

An agent can configure the image's `ts_atlas` custom property from Blender Python. No external script is needed to replay the recipe. For example, this crops a 128 × 128 patch, resizes it to 64 × 64 and extends the edges by two pixels on all sides.

```python
atlas.ts_pass = 'ATLAS'
atlas['ts_atlas'] = {
    'source': bpy.data.images['Original color.png'],
    'regions': [0, 0, 128, 128, 2, 2, 64, 64],
    'padding': 2,
    'alpha': True,
}
```

Each group of eight integers gives source x, y, width, height followed by destination x, y, width, height. Pixel coordinates start at the top left. Edge sampling clamps at the source border. Regions including padding must fit and cannot overlap. Optionally set `background` to another image to fill unused space by extending its edges. Keep the regions in sync with changes to your UV layout.

For lighting, supply an HDR `source` and `stops` to encode linear light as `log2(1 + 128 × light) / stops`. Instead of regions, set `light_uv` to a source UV layer name to reproject the light onto the destination UV triangles. Use `padding` to extend covered texels by a radius in pixels. To bake lit color, provide `color` (sRGB source image), `color_uv` and a positive `gain` instead of `stops`. The output stores linear color times light divided by the gain, converted back to sRGB. The runtime must apply the same gain. The optional `alpha` flag preserves the original color alpha.

For imported assets, a source UV name may instead refer to a corner vector attribute in top-left texture coordinates. Its third component on the light attribute stores an optional correction for destination V rounding. Reprojection uses the source mesh topology. Apply topology changes on a working copy before authoring these coordinates.

When a batch includes both a recipe and its inputs, the inputs bake first. Baking just an input updates its reference in included recipes. Run the dependent recipes to refresh their pixels. Circular inputs in a batch are rejected.

Atlas recipes reuse the lighting in their inputs. Update the input lightmap when lighting or shadow contributors change. Only Cycles recalculates lighting from the scene.

### Running presets from Python

Use the same persistent Blender properties as the sidebar. For example, with an existing target set and prepared UVs, configure a recipe on a working copy.

```python
import bpy

prop = bpy.data.objects["Headphones"]
prop.ts_include = True
prop.ts_contribute = False
prop.data.materials[0].ts_set = bpy.data.materials["TS.props"]
light = bpy.data.images["desk_light.exr"]
light.ts_pass = 'LIGHT'
light.ts_exclude = bpy.data.collections["Movable"]
```

After saving the recipe, run one of these operators. Requests containing custom scripts require explicit approval with `allow_scripts=True` after reviewing all selected scripts. Preview before saving the resulting images.

```python
bpy.ops.texture_sets.bake(image_name="desk_light.exr")
# Or bake all configured maps on a set
bpy.ops.texture_sets.bake(material_name="TS.props")
# Or rebuild every configured set from the saved scene
bpy.ops.texture_sets.bake(all_sets=True)
```

## Development

From the repository root, run these commands with Blender on PATH.

```sh
node scripts/blender-addons.mjs validate
node scripts/blender-addons.mjs build texture-sets
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_export.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_manifest.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_native.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_custom.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_bake.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_transfer.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_atlas.py
```

The tests check failed exports and bakes, light exclusion, shared UV atlases, preview restoration and packed images after reopening.

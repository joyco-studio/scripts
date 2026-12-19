# JOYCO Color Codes & Texture Sets

Install the ZIP with **Preferences → Add-ons → Install from Disk**. The sidebar tab is **JOYCO**. The extension ID stays `texture_sets`.

| In Blender | Export | Runtime |
| --- | --- | --- |
| Color code `TS.brass` | Flat GLB material named `brass` | Look up `brass` in the material registry |
| Texture set `TX.props` | External maps and UV channel in `sets.props` | Load once and share across shaders |
| Bake receivers | Blender-only destinations and preview links | Application code chooses sets and uniforms |

A slot can have no images, as with a procedural beam. Named TX groups with exportable maps are file-wide, so a runtime variant can load a set without a Blender receiver. Two slots can receive one atlas. A slot can receive a color set on Bake0 and a light set on Bake1. A runtime variant can switch sets without changing the GLB if the UV layouts match. Colors are visual identifiers. Use names as keys.

## Playground

[Download Tractor-Beam.blend](https://r2.joyco.studio/blender/texture-sets/Tractor-Beam.blend) to try the color codes, texture sets and embedded bake recipes. The editable scene includes the source meshes, animation, packed images and Blender Text blocks. Review embedded Python before enabling a custom bake.

From the repository root, use Node 20+ to manage the working copy.

```sh
node blender/texture-sets/playground.mjs pull    # restore a missing .context/Tractor-Beam.blend
node blender/texture-sets/playground.mjs check   # compare the saved file with the public download
node blender/texture-sets/playground.mjs push    # replace the CDN copy and verify it
```

Pull never overwrites an existing file. After editing the playground, pack new assets, save the blend and push it to the same URL. Publish only the shared playground, never another artist file. For uploads, use JOYCO MCP’s `create_upload` with bucket `cdn`, key `blender/texture-sets/Tractor-Beam.blend` and filename `.context/Tractor-Beam.blend`. Supply the returned `uploadUrl` as `JOYCO_UPLOAD_URL` for the push command, or run the MCP upload script and then `check`. Never commit the temporary URL. Pull and check need no authentication.

## Trace a material

Hover the **?** beside either list for a definition, or click it for a popup. Selecting a mesh or switching material slots highlights its color code and first linked bake set, even during baked preview. Checkmarks identify all linked sets. Unassigned materials clear both highlights. Each Blender window keeps its own highlights. You can browse manually until that window’s active selection or its assignment changes. Click a code or set to inspect it without changing the assignment. Under a selected set, expand **Blender Materials** to see the reverse lookup grouped by color code. This inventory includes unused source slots. For a custom bake, the displayed script determines the actual pixel inputs.

`Bake0` and `Bake1` are reserved export layers for `TEXCOORD_0` and `TEXCOORD_1`. Keep descriptive names on all other UV layers. Sets sharing a layout can use the same channel.

## Author in Blender

1. Under **Color Codes**, create a slot, choose its swatch, then pick a mesh and source material and click **Assign**. A source material shares its assignment across all objects. Copy it first for independent control. **Select** locates affected objects. Code names and set names each follow `^[a-z][a-z0-9-]*$`.
2. Keep artist UVs. Add **Bake0** and optionally **Bake1**. Choose **Bake0 precision** in the GLB or bundle exporter. Per color code keeps saved settings. 16-bit halves Bake0 storage and rejects coordinates outside 0–1. Use 32-bit for tiling. These overrides leave source UVs and Bake1 alone.
3. Under **Texture Sets**, create a group, choose its UV and use **Add Map**. For existing images, wire Image Texture nodes directly to a UV Map node in the `TX.` material and give them names under **Manifest maps**. Reuse image datablocks across groups when they share an atlas. A group uses one UV and a single file per key.
4. With preview disabled, select a color code and a texture set, then add the code as a bake receiver. Repeat for other codes or sets. **Enable Baked Preview** displays the first linked set’s graph through object slots. Wire that graph for the desired look. Click a thumbnail label to inspect its full image. Turn off preview before changing assignments.
5. Pack the maps and save your blend. The bundle uses assigned meshes and their rig and parent dependencies. Source edits stay in Blender.

Older combined materials with one unambiguous set migrate on load. The texture graph becomes `TX.<name>` and the source points to a separate `TS.<slot>` carrying its original color. Multi-group or ambiguous graphs stay inline on their original slot. Inspect **Manifest maps** there. Older Auto maps need an explicit key or exclusion. Previous object inclusion and contribution flags are ignored.

## Export

- **File → Export → glTF 2.0 → GLB** uses Blender’s object filters, modifier, camera, compression and animation options. While this add-on is enabled, all native GLB exports use flat materials and suppress images, including in unrelated scenes. Each JOYCO slot uses `KHR_materials_unlit` so Three.js loads it as a `MeshBasicMaterial`. The slot carries its name and swatch color. Supply metallic and roughness in the application shader. A JOYCO scene with color codes requires a saved source, assigned faces and Bake0. Only Bake0 and Bake1 UVs travel. The exporter validates a staged GLB before replacing the destination. The separate `.gltf` format is unchanged.
- **Export Maps + Manifest** always includes `maps/` and `manifest.json`. This standalone `joyco.texture-maps` inventory reflects live source assignments, including unused slots. It has no GLB provenance or geometry metrics. Excluded maps are omitted.
- **File → Export → Export GLB + Maps + Manifest** produces the complete `joyco.texture-sets` v1 bundle. Its isolated worker uses the saved blend, applies modifiers and validates before publishing. The ZIP contains a texture-free GLB, packed files under `maps/` and one `manifest.json`. The GLB and manifest share the first 12 hex digits of the saved blend’s SHA-256. Re-export them together after UV edits.

The v1 `slots` table holds GLB material names, linear RGBA colors, object names, evaluated area in m² and Bake0 UV coverage. The independent `sets` table holds one UV and a map dictionary per set. Standard keys are `color`, `orm` (occlusion, roughness, metallic), `normal` and `lightmap`. Named extensions such as `signal` are allowed. No slot stores a runtime set choice. Only export the GLB geometry layer. Never embed images during downstream processing. Preserve unreferenced UVs, material names, object names and asset extras.

### Validate in a build

After unpacking or editing the manifest, run the included standard-library validator with Python 3.11+ from this repository. Supply the source blend to detect stale exports and repeat `--variant` for each application variant. The plugin cannot discover the application's material registry on its own.

```sh
python3 blender/texture-sets/texture_sets/manifest.py output/manifest.json \
  --blend studio.blend --variant plastic/visor --types output/names.d.ts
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

### Manage slots and sets

See the [agent API](texture_sets/AGENT_GUIDE.md#manage-groups-in-the-open-scene) for complete examples. Use `ts.create_slot("brass")` and `ts.assign_slot("brass", [handle])` for geometry. Use `ts.create_set("props")` and `ts.add_receivers("props", ["brass"])` for maps.

### Bind runtime materials

The bundled [runtime.mjs](texture_sets/runtime.mjs) helper accepts GLTFLoader output and Three.js materials, including TSL node materials. Load external maps relative to the manifest and use their UV channels. Reuse textures where possible. Resolve each variant against the original GLB object name before using the base slot.

```js
const { maps, channel } = textureSet(manifest, "props")
const color = await loader.loadAsync(new URL(maps.color, manifestURL).href)
color.flipY = false
color.channel = channel
color.colorSpace = THREE.SRGBColorSpace
bindMaterials(gltf, manifest, {
  brass: makeBrass(color),
  paint: makePaint(color),
  "paint/Door": makePaint(color, { tint: "#f1ac64" })
})
```

### Custom data maps

```python
mask = ts.add_map("props", "interaction-mask", size=512)
wind = ts.add_map("props", "wind", size=1024, float_buffer=True)
tint = ts.add_map("props", "tint", size=512, color_space="sRGB")
```

All new maps default to byte PNG and Non-Color, including maps named `color`. Choose a Blender color space with `color_space` and use `float_buffer=True` for floating-point OpenEXR. Fill or bake the image, then pack it before exporting. The consuming shader defines the channels and units.

## Native baking with Python or MCP

Start by inspecting the current scene. The extension exposes Blender objects directly, so an agent can follow material links, examine shaders, inspect UVs and check the current lighting setup. These helpers work on the open scene, including unsaved changes. No preset is required.

```python
import bpy
import sys

# Resolve the enabled extension even when its repository name varies.
texture_sets = sys.modules[bpy.types.TS_PT_sets.__module__]
for row in texture_sets.bindings():
    print(row.object.name, row.slot, row.source, row.material, row.image,
          row.uv_layer, row.image and row.image.ts_exclude)
```

Each row describes a data-linked source slot on a mapped mesh and a direct Image Texture node on its baked material. The inventory includes unused slots and **Keep existing** images. Missing mappings and indirect UV connections appear as `None`. Inspect `row.node` and `row.node.id_data` for custom graphs. For a custom workflow such as baking to vertex colors, use this inventory alone and run Blender normally.

For an image bake, `prepare` temporarily activates target nodes on the original shaders, directs unrelated slots to a scratch image and selects the receivers that share the atlas. It honors the image’s exclusion collection and suspends baked preview. Pass the resolved UV layer to Blender. Choose your own engine, passes, shading, samples and bake options.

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
2. Under **JOYCO → Bake presets**, choose the pass per image. **Base color** reads the Base Color input of a Principled BSDF connected to the material output, including metallic surfaces. **Diffuse light** uses direct and indirect diffuse illumination without albedo. Other choices include diffuse color, combined, tangent normals, roughness, emission and AO.
3. Set samples and bake margin in Blender. Use **Bake** for one image, **Bake Set** for all enabled images on that material, or **Run All Bake Presets** for every enabled map on mapped meshes. Shared images run once. Keep all receiving meshes selectable and renderable. The batch takes one temporary snapshot of the open scene, including unsaved edits to the frame, lights, materials and internal scripts. It never overwrites your working file.
4. Inspect with **Enable Baked Preview**. Undo to reject the result or save to keep it. Pack or save any painted edits before rebaking.

**Movable props.** Use Blender’s ray visibility controls or your baking tool to control shadows. For a map-specific exception in a Texture Sets bake, put the headphones in a collection and choose it in **Exclude** on the desk lightmap. Bake the desk and headphones. The desk gets no permanent headphone shadow. The headphones receive light on their own map. If both use the same map, both are baked together with the excluded prop's secondary ray visibility disabled. Excluding a receiver also disables its own shadowing. Lights and occluders can contribute without being exported.

**Shared atlases.** All meshes whose set points to the same image participate, even across different set materials. All references must agree on the bake UV. Other material slots use temporary scratch targets. A partial rebake of one object on a shared sheet would erase the other islands, so membership comes from the material links rather than the viewport selection.

Each pass runs in a fresh background Blender copy. The interface waits for completion. Only after all passes succeed does the add-on swap in new packed images. The original files stay on disk. Float, light and combined results use EXR. Other results use PNG. The old files are never overwritten automatically. Leave custom channel packs and encoded game lightmaps on **Keep existing** unless you have a separate conversion step.

### Custom scripts stored in the blend

1. In Blender's Text Editor, create an internal Text block defining `def bake(context):`. Leave **Register** off. See the [distance map example and Python API](texture_sets/AGENT_GUIDE.md#save-and-replay-a-custom-image-procedure).
2. On a destination image in **JOYCO → Bake presets**, choose **Custom script** and select the Text. **Open Script** shows it in the Text Editor. Save the blend to keep the Text and its assignment across sessions.
3. Choose **Run Script**, **Bake Set** or **Run All Bake Presets**. Review every script listed before approving. The extension never runs these scripts on file open. **Only run trusted code.** The temporary Blender process has access to your files and can run commands on your computer.
4. Inspect the packed result and save to keep it. The script stays attached to the replacement image. Several images can share one Text. A shared destination runs once per batch.

Scripts write to a fresh `context.image` using Python, NumPy or Blender's baker. Use **Non-Color** for data and **Channel Packed** for independent RGBA values. Choose float images for values outside 0–1. A failed batch leaves the original map links in place. Files or other resources modified directly by a script are outside this rollback.

### Transfer existing bakes

For an existing set of baked image textures, choose **Transfer base color**, **Transfer normals** or **Transfer roughness + metal**. These methods copy full texture tiles, including pixels outside the mesh islands. Use Cycles when lighting, procedural shaders or the UV layout have changed in a way that requires shading the surface again.

- The source material must use a Principled BSDF connected to Surface. Connect the source images directly, through a tangent Normal Map for normals or through RGB Separate Color for packed scalar channels. Input coordinates can use a UV Map, the active render UVs or an identity Mapping node.
- The destination UVs must scale and offset the source UVs into integer pixel rectangles. Use positive scales, no rotation or wrapping. The scene bake margin extends the edge pixels on all four sides. Leave that space free around each tile. A shared source tile can be used by multiple meshes.
- The transfer filters the encoded RGB values with Lanczos-3, normalizes resized normals, and writes white, roughness and metallic into R, G and B respectively. Outputs are 8-bit RGB PNGs. Source images must be opaque, file-backed (packed is fine), and either byte images or 16-bit PNGs. Use **Keep existing** for cutouts and custom channel encodings.
- Set `image.ts_pass` to `TRANSFER_COLOR`, `TRANSFER_NORMAL` or `TRANSFER_MR` to configure this from Python. For example, a 2048² atlas with 1024² tiles and 8 px margins uses 1008² interiors. The lower left tile maps each source UV component to `(8 + 1008 * uv) / 2048`. Use **Bake Set**.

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
prop.data.materials[0].ts_set = bpy.data.materials["TS.brass"]
light = bpy.data.images["desk_light.exr"]
light.ts_pass = 'LIGHT'
light.ts_exclude = bpy.data.collections["Movable"]
```

Run one of these operators. Requests containing custom scripts require explicit approval with `allow_scripts=True` after reviewing all selected scripts. Preview before saving the resulting images.

```python
bpy.ops.texture_sets.bake(image_name="desk_light.exr")
# Or bake all configured maps on a set
bpy.ops.texture_sets.bake(material_name="TX.props")
# Or rebuild every configured set from the open scene
bpy.ops.texture_sets.bake(all_sets=True)
```

## Development

From the repository root, run these commands with Blender on PATH.

```sh
node scripts/blender-addons.mjs validate
node scripts/blender-addons.mjs build texture-sets
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_export.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_gltf.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_manifest.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_native.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_manage.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_custom.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_bake.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_transfer.py
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_atlas.py
```

The tests check failed exports and bakes, light exclusion, shared UV atlases, preview restoration and packed images after reopening.

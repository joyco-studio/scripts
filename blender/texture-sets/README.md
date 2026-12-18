# Texture Sets

Install the ZIP with **Preferences → Add-ons → Install from Disk**. Open the **Texture Sets** tab in the 3D View sidebar.

1. Check **Include in GLB** on every exported object, including cameras, armatures and empty pose markers. Alt-click the checkbox for the selected objects. Keep their collections selectable in the active view layer.
2. Keep the artist UVs. Create **Bake0** for the atlas and optionally **Bake1** for lighting or a second state, in that order. Bake with your normal Blender tools. Pack the finished images in the file.
3. Create a normal Blender material for each set. For example, **TS.brass** exports as **brass**. Connect the baked images through named UV Map nodes. Its viewport color, metallic and roughness define the flat GLB material. Enable **Export 16-bit Bake0 UVs** to halve the storage used by Bake0 coordinates in the GLB. Both U and V must stay within 0–1 or export fails. Leave it off for tiling outside that range or to retain 32-bit float precision.
4. On each original material, choose its baked material in the sidebar. This mapping applies everywhere the source material is shared. Make an independent copy of a source material for faces that use a different set.
5. **Toggle Baked Preview** uses object slots to display the baked material. Material Preview shows the node graph. Solid shading with Material color shows the GLB colors. Toggle back before editing slots or source shaders. This requires data-linked source slots.
6. Save the artist file, then use **File → Export → Texture Sets (.glb)**. **Export Packed Maps (.zip)** collects direct Image Texture nodes from the baked materials. Image filenames must be unique. Repack edited images first.

Export reads the saved file. A background Blender process works on a temporary sibling copy so relative paths still resolve. The UI waits for it to finish. The add-on replaces the chosen GLB only after it checks the output. It never saves the artist file. A headless export reads the disk version even if there are changes in memory.

The add-on does not unwrap, bake, generate mobile variants or reproduce runtime shaders. The GLB export applies modifiers, includes cameras, custom attributes, skins and sampled animation, and omits morph targets. Use the normal exporter for assets needing other settings.

## Development

From the repository root, run these commands with Blender on PATH.

```sh
node scripts/blender-addons.mjs validate
node scripts/blender-addons.mjs build texture-sets
blender -b --factory-startup --python-exit-code 1 -P blender/texture-sets/test_export.py
```

The test deliberately fails one export and checks that both the input and previous output survive.

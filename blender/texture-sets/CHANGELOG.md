# texture-sets

## 0.6.0

### Minor Changes

- 49ab496: Rename the extension JOYCO Color Codes & Texture Sets. Manage GLB slots and texture sets independently in the sidebar and Python. Use Blender-only bake receivers, named maps, previews and repeatable bake scripts. Generate TypeScript names from validated manifests and bind runtime materials in code.

  Trace source materials and their bake links in the sidebar. GLB color codes use unlit placeholders and Bake0 precision is available at export. Native GLB exports are texture-free while the extension is enabled. Existing combined materials migrate when unambiguous. Previous object inclusion and contribution flags are ignored. The map ZIP always includes a standalone manifest. Bake presets now snapshot unsaved edits without overwriting the working file.

## 0.5.0

### Minor Changes

- a12beaa: Export a JOYCO v1 manifest with a texture-free GLB and packed maps in one ZIP. GLBs also carry the saved blend hash for build validation.

## 0.4.0

### Minor Changes

- a33b44b: Assign a Blender Text script to an image and run it on its own or as part of a texture set. Review and approve embedded Python before each run. The packed result retains the script for later bakes.

## 0.3.0

### Minor Changes

- 23ef65d: Bake directly into texture set atlases with Cycles. Movable objects can receive lighting without leaving permanent shadows. Preview the packed results before saving.

  Transfer existing base color, normal and roughness/metallic images into padded atlas tiles using the UV layout stored in the artist file.

  Rebuild all configured sets in one operation. Store atlas regions, source images and light reprojection settings in the blend.

  Expose texture set mappings and optional image target preparation for native Blender Python bakes.

## 0.2.0

### Minor Changes

- b227bd3: Preview baked texture sets in Blender and export color-coded GLBs from isolated copies of the artist scene.

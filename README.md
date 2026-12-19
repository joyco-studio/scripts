# Scripts

A collection of utility scripts organized by usage pattern.

Note: the legacy `public/` HTTP-linkable scripts are deprecated and removed. Use the pnpx CLI in `cli` instead.

## 📁 Repository Structure

| Folder | Description | Usage |
|--------|-------------|-------|
| [`/cli`](./cli/) | Joyco scripts CLI | Run via pnpx |
| [`/raycast`](./raycast/) | macOS workflow automation | Copy-paste into Raycast |
| [`/blender`](./blender/) | 3D export plugins | Install as Blender add-ons |

---

## Quick Links

### [`/cli`](./cli/) — pnpx CLI

Bundled CLI for Joyco utility scripts.

- **`joyco-scripts`** — Run scripts via `pnpx @joycostudio/scripts`

→ [View documentation](./cli/)

---

### [`/raycast`](./raycast/) — Raycast Scripts

Copy-paste scripts for [Raycast](https://raycast.com/) workflow integration.

- **`get-ip.sh`** 🌍 — Copy local IP to clipboard
- **`killport.sh`** 💀 — Kill process on a port
- **`gpu-trace.sh`** 🎞️ — Record a startup Chrome trace with GPU categories, open it in Perfetto, and summarize it for AI agents

→ [View documentation](./raycast/)

---

### [`/blender`](./blender/) — Blender Add-ons

Custom plugins for exporting Blender data to web-friendly formats.

- **`bezier-exporter`** — Export Bezier curves to JSON for Three.js
- **`compare-merge`** — Diff two versions of a .blend, preview old/new versions safely and merge picked changes
- **`texel-coverage`** — Size textures, UVs and culling from the cameras that see them
- **[JOYCO Color Codes & Texture Sets](./blender/texture-sets/)** — [Download the editable Blender playground](https://joyco-studio.github.io/scripts/playgrounds/Tractor-Beam.blend)

Get updates inside Blender 4.2+ by adding the extensions repository `https://joyco-studio.github.io/scripts/index.json` ([how](./blender/#install-and-get-updates)).

→ [View documentation](./blender/)

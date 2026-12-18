import assert from "node:assert/strict"
import { bindMaterials, textureSet } from "./texture_sets/runtime.mjs"

const stamp = { schema: "joyco.texture-sets", version: 1, blendHash: "abcdef123456" }
const manifest = {
  schema: stamp.schema, version: stamp.version, source: { blendHash: stamp.blendHash },
  slots: { brass: { objects: ["Lamp 01", "Handle"] }, glow: { objects: ["Lamp 01"] } },
  sets: { props: { uv: "Bake0", maps: { color: "atlas.png" } }, light: { uv: "Bake1", maps: {} } }
}
const lamp = { name: "Lamp_01" }
const bulb = { isMesh: true, parent: lamp, material: [{ name: "brass" }, { name: "glow" }] }
const handle = { isMesh: true, material: { name: "brass" } }
const gltf = {
  scene: { traverse: fn => [lamp, bulb, handle].forEach(fn) },
  parser: {
    associations: new Map([[lamp, {nodes: 0}], [handle, {nodes: 1}]]),
    json: { asset: { extras: { joyco: stamp } }, nodes: [{name:"Lamp 01"},{name:"Handle"}],
            materials: [{name:"brass"}, {name:"glow"}] }
  }
}
const registry = { brass: {isMaterial:true}, glow: {isMaterial:true}, "brass/Lamp 01": {isMaterial:true} }
assert.equal(textureSet(manifest, "light").channel, 1)
assert.throws(() => textureSet(manifest, "missing"))
assert.throws(() => bindMaterials(gltf, manifest, {...registry, "brass/typo": registry.brass}))
assert.throws(() => bindMaterials(gltf, manifest, { brass: registry.brass }))
gltf.parser.json.images = [{}]
assert.throws(() => bindMaterials(gltf, manifest, registry))
delete gltf.parser.json.images
bindMaterials(gltf, manifest, registry)
assert.equal(handle.material, registry.brass)
assert.equal(bulb.material[0], registry["brass/Lamp 01"])
assert.equal(bulb.material[1], registry.glow)

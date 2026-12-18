// Framework-independent contract for Three.js GLTFLoader, including TSL materials.
// The application supplies material instances and chooses their texture sets.
export function textureSet(manifest, name) {
  if (!Object.hasOwn(manifest.sets, name)) throw Error("Unknown texture set: " + name)
  const { maps, uv } = manifest.sets[name]
  if (!["Bake0", "Bake1"].includes(uv)) throw Error("Invalid UV for " + name)
  return { maps, channel: uv === "Bake0" ? 0 : 1 }
}

export function bindMaterials(gltf, manifest, registry) {
  const { json, associations } = gltf.parser
  const stamp = json.asset.extras?.joyco
  if (manifest.schema !== "joyco.texture-sets" || manifest.version !== 1 ||
      !stamp || stamp.schema !== manifest.schema || stamp.version !== manifest.version ||
      !manifest.source?.blendHash || stamp.blendHash !== manifest.source.blendHash) {
    throw Error("Check the manifest version and GLB source hash")
  }
  if (json.images?.length || json.textures?.length) throw Error("Expected a texture-free GLB")
  const slots = manifest.slots
  const names = new Set(json.materials.map(m => m.name))
  if (names.size !== json.materials.length || names.size !== Object.keys(slots).length) {
    throw Error("GLB and manifest slots differ")
  }
  for (const name of names) {
    if (!Object.hasOwn(slots, name) || !Object.hasOwn(registry, name)) {
      throw Error("Missing material slot: " + name)
    }
  }
  for (const key of Object.keys(registry)) {
    const slash = key.indexOf("/")
    const slot = slash < 0 ? key : key.slice(0, slash)
    if (!names.has(slot) || (slash >= 0 && !slots[slot].objects.includes(key.slice(slash + 1)))) {
      throw Error("Unknown slot or object variant: " + key)
    }
  }
  // GLTFLoader sanitizes object names and may create a Group for multi-primitive nodes.
  const changes = []
  gltf.scene.traverse(mesh => {
    if (!mesh.isMesh) return
    let parent = mesh
    while (parent && associations.get(parent)?.nodes == null) parent = parent.parent
    const object = parent && json.nodes[associations.get(parent).nodes].name
    function resolve(placeholder) {
      const slot = placeholder.name
      if (!names.has(slot) || !slots[slot].objects.includes(object)) {
        throw Error("Unknown GLB assignment: " + slot + "/" + object)
      }
      const variant = slot + "/" + object
      const key = Object.hasOwn(registry, variant) ? variant : slot
      const material = registry[key]
      if (!material?.isMaterial) throw Error("Missing runtime material: " + key)
      return material
    }
    changes.push([mesh, Array.isArray(mesh.material) ? mesh.material.map(resolve) : resolve(mesh.material)])
  })
  for (const [mesh, material] of changes) mesh.material = material
}

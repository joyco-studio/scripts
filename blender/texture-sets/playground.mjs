// Node 20+. Pull and check are public. Push uses a temporary JOYCO MCP upload URL.
import { readFile, mkdir, writeFile } from "node:fs/promises"
import { setTimeout as sleep } from "node:timers/promises"

const file = new URL("../../.context/Tractor-Beam.blend", import.meta.url)
const key = "blender/texture-sets/Tractor-Beam.blend"
const url = "https://r2.joyco.studio/" + key

function blend(bytes) {
  // Blender supports uncompressed, gzip and Zstandard files.
  if (bytes.length < 12 || !(bytes.toString("ascii", 0, 7) === "BLENDER" ||
      bytes.readUInt16LE(0) === 0x8b1f || bytes.readUInt32LE(0) === 0xfd2fb528)) {
    throw Error("Expected a Blender file")
  }
  return bytes
}

async function download() {
  const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(60000) })
  if (!response.ok) throw Error("CDN download failed (HTTP " + response.status + ")")
  return blend(Buffer.from(await response.arrayBuffer()))
}

async function upload(bytes) {
  if (!process.env.JOYCO_UPLOAD_URL) throw Error("Set JOYCO_UPLOAD_URL from JOYCO MCP create_upload")
  const ticket = new URL(process.env.JOYCO_UPLOAD_URL)
  const params = ticket.searchParams
  if (ticket.origin !== "https://workers.joyco.studio" || ticket.pathname !== "/storage/mpu" ||
      params.get("bucket") !== "cdn" || params.get("key") !== key || !params.get("token")) {
    throw Error("Expected a JOYCO upload ticket for cdn/" + key)
  }
  async function put(body, type) {
    const response = await fetch(ticket, {
      method: "PUT", body, redirect: "error", signal: AbortSignal.timeout(120000),
      headers: { "Content-Type": type },
    })
    if (!response.ok) throw Error("CDN upload failed (HTTP " + response.status + ")")
  }
  const partSize = 50 * 1024 * 1024
  for (let offset = 0; offset < bytes.length; offset += partSize) {
    params.set("part", String(offset / partSize + 1))
    await put(bytes.subarray(offset, offset + partSize), "application/octet-stream")
  }
  params.delete("part")
  await put(JSON.stringify({ size: bytes.length }), "application/json")
}

async function main(command) {
  if (command === "pull") {
    const bytes = await download()
    await mkdir(new URL(".", file), { recursive: true })
    await writeFile(file, bytes, { flag: "wx" })
    console.log("Restored", file.pathname)
    return
  }
  if (command !== "push" && command !== "check") throw Error("Use pull, push or check")
  const bytes = blend(await readFile(file))
  if (command === "push") await upload(bytes)
  for (let attempt = 0; ; attempt++) {
    try {
      if (!bytes.equals(await download())) throw Error("Local and CDN playgrounds differ")
      break
    } catch (error) {
      if (command !== "push" || attempt >= 24) throw error
      await sleep(5000)
    }
  }
  console.log("Verified", bytes.length, "bytes at", url)
}

main(process.argv[2]).catch(error => {
  console.error(error.code === "EEXIST" ? "Refusing to replace an existing playground. Move it aside first." : error.message)
  process.exitCode = 1
})

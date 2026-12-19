// Run with Node 20+. The public playground lives alongside the Blender extensions.
import { execFileSync } from "node:child_process"
import { createHash } from "node:crypto"
import { readFile, mkdir, writeFile } from "node:fs/promises"
import { setTimeout as sleep } from "node:timers/promises"

const file = new URL("../../.context/Tractor-Beam.blend", import.meta.url)
const key = "playgrounds/Tractor-Beam.blend"
const url = "https://joyco-studio.github.io/scripts/" + key
const repo = "repos/joyco-studio/scripts"

function blend(bytes) {
  // Blender supports uncompressed, gzip and Zstandard files.
  if (bytes.length < 12 || !(bytes.toString("ascii", 0, 7) === "BLENDER" ||
      bytes.readUInt16LE(0) === 0x8b1f || bytes.readUInt32LE(0) === 0xfd2fb528)) {
    throw Error("Expected a Blender file")
  }
  return bytes
}

async function download() {
  // Bypass stale edge copies immediately following a Pages deployment.
  const response = await fetch(url + "?v=" + Date.now(), { signal: AbortSignal.timeout(60000) })
  if (!response.ok) throw Error("CDN download failed (HTTP " + response.status + ")")
  return blend(Buffer.from(await response.arrayBuffer()))
}

function api(endpoint, data) {
  const args = ["api", "--hostname", "github.com", repo + endpoint]
  if (data) args.push("--method", "PUT", "--input", "-")
  return JSON.parse(execFileSync("gh", args, {
    encoding: "utf8", input: data && JSON.stringify(data),
  }))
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
  if (command === "push") {
    const branch = "gh-pages"
    const { tree, truncated } = api("/git/trees/" + branch + "?recursive=1")
    if (truncated) throw Error("Incomplete Pages tree")
    const sha = tree.find(item => item.path === key)?.sha
    const local = createHash("sha1").update("blob " + bytes.length + "\0").update(bytes).digest("hex")
    if (sha !== local) {
      api("/contents/" + key, {
        branch, sha, message: "Refresh the JOYCO Blender playground",
        content: bytes.toString("base64"),
      })
    }
  }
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

// Read one named member of the hash-checked solid RAR in memory.
const fs = require("node:fs")
const unrar = require(require.resolve("node-unrar-js", {paths: [process.cwd(), __dirname]}))

async function main() {
  const [path, member] = process.argv.slice(2)
  const bytes = fs.readFileSync(path)
  const data = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length)
  const extractor = await unrar.createExtractorFromData({data})
  const entries = [...extractor.extract().files].filter(x => x.fileHeader.name === member)
  if (entries.length !== 1 || !entries[0].extraction) throw new Error("Missing RAR member")
  process.stdout.write(entries[0].extraction)
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})

// Packs functions with the tool of Netlify. tools/pack_functions.py starts this in its sandbox and gives one argument,
// JSON: the names, their sources, the version of Node at Netlify, the directory for the packages, the file for the report
// and the names of the fields that the tool gives for a function without anything special.
import {writeFile} from "node:fs/promises"
import {zipFunction} from "@netlify/zip-it-and-ship-it"

const {sources, nodeVersion, output, report, result} = JSON.parse(process.argv[2])
const found = {}
for (const [name, source] of Object.entries(sources)) {
  // Only these fields: the others have paths of this computer. The tool leaves the last two out when they are empty.
  const {config, runtimeVersion, invocationMode, priority, buildData, nativeNodeModules, eventSubscriptions, ...others} =
    await zipFunction(source, output, {basePath: process.cwd(), config: {"*": {nodeVersion}}})
  found[name] = {
    config, runtimeVersion, invocationMode, priority, buildData,
    native: Object.keys(Object(nativeNodeModules)), events: Object.values(Object(eventSubscriptions)),
    unknown: Object.keys(others).filter(field => !result.includes(field)),
  }
}
await writeFile(report, JSON.stringify(found))

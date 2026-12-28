// Packs functions with the tool of Netlify. tools/pack_functions.py starts this in its sandbox and gives one argument,
// JSON: the names, their sources, the version of Node at Netlify, the directory for the packages and the file for the report.
import {writeFile} from "node:fs/promises"
import {zipFunction} from "@netlify/zip-it-and-ship-it"

const {sources, nodeVersion, output, report} = JSON.parse(process.argv[2])
const found = {}
for (const [name, source] of Object.entries(sources)) {
  // Only these fields: the others have paths of this computer.
  const {config, runtimeVersion, invocationMode, priority, buildData, nativeNodeModules, eventSubscriptions} =
    await zipFunction(source, output, {basePath: process.cwd(), config: {"*": {nodeVersion}}})
  found[name] = {config, runtimeVersion, invocationMode, priority, buildData, native: nativeNodeModules, events: eventSubscriptions}
}
await writeFile(report, JSON.stringify(found))

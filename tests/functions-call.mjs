// Calls the handler of an unpacked function package as the platform does.
// Arguments: directory of the package, requests as JSON, file for the result. Everything that the package itself writes
// goes to the standard output, so the caller sees it.
import {writeFileSync} from "node:fs"
import net from "node:net"
import {join, resolve} from "node:path"
import {Writable} from "node:stream"

const [directory, requests, result] = process.argv.slice(2)
const connections = [], answers = []
const connect = net.Socket.prototype.connect
net.Socket.prototype.connect = function (...args) {
  const [to] = Array.isArray(args[0]) ? args[0] : args
  connections.push(`${to.host ?? to.path}:${to.port ?? ""}`)
  return connect.apply(this, args)
}
globalThis.awslambda = {
  streamifyResponse: handler => handler,
  HttpResponseStream: {from: (stream, meta) => Object.assign(stream, {meta})},
}
for (const file of ["___netlify-telemetry.mjs", "___netlify-entry-point.mjs"]) await import(resolve(directory, file))
const {handler} = await import(resolve(directory, "___netlify-entry-point.mjs"))
for (const {method, url, headers} of JSON.parse(requests)) {
  const parts = []
  const stream = new Writable({write(chunk, _encoding, done) { parts.push(Buffer.from(chunk)); done() }})
  const event = {headers, httpMethod: method, rawUrl: url, flags: {}, invocationMetadata: {}, isBase64Encoded: false}
  await handler(event, stream, {awsRequestId: "test", getRemainingTimeInMillis: () => 1000})
  answers.push({status: stream.meta.statusCode, headers: stream.meta.multiValueHeaders, body: Buffer.concat(parts).toString()})
}
process.on("exit", () => writeFileSync(join(result), JSON.stringify({answers, connections})))

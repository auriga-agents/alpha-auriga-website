import {base64url, encode, isSigned} from "./bytes.ts"
import {daysOf, isDay, isLast} from "./names.ts"
import {keepPermit, numberOf} from "./permit.ts"
import {answer, type Settings} from "./settings.ts"
import type {Store} from "./store.ts"

const digest = async (text: string) => base64url(new Uint8Array(await crypto.subtle.digest("SHA-256", encode(text))))

/**
 * The way for the own computer: list, read and delete entries, and bring a new permit. Each request is signed over
 * method, path, time and the digest of its content, four lines. Everything here can be repeated without harm, so a
 * request that somebody has recorded gives nothing new.
 */
export const serveCollector = (settings: Settings, store: Store, clock: () => Date) => {
  const {collector, names, replies} = settings
  const say = (name: keyof typeof collector.replies, more?: object) => answer(settings, collector.replies[name], more)

  const isOwn = async (request: Request, path: string, content: string) => {
    const time = request.headers.get(collector.timeHeader), signature = request.headers.get(collector.signatureHeader)
    if (!time || !signature || !(Math.abs(clock().getTime() - Date.parse(time)) <= settings.signatureSeconds * 1000)) return false
    return isSigned(settings.signatureKey, [request.method, path, time, await digest(content)].join("\n"), signature)
  }

  const list = async () => {
    const {days, unknown} = await daysOf(settings, store)
    // The collector compares the oldest days with the limits and raises an alarm.
    const oldest = Object.fromEntries(Object.entries(days).map(([kind, [first]]) => [kind, first || null]))
    const entries: string[] = []
    let strange = 0
    // After a flood there can be more than one answer may hold. So the oldest days come first, and when the number is
    // reached, nothing more is read: there can be others, and unknown counts only the days that were read.
    for (const day of days.entry) {
      for await (const page of store.pages(`${names.entry}/${day}/`)) {
        for (const name of page.map(key => key.slice(names.entry.length + 1))) {
          if (isLast(name.slice(day.length + 1))) entries.push(name)
          else strange++
          if (entries.length === collector.listMost) return say("found", {entries, more: true, oldest, unknown: unknown + strange})
        }
      }
    }
    return say("found", {entries, more: false, oldest, unknown: unknown + strange})
  }

  const serve = async (method: string, path: string, content: string) => {
    if (path === collector.entriesPath && method === "GET") return list()
    if (path === collector.permitPath && method === "PUT") {
      const kept = await keepPermit(settings, store, content), there = await store.get(names.permit)
      // Sent again although it is there: a success. So the own computer can send it until it hears that.
      return say(kept || there?.data === content ? "kept" : "old", {number: await numberOf(settings, there?.data)})
    }
    const [first, day, last, ...more] = path.split("/")
    if (first !== collector.entriesPath || !day || !last || more.length || !isDay(day) || !isLast(last)) return say("nothing")
    if (method !== "GET" && method !== "DELETE") return say("nothing")
    const key = `${names.entry}/${day}/${last}`, found = await store.get(key)
    if (method === "GET") return found ? say("found", {data: found.data}) : say("missing")
    // An entry is never overwritten, so nothing can come between this comparison and the deletion.
    if (found && await digest(found.data) !== content) return say("other")
    if (found) await store.delete(key)
    return say("gone")
  }

  return async (request: Request) => {
    try {
      const {pathname, search} = new URL(request.url), path = pathname + search
      const content = await request.text()
      if (encode(content).length > collector.most) return answer(settings, replies.size)
      if (!await isOwn(request, path, content)) return say("denied")
      return path.startsWith(`${settings.apiPath}/`) ? await serve(request.method, path.slice(settings.apiPath.length + 1), content) : say("nothing")
    } catch {
      return answer(settings, replies.again)
    }
  }
}

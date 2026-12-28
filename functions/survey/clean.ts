import {daysOf, dueFrom, isLast, kinds} from "./names.ts"
import type {Settings} from "./settings.ts"
import type {Store} from "./store.ts"

/**
 * Deletes what has been kept long enough, also if the own computer is off: first the random value of a day, so that
 * nobody can calculate its codes any more, then its counters, and entries much later. It works in batches until nothing
 * is left or its time is over; the next run goes on. It never touches the permit or a name that it does not know.
 */
export const cleanUp = (settings: Settings, store: Store, clock: () => Date) => async () => {
  const start = clock().getTime()
  const inTime = () => clock().getTime() - start < settings.cleanSeconds * 1000
  const {days, unknown} = await daysOf(settings, store)
  const found = {deleted: 0, failed: 0, unknown, finished: true}
  const remove = async (keys: string[]) => {
    for (let i = 0; i < keys.length; i += settings.cleanBatch) {
      if (!inTime()) return false
      for (const {status} of await Promise.allSettled(keys.slice(i, i + settings.cleanBatch).map(key => store.delete(key)))) found[status === "fulfilled" ? "deleted" : "failed"]++
    }
    return true
  }
  for (const kind of kinds) {
    for (const day of days[kind].filter(day => dueFrom(settings, kind, day) <= start)) {
      const key = `${settings.names[kind]}/${day}`
      if (kind === "random") {
        await remove([key])
        continue
      }
      for await (const page of store.pages(`${key}/`)) {
        const known = page.filter(name => isLast(name.slice(key.length + 1)))
        found.unknown += page.length - known.length
        if (!await remove(known)) return {...found, finished: false}
      }
    }
  }
  return {...found, finished: found.failed === 0}
}

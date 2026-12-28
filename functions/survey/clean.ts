import {daysOf, dueFrom, isLast, kinds} from "./names.ts"
import type {Settings} from "./settings.ts"
import type {Store} from "./store.ts"

/**
 * Deletes what has been kept long enough, also if the own computer is off: first the random value of a day, so that
 * nobody can calculate its codes any more, then its counters, and entries much later. It works in batches until nothing
 * is left or its time is over; the next run goes on. It never touches the permit or a name that it does not know.
 * passed gives milliseconds from any beginning and only counts on: a clock can be set while this runs.
 */
export const cleanUp = (settings: Settings, store: Store, clock: () => Date, passed: () => number) => async () => {
  const now = clock().getTime(), start = passed()
  const inTime = () => passed() - start < settings.cleanSeconds * 1000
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
    for (const day of days[kind].filter(day => dueFrom(settings, kind, day) <= now)) {
      const key = `${settings.names[kind]}/${day}`
      if (kind === "random") {
        if (!await remove([key])) return {...found, finished: false}
        continue
      }
      for await (const page of store.pages(`${key}/`)) {
        if (!inTime()) return {...found, finished: false}  // also if a page has nothing to delete
        const known = page.filter(name => isLast(name.slice(key.length + 1)))
        found.unknown += page.length - known.length
        if (!await remove(known)) return {...found, finished: false}
      }
    }
  }
  return {...found, finished: found.failed === 0}
}

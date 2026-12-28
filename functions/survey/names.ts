import type {Settings} from "./settings.ts"
import type {Store} from "./store.ts"

/** The kinds of names with a day, in the order in which they are deleted. A random value is a key, the others are directories. */
export const kinds = ["random", "network", "total", "entry"] as const
type Kind = typeof kinds[number]

/** The start of a day, or NaN if the text is none. */
const startOf = (day: string) => {
  const start = new Date(`${day}T00:00:00Z`)
  return !isNaN(start.getTime()) && start.toISOString().startsWith(`${day}T`) ? start.getTime() : NaN
}

/** Whether the last part of a key can be one of ours. */
export const isLast = (name: string) => /^[0-9a-f]+$/.test(name)
export const isDay = (day: string) => !isNaN(startOf(day))

/** From when on a name of this day has to go. Both limits count from the start of the day. */
export const dueFrom = (settings: Settings, kind: Kind, day: string) => {
  const due = new Date(startOf(day))
  if (kind === "entry") due.setUTCDate(due.getUTCDate() + settings.cleanEntryDays)
  else due.setUTCHours(due.getUTCHours() + settings.cleanCounterHours)
  return due.getTime()
}

/** The days of each kind in the storage, the oldest first, and how many names there have an unknown form. */
export const daysOf = async (settings: Settings, store: Store) => {
  const {names} = settings
  const days: Record<Kind, string[]> = {random: [], network: [], total: [], entry: []}
  const top = await store.level("")
  let unknown = top.keys.filter(key => key !== names.permit).length + top.directories.filter(name => !kinds.some(kind => names[kind] === name)).length
  for (const kind of kinds) {
    const {keys, directories} = await store.level(`${names[kind]}/`)
    const [right, wrong] = kind === "random" ? [keys, directories] : [directories, keys]
    days[kind] = right.map(key => key.slice(names[kind].length + 1)).filter(isDay).sort()
    unknown += wrong.length + right.length - days[kind].length
  }
  return {days, unknown}
}

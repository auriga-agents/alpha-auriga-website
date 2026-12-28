import {isSigned} from "./bytes.ts"
import type {Settings} from "./settings.ts"
import {unchanged, type Store} from "./store.ts"

type Permit = {number: number, open: boolean, until: string}

/** A permit that the own computer has signed for this survey and key, or nothing. */
const read = async (settings: Settings, data: string): Promise<Permit | undefined> => {
  try {
    const {text, signature} = JSON.parse(data)
    if (!await isSigned(settings.signatureKey, text, signature)) return undefined
    const permit = JSON.parse(text)
    const fits = permit.kind === settings.names.permit && permit.survey === settings.survey && permit.key === settings.keyId
    return fits && Number.isSafeInteger(permit.number) && typeof permit.open === "boolean" ? permit : undefined
  } catch {
    return undefined
  }
}

/** Whether this is the order of the own computer to close. */
export const isClosing = async (settings: Settings, data: string) => (await read(settings, data))?.open === false

/** The number of a permit, or null if it is none. */
export const numberOf = async (settings: Settings, data: string | undefined) => {
  const permit = data && await read(settings, data)
  return permit ? permit.number : null
}

/** Whether entries are taken now. Without days in the settings the survey is closed. */
export const stateOf = async (settings: Settings, store: Store, now: Date) => {
  const time = now.getTime()
  if (!(Date.parse(settings.opens) <= time && time < Date.parse(settings.closes))) return "closed"
  const found = await store.get(settings.names.permit)
  const permit = found && await read(settings, found.data)
  if (!permit) return "paused"
  if (!permit.open) return "closed"
  // No permit is made for longer than permitMinutes. So with a slow clock here an old one is not good for ever.
  const end = Date.parse(permit.until), start = new Date(end)
  start.setUTCMinutes(start.getUTCMinutes() - settings.permitMinutes, start.getUTCSeconds() - settings.signatureSeconds)
  return start.getTime() <= time && time < end ? "open" : "paused"
}

/**
 * Keeps a new permit, or the order to close, only if its number is higher than the kept one. The time does not count.
 * The same one again is a success, so the own computer can send it until it hears that. "busy": others were faster each
 * time, and it has to come again.
 */
export const keepPermit = async (settings: Settings, store: Store, data: string) => {
  const permit = await read(settings, data)
  if (!permit) return "old"
  for (let tries = 0; tries < settings.counterTries; tries++) {
    const found = await store.get(settings.names.permit)
    if (found?.data === data) return "kept"
    const kept = found && await read(settings, found.data)
    if (kept && kept.number >= permit.number) return "old"
    if ((await store.set(settings.names.permit, data, unchanged(found))).modified) return "kept"
  }
  return "busy"
}

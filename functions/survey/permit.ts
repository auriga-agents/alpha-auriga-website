import {encode, fromBase64url} from "./bytes.ts"
import type {Settings} from "./settings.ts"
import {unchanged, type Store} from "./store.ts"

type Permit = {number: number, open: boolean, until: string}

/** A permit that the own computer has signed for this survey and key, or nothing. */
const read = async (settings: Settings, data: string): Promise<Permit | undefined> => {
  try {
    const {text, signature} = JSON.parse(data)
    const key = await crypto.subtle.importKey("raw", fromBase64url(settings.signatureKey)!, "Ed25519", false, ["verify"])
    if (!await crypto.subtle.verify("Ed25519", key, fromBase64url(signature)!, encode(text))) return undefined
    const permit = JSON.parse(text)
    const fits = permit.kind === settings.names.permit && permit.survey === settings.survey && permit.key === settings.keyId
    return fits && Number.isSafeInteger(permit.number) && typeof permit.open === "boolean" ? permit : undefined
  } catch {
    return undefined
  }
}

/** Whether entries are taken now. Without days in the settings the survey is closed. */
export const stateOf = async (settings: Settings, store: Store, now: Date) => {
  const time = now.getTime()
  if (!(Date.parse(settings.opens) <= time && time < Date.parse(settings.closes))) return "closed"
  const found = await store.get(settings.names.permit)
  const permit = found && await read(settings, found.data)
  if (!permit) return "paused"
  if (!permit.open) return "closed"
  return time < Date.parse(permit.until) ? "open" : "paused"
}

/** Keeps a new permit, or the order to close, only if its number is higher than the kept one. The time does not count. */
export const keepPermit = async (settings: Settings, store: Store, data: string) => {
  const permit = await read(settings, data)
  if (!permit) return false
  for (let tries = 0; tries < settings.counterTries; tries++) {
    const found = await store.get(settings.names.permit)
    const kept = found && await read(settings, found.data)
    if (kept && kept.number >= permit.number) return false
    if ((await store.set(settings.names.permit, data, unchanged(found))).modified) return true
  }
  return false  // others were faster each time; the own computer sends it again until it is there
}

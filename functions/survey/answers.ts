import {encode, firstBits, fromBase64url} from "./bytes.ts"
import {countMessage} from "./limits.ts"
import {stateOf} from "./permit.ts"
import type {Settings} from "./settings.ts"
import type {Store} from "./store.ts"

/** The message as it is stored, or the reason why it is none. */
const check = async (settings: Settings, request: Request) => {
  const sealedSigns = Math.ceil((settings.paddedBytes + settings.sealedMore) * 4 / 3)
  const most = sealedSigns + settings.messageMore
  if (Number(request.headers.get("content-length")) > most) return "size"
  const bytes = new Uint8Array(await request.arrayBuffer())
  if (bytes.length > most) return "size"
  // A page of somebody else cannot send this type without asking first, and the answer to that is no.
  if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== settings.messageType) return "form"
  let message
  try {
    message = Object(JSON.parse(new TextDecoder().decode(bytes)))
  } catch {
    return "form"
  }
  const {format, survey, key, sealed, ...others} = message
  if (format !== settings.format || survey !== settings.survey || key !== settings.keyId || typeof sealed !== "string" || Object.keys(others).length) return "form"
  if (sealed.length !== sealedSigns) return "size"
  return fromBase64url(sealed) ? {format, survey, key, sealed} : "form"
}

/**
 * Takes sealed entries: permit, size, form, limits, storage, and only then "arrived". It cannot read them, and it writes
 * no line into a log. The address counts only for the limit of its network and is not kept.
 */
export const takeAnswers = (settings: Settings, store: Store, clock: () => Date) => {
  const say = (name: keyof Settings["replies"], more?: Record<string, string>) => {
    const {status, body} = settings.replies[name]
    return Response.json(body, {status, headers: {...settings.replyHeaders, ...more}})
  }

  const take = async (request: Request, ip: string) => {
    const now = clock()
    const state = await stateOf(settings, store, now)
    if (state !== "open") return say(state)
    const message = await check(settings, request)
    if (typeof message === "string") return say(message)
    const [day] = now.toISOString().split("T")
    // The name comes from the sealed bytes, which are random. So the same message, sent again, has the same name.
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", encode(message.sealed)))
    const name = `${settings.names.entry}/${day}/${firstBits(digest, settings.blobRandomBits)}`, data = JSON.stringify(message)
    const stored = async () => (await store.get(name))?.data === data
    if (await stored()) return say("arrived")
    const limit = await countMessage(settings, store, day, ip)
    if (limit === "network" || limit === "survey") {
      const tomorrow = new Date(day)
      tomorrow.setUTCDate(tomorrow.getUTCDate() + 1)
      return say(limit, {"retry-after": String(Math.ceil((tomorrow.getTime() - now.getTime()) / 1000))})
    }
    if (limit === "busy") return say("again")
    return (await store.set(name, data, {onlyIfNew: true})).modified || await stored() ? say("arrived") : say("again")
  }

  return async (request: Request, {ip}: {ip: string}) => {
    if (request.method !== settings.answersMethod) return say("method")
    try {
      return await take(request, ip)
    } catch {
      return say("again")  // nothing is certain here, and the same message can be sent again
    }
  }
}

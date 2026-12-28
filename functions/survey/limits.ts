import {base64url, encode, firstBits, fromBase64url} from "./bytes.ts"
import type {Settings} from "./settings.ts"
import {unchanged, type Store} from "./store.ts"

/** The bits of an address that stand for its network. An IPv4 address inside IPv6 counts as IPv4. */
const networkOf = (ip: string, ipv6Bits: number) => {
  const digits = (parts: string[], base: number, size: number) => parts.map(part => parseInt(part, base).toString(2).padStart(size, "0")).join("")
  if (/^(?:\d{1,3}\.){3}\d{1,3}$/.test(ip)) return digits(ip.split("."), 10, 8)
  // The reader of addresses knows every way to write IPv6 and gives one of them. It throws if it is none.
  const [before, after] = new URL(`http://[${ip}]`).hostname.slice(1, -1).split("::").map(half => half.split(":").filter(Boolean))
  const groups = after ? [...before, ...Array<string>(8 - before.length - after.length).fill("0"), ...after] : before
  const all = digits(groups, 16, 16)
  return /^0{80}1{16}/.test(all) ? all.slice(96) : `:${all.slice(0, ipv6Bits)}`
}

/** One more in a counter that several requests change at the same time. */
const count = async (settings: Settings, store: Store, key: string, most: number) => {
  for (let tries = 0; tries < settings.counterTries; tries++) {
    const found = await store.get(key), before = found ? Number(found.data) : 0
    if (!(before < most)) return "full"
    if ((await store.set(key, String(before + 1), unchanged(found))).modified) return "counted"
  }
  return "busy"
}

/** The random value of a day. Without it, nobody can tell which network a code stands for. */
const randomOf = async (settings: Settings, store: Store, day: string) => {
  const key = `${settings.names.random}/${day}`
  const first = await store.get(key)
  if (first) return first.data
  await store.set(key, base64url(crypto.getRandomValues(new Uint8Array(settings.randomBytes))), {onlyIfNew: true})
  return (await store.get(key))!.data  // that of the request that was first
}

const codeOf = async (settings: Settings, store: Store, day: string, ip: string) => {
  const network = networkOf(ip, settings.ipv6Bits)
  const key = await crypto.subtle.importKey("raw", fromBase64url(await randomOf(settings, store, day))!, {name: "HMAC", hash: "SHA-256"}, false, ["sign"])
  return firstBits(new Uint8Array(await crypto.subtle.sign("HMAC", key, encode(network))), settings.codeBits)
}

/**
 * Counts a message for its network and for the whole survey. Gives the limit that is reached, or "busy".
 * If the counters of the whole survey are busy, the message still counts for its network, also at each further try.
 */
export const countMessage = async (settings: Settings, store: Store, day: string, ip: string) => {
  const {names, dayLimit, dayTotal, totalParts} = settings
  const network = await count(settings, store, `${names.network}/${day}/${await codeOf(settings, store, day, ip)}`, dayLimit)
  if (network !== "counted") return network === "full" ? "network" : network
  const start = crypto.getRandomValues(new Uint32Array(1))[0]
  for (let i = 0; i < totalParts; i++) {
    const part = (start + i) % totalParts
    // The parts together have exactly dayTotal, also if it cannot be divided.
    const total = await count(settings, store, `${names.total}/${day}/${part}`, Math.floor((dayTotal + part) / totalParts))
    if (total !== "full") return total
  }
  return "survey"
}

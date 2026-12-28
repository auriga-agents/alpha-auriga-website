// Seals an entry of the survey on the device of the visitor and sends it. Only the own computer can open it.
// tools/seal_script.py puts this file, its libraries and the settings into one script. It is not in ts/, because the
// compiler of the website cannot do that and would write a second script of this name.

import {AEAD_AES_256_GCM, CipherSuite, KDF_HKDF_SHA256} from "hpke"
import {KEM_MLKEM768_X25519} from "@panva/hpke-noble"
import {base64url, encode, fromBase64url} from "../survey/bytes.ts"

/** What the page gets: one of its results, and for a limit the time of the next try. */
type Sent = {result: string, retryAt?: number | null}
type Reply = {status: number, body: Record<string, string>, page: string}
declare const SURVEY: Readonly<{
  survey: string, format: number, keyId: string, infoPrefix: string, sealingKey: string, paddedBytes: number,
  apiPath: string, answersPath: string, requestSeconds: number, replies: Record<string, Reply>,
  tooLong: string, unclear: string, unsealed: string
}>

const {survey, format, keyId} = SURVEY
// An answer that names something in its body comes before one of the same status that names nothing.
const replies = Object.values(SURVEY.replies).sort((a, b) => Object.keys(b.body).length - Object.keys(a.body).length)
const suite = new CipherSuite(KEM_MLKEM768_X25519, KDF_HKDF_SHA256, AEAD_AES_256_GCM)

const seal = async (text: Uint8Array) => {
  // Filled with spaces, so that the size says nothing about the answers.
  const filled = encode(" ".repeat(SURVEY.paddedBytes))
  filled.set(text)
  const info = encode([SURVEY.infoPrefix, survey, format, keyId].join("/"))
  const {encapsulatedSecret, ciphertext} = await suite.Seal(await suite.DeserializePublicKey(fromBase64url(SURVEY.sealingKey)!), filled, {info})
  const sealed = new Uint8Array(encapsulatedSecret.length + ciphertext.length)
  sealed.set(encapsulatedSecret)
  sealed.set(ciphertext, encapsulatedSecret.length)
  return JSON.stringify({format, survey, key: keyId, sealed: base64url(sealed)})
}

// One message for each entry: whoever sends again sends the same bytes. It is gone when the page forgets the entry.
const messages = new WeakMap<object, Promise<string>>()

const read = async (answer: Response): Promise<Sent> => {
  let body: Record<string, unknown> = {}
  try {
    body = Object(await answer.json())
  } catch { /* Netlify answers some requests itself, without a body. */ }
  const known = replies.find(reply =>
    reply.status === answer.status && Object.entries(reply.body).every(([name, value]) => body[name] === value))
  if (!known) return {result: SURVEY.unclear}
  const wait = answer.headers.get("retry-after")
  return {result: known.page, retryAt: /^\d+$/.test(String(wait)) && Number(wait) > 0 ? Date.now() + Number(wait) * 1000 : null}
}

export const send = async (entry: object): Promise<Sent> => {
  let message = messages.get(entry)
  if (!message) {
    const text = encode(JSON.stringify(entry))
    if (text.length > SURVEY.paddedBytes) return {result: SURVEY.tooLong}
    message = seal(text)
    messages.set(entry, message)  // the promise, so that a second call at the same time does not seal again
  }
  let body
  try {
    body = await message
  } catch {
    messages.delete(entry)
    return {result: SURVEY.unsealed}
  }
  let timer, answer
  try {
    const controller = new AbortController()
    timer = setTimeout(() => controller.abort(), SURVEY.requestSeconds * 1000)
    answer = fetch(`${SURVEY.apiPath}/${SURVEY.answersPath}`, {
      method: "POST", headers: {"content-type": "application/json"}, body,
      credentials: "omit", referrerPolicy: "no-referrer", cache: "no-store", redirect: "error",
      signal: controller.signal,
    })
  } catch {
    clearTimeout(timer)
    return {result: SURVEY.unsealed}  // This browser cannot do it: nothing has gone out.
  }
  try {
    return await read(await answer)
  } catch {
    return {result: SURVEY.unclear}
  } finally {
    clearTimeout(timer)
  }
}

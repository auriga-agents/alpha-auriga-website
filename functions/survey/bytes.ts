export const encode = (text: string) => new TextEncoder().encode(text)
// Sign by sign: a call with all bytes as its arguments fails if there are many.
export const base64url = (bytes: Uint8Array) => btoa(Array.from(bytes, byte => String.fromCharCode(byte)).join("")).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "")

/** The bytes of a text in base64url, or nothing if it is not the only way to write them. */
export const fromBase64url = (text: string) => {
  if (!/^[A-Za-z0-9_-]*$/.test(text)) return undefined
  try {
    const bytes = Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), sign => sign.charCodeAt(0))
    return base64url(bytes) === text ? bytes : undefined
  } catch {
    return undefined
  }
}

/** Whether the owner of the key has signed this text (Ed25519). A key or signature that cannot be read counts as no. */
export const isSigned = async (key: string, text: string, signature: string) => {
  try {
    const own = await crypto.subtle.importKey("raw", fromBase64url(key)!, "Ed25519", false, ["verify"])
    return await crypto.subtle.verify("Ed25519", own, fromBase64url(signature)!, encode(text))
  } catch {
    return false
  }
}

const bits = (bytes: Uint8Array) => [...bytes].map(byte => byte.toString(2).padStart(8, "0")).join("")

/** The first bits, as a number in hexadecimal digits. */
export const firstBits = (bytes: Uint8Array, count: number) => BigInt(`0b${bits(bytes).slice(0, count)}`).toString(16)

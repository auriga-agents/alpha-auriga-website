type Reply = Readonly<{status: number, body: Record<string, string>}>

/** The settings of the survey that the functions use. All of them come from its configuration. */
export type Settings = Readonly<{
  survey: string, format: number, keyId: string, opens: string, closes: string, signatureKey: string,
  paddedBytes: number, sealedMore: number, messageMore: number, messageType: string, answersMethod: string,
  blobRandomBits: number, randomBytes: number, ipv6Bits: number, codeBits: number,
  counterTries: number, dayLimit: number, dayTotal: number, totalParts: number,
  names: Readonly<Record<"permit" | "random" | "network" | "total" | "entry", string>>,
  replyHeaders: Readonly<Record<string, string>>,
  replies: Readonly<Record<"arrived" | "form" | "method" | "size" | "network" | "survey" | "closed" | "paused" | "again", Reply>>,
}>

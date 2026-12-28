type Reply = Readonly<{status: number, body: Record<string, string>}>

/** The settings of the survey that the functions use. All of them come from its configuration. */
export type Settings = Readonly<{
  survey: string, format: number, keyId: string, opens: string, closes: string, signatureKey: string, apiPath: string,
  paddedBytes: number, sealedMore: number, messageMore: number, messageType: string, answersMethod: string, statusMethod: string,
  blobRandomBits: number, randomBytes: number, ipv6Bits: number, codeBits: number,
  permitMinutes: number, counterTries: number, dayLimit: number, dayTotal: number, totalParts: number,
  cleanCounterHours: number, cleanEntryDays: number, cleanBatch: number, cleanSeconds: number, signatureSeconds: number,
  names: Readonly<Record<"permit" | "random" | "network" | "total" | "entry", string>>,
  replyHeaders: Readonly<Record<string, string>>,
  replies: Readonly<Record<"arrived" | "form" | "method" | "size" | "network" | "survey" | "closed" | "paused" | "again", Reply>>,
  collector: Readonly<{
    entriesPath: string, permitPath: string, timeHeader: string, signatureHeader: string, signatureBytes: number, most: number, listMost: number,
    replies: Readonly<Record<"denied" | "nothing" | "missing" | "gone" | "other" | "kept" | "old" | "found", Reply>>,
  }>,
}>

/** An answer from the settings. more: further fields of its body. */
export const answer = (settings: Settings, {status, body}: Reply, more?: object, headers?: Record<string, string>) =>
  Response.json({...body, ...more}, {status, headers: {...settings.replyHeaders, ...headers}})

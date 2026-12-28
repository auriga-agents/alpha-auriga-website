/** What the functions of the survey need of a storage. Every read sees every earlier write. */
export type Store = {
  get(key: string): Promise<{data: string, etag: string} | null>
  /** Writes only on the condition, and says whether it did. */
  set(key: string, data: string, condition: {onlyIfNew: true} | {onlyIfMatch: string}): Promise<{modified: boolean}>
}

/** The condition that nobody has changed what was read. */
export const unchanged = (found: {etag: string} | null) => found ? {onlyIfMatch: found.etag} : {onlyIfNew: true} as const

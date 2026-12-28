/** What the functions of the survey need of a storage. Every read and every list sees every earlier write. */
export type Store = {
  get(key: string): Promise<{data: string, etag: string} | null>
  /** Writes only on the condition, and says whether it did. */
  set(key: string, data: string, condition: {onlyIfNew: true} | {onlyIfMatch: string}): Promise<{modified: boolean}>
  /** Also succeeds if there is nothing. */
  delete(key: string): Promise<void>
  /** The names right below a prefix: whole keys, and directories without their last "/". */
  level(prefix: string): Promise<{keys: string[], directories: string[]}>
  /** All keys that begin so, page by page. */
  pages(prefix: string): AsyncIterable<string[]>
}

/** The condition that nobody has changed what was read. */
export const unchanged = (found: {etag: string} | null) => found ? {onlyIfMatch: found.etag} : {onlyIfNew: true} as const

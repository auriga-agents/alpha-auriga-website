import {stateOf} from "./permit.ts"
import {answer, type Settings} from "./settings.ts"
import type {Store} from "./store.ts"

/** Says whether entries are taken now. */
export const showStatus = (settings: Settings, store: Store, clock: () => Date) => async (request: Request) => {
  if (request.method !== settings.statusMethod) return answer(settings, settings.replies.method)
  try {
    const open = await stateOf(settings, store, clock()) === "open"
    return Response.json({open, survey: settings.survey, key: settings.keyId}, {headers: settings.replyHeaders})
  } catch {
    return answer(settings, settings.replies.again)
  }
}

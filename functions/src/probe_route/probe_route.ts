import {probeRoute} from "../../../configuration/functions.json"

/**
 * Only for a draft: shows which requests reach a function that has a route and a limit. It asks for one file itself,
 * because only then Netlify's part of the package adds its header about such requests. 0 means: no answer.
 */
export default async (request: Request): Promise<Response> => {
  const {headers, method} = probeRoute
  if (request.method !== method) {
    const {status, text} = probeRoute.refusal
    return Response.json({text, method: request.method}, {status, headers})
  }
  const file = await fetch(new URL(probeRoute.file, request.url)).then(answer => answer.status, () => 0)
  const {status, text} = probeRoute.answer
  return Response.json({text, method: request.method, file}, {status, headers})
}

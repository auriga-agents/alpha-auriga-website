import {probeRoute} from "../../../configuration/functions.json"

/** Only for a draft: shows which requests reach a function that has a route and a limit. */
export default async (request: Request): Promise<Response> => {
  const {status, text} = request.method === probeRoute.method ? probeRoute.answer : probeRoute.refusal
  return Response.json({text, method: request.method}, {status, headers: probeRoute.headers})
}

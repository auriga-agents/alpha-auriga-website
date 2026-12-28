import {version} from "../../../configuration/functions.json"

/** Answers one method with the version of the website, and every other one with an error. */
export default async (request: Request): Promise<Response> => {
  const {status, body} = request.method === version.method ? version.answer : version.refusal
  return Response.json(body, {status, headers: version.headers})
}

import {probeSchedule} from "../../../configuration/functions.json"

/** Only for a draft: an answer to a visitor means that a scheduled function has an address. */
export default async (): Promise<Response> => Response.json(probeSchedule.body, {headers: probeSchedule.headers})

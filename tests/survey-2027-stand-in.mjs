// Stands in for ts/seal.ts of the survey in the browser tests: it sends nothing and gives the results that a test has set, one after the other.
// Never part of the built page.
let last
export const send = async entry => {
  const {results, calls} = globalThis.surveyStandIn
  calls.push({entry: JSON.parse(JSON.stringify(entry)), again: entry === last})
  last = entry
  const next = results.shift()
  if (next === 'throw') throw new Error('no answer')
  return next
}

// Stands in for ts/seal.ts of the survey in the browser tests: it sends nothing and gives the results that a test has set, one after the other.
// Never part of the built page.
let last
export const send = async entry => {
  const state = globalThis.surveyStandIn
  state.calls.push({entry: JSON.parse(JSON.stringify(entry)), again: entry === last})
  last = entry
  let next = state.results.shift()
  // The test decides later how this one ends.
  if (next === 'hold') next = await new Promise(resolve => { state.release = resolve })
  if (next === 'throw') throw new Error('no answer')
  return next
}

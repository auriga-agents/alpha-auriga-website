// The function that takes entries, as a plain handler against a storage in this process. The keys are made here.
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {takeAnswers} from '../functions/survey/answers.ts'
import {keepPermit} from '../functions/survey/permit.ts'
import {cleanUp} from '../functions/survey/clean.ts'
import {serveCollector} from '../functions/survey/collector.ts'
import {showStatus} from '../functions/survey/status.ts'
import {isDay} from '../functions/survey/names.ts'
import {base64url, fromBase64url} from '../functions/survey/bytes.ts'
import {createHash} from 'node:crypto'

const read = name => JSON.parse(readFileSync(new URL(name, import.meta.url)))
const HOUR = 3_600_000, NOW = '2027-02-03T10:11:12.345Z', DAY = '2027-02-03', IP = '203.0.113.77'
const base64 = bytes => Buffer.from(bytes).toString('base64url')
const keys = await crypto.subtle.generateKey('Ed25519', true, ['sign', 'verify'])
const strange = await crypto.subtle.generateKey('Ed25519', true, ['sign', 'verify'])
const SETTINGS = {
  ...read('../configuration/survey-2027.json'), ...read('./survey-proposed.json'),
  opens: '2027-02-01T00:00:00Z', closes: '2027-03-01T00:00:00Z',
  signatureKey: base64(await crypto.subtle.exportKey('raw', keys.publicKey)),
}
const SEALED = SETTINGS.paddedBytes + SETTINGS.sealedMore
const LONG = {permitMinutes: 100_000}  // for tests that go over several days with one permit

/** A storage as Netlify Blobs with strong consistency. Each call waits a little, so parallel requests really mix. */
class Memory {
  items = new Map()
  version = 0
  calls = []
  fail = () => false
  async turn(call, key) {
    this.calls.push([call, key])
    await new Promise(done => setTimeout(done, Math.random() * 3))
    const how = this.fail(call, key, this.calls.length)
    if (how) throw new Error('storage')
  }
  async get(key) {
    await this.turn('get', key)
    const found = this.items.get(key)
    return found ? {...found} : null
  }
  async set(key, data, condition) {
    await this.turn('set', key)
    assert.equal(Object.keys(condition).length, 1, 'every write has a condition')
    const found = this.items.get(key)
    if (condition.onlyIfNew ? found : found?.etag !== condition.onlyIfMatch) return {modified: false}
    this.items.set(key, {data, etag: `"${++this.version}"`})
    this.after?.(key)
    return {modified: true}
  }
  async delete(key) {
    await this.turn('delete', key)
    this.items.delete(key)
  }
  async level(prefix) {
    await this.turn('level', prefix)
    const rest = [...this.items.keys()].filter(key => key.startsWith(prefix)).map(key => key.slice(prefix.length))
    return {keys: rest.filter(key => !key.includes('/')).map(key => prefix + key), directories: [...new Set(rest.filter(key => key.includes('/')).map(key => prefix + key.split('/')[0]))]}
  }
  async *pages(prefix) {
    let last = ''
    for (;;) {
      await this.turn('page', prefix)
      const page = [...this.items.keys()].filter(key => key.startsWith(prefix) && key > last).sort().slice(0, this.page ?? 1000)
      if (!page.length) return
      yield page
      last = page.at(-1)
    }
  }
  under(name) { return [...this.items.keys()].filter(key => key.startsWith(`${SETTINGS.names[name]}/`)) }
  sum(name) { return this.under(name).reduce((sum, key) => sum + Number(this.items.get(key).data), 0) }
}

const PERMIT = {kind: 'permit', survey: SETTINGS.survey, key: SETTINGS.keyId, number: 7, open: true, until: '2027-02-03T11:00:00Z'}
const signed = async (change = {}, by = keys) => {
  const text = JSON.stringify({...PERMIT, ...change})
  return JSON.stringify({text, signature: base64(await crypto.subtle.sign('Ed25519', by.privateKey, Buffer.from(text)))})
}
const message = (change = {}) => ({format: SETTINGS.format, survey: SETTINGS.survey, key: SETTINGS.keyId, sealed: base64(crypto.getRandomValues(new Uint8Array(SEALED))), ...change})

const world = async ({permit = {}, now = NOW, ...change} = {}) => {
  const settings = {...SETTINGS, ...change}, store = new Memory()
  if (permit) store.items.set(settings.names.permit, {data: typeof permit === 'string' ? permit : await signed(permit), etag: '"0"'})
  const clock = {now}
  const handler = takeAnswers(settings, store, () => new Date(clock.now))
  const send = async (body = message(), {ip = IP, method = 'POST', headers = {'content-type': 'application/json'}} = {}) => {
    const answer = await handler(new Request('https://survey.test/api', {method, headers, body: method === 'GET' ? undefined : typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body)}), {ip})
    const text = await answer.text()
    return {status: answer.status, ...JSON.parse(text), headers: Object.fromEntries(answer.headers)}
  }
  return {settings, store, clock, send}
}
const short = ({status, result, limit}) => [status, result ?? limit]
const counts = answers => answers.reduce((all, {status, result, limit}) => ({...all, [`${status} ${result ?? limit}`]: (all[`${status} ${result ?? limit}`] ?? 0) + 1}), {})

test('an entry arrives, and only what the design names is kept', async () => {
  const {store, send} = await world()
  const body = message()
  const answer = await send(body)
  assert.deepEqual(short(answer), [202, 'arrived'])
  assert.equal(answer.headers['cache-control'], 'no-store')
  assert.equal(answer.headers['retry-after'], undefined)
  const [entry] = store.under('entry')
  assert.match(entry, new RegExp(`^entry/${DAY}/[0-9a-f]{28,32}$`))
  assert.deepEqual(JSON.parse(store.items.get(entry).data), body)
  assert.deepEqual([store.under('entry').length, store.sum('network'), store.sum('total'), store.under('random').length], [1, 1, 1, 1])
})

test('the storage holds no address and no time finer than the day', async () => {
  const {store, send} = await world({...LONG, permit: {until: '2027-02-03T23:00:00Z'}})
  for (const ip of [IP, '2001:db8:1234:5678:9abc::1']) assert.equal((await send(undefined, {ip})).status, 202)
  const entries = [...store.items].filter(([key]) => key !== SETTINGS.names.permit)
  const whole = JSON.stringify(entries.map(([key, {data}]) => [key.replace(/(?<=^(?:network|entry)\/.*\/)[0-9a-f]+$/, ''), data.startsWith('{') ? {...JSON.parse(data), sealed: ''} : key.startsWith('random') ? '' : data]))
  for (const part of [IP, '203.0', '2001', 'db8', '1234', '9abc', '10:11', 'T10', '345Z', String(Date.parse(NOW)), String(Date.parse(NOW)).slice(0, 10)]) assert.ok(!whole.includes(part), part)
  for (const [key] of entries) assert.match(key, new RegExp(`^(?:random/${DAY}|(?:network|total|entry)/${DAY}/[0-9a-f]+)$`))
})

test('wrong size', async () => {
  const {settings, store, send} = await world()
  const good = message()
  for (const [name, body] of Object.entries({
    'one byte less': message({sealed: base64(new Uint8Array(SEALED - 1))}), 'one byte more': message({sealed: base64(new Uint8Array(SEALED + 1))}), empty: message({sealed: ''}),
    'much too long': JSON.stringify(good) + ' '.repeat(SETTINGS.messageMore + 1), 'very long': 'x'.repeat(1_000_000),
  })) assert.deepEqual(short(await send(body)), [413, 'size'], name)
  assert.equal(store.items.size, 1)
  const announced = new Request('https://survey.test/api', {method: 'POST', headers: {'content-type': 'application/json', 'content-length': '1000000'}, body: JSON.stringify(good)})
  const handler = takeAnswers(settings, store, () => new Date(NOW))
  assert.equal((await handler(announced, {ip: IP})).status, 413)
  assert.equal(announced.bodyUsed, false, 'what is announced as too large is not read')
  assert.equal((await send(JSON.stringify(good, null, 2))).status, 202, 'spaces between the fields are allowed')
})

test('wrong form, format, survey and key', async () => {
  const {store, send} = await world()
  const good = message()
  for (const [name, body] of Object.entries({
    'no JSON': 'x', 'half a message': JSON.stringify(good).slice(0, -2), null: 'null', list: '[]', text: '"x"', number: '1', 'no field': '{}',
    format: message({format: 2}), 'format as text': message({format: '1'}), survey: message({survey: '2027-2'}), key: message({key: 'k2'}),
    'one more field': message({time: 1}), 'sealed is no text': message({sealed: 1}), 'other signs': message({sealed: good.sealed.replace(/./, '+')}), padding: message({sealed: good.sealed.replace(/.$/, '=')}),
    'second way to write the same bytes': message({sealed: base64(new Uint8Array(SEALED)).replace(/.$/, 'B')}), 'no UTF-8': Buffer.concat([Buffer.from(JSON.stringify(good)), Buffer.from([0xff])]),
  })) assert.deepEqual(short(await send(body)), [400, 'form'], name)
  for (const type of ['text/plain', 'application/x-www-form-urlencoded', undefined]) assert.deepEqual(short(await send(good, {headers: type ? {'content-type': type} : {}})), [400, 'form'], `type ${type}`)
  assert.equal(store.items.size, 1)
  assert.equal((await send(good, {headers: {'content-type': 'Application/JSON; charset=utf-8'}})).status, 202)
})

test('only POST', async () => {
  const {store, send} = await world()
  for (const method of ['GET', 'PUT', 'DELETE', 'OPTIONS']) assert.deepEqual(short(await send(undefined, {method})), [405, 'method'], method)
  assert.deepEqual(store.calls, [])
})

test('no entry without a good permit', async () => {
  const other = await signed({}, strange)
  for (const [name, change, want] of [
    ['missing', {permit: null}, 'paused'], ['expired', {permit: {until: '2027-02-03T10:11:12Z'}}, 'paused'], ['no end', {permit: {until: ''}}, 'paused'],
    ['other key', {permit: {key: 'k2'}}, 'paused'], ['other survey', {permit: {survey: '2027-2'}}, 'paused'], ['other kind', {permit: {kind: 'request'}}, 'paused'],
    ['signed by somebody else', {permit: other}, 'paused'], ['no JSON', {permit: 'x'}, 'paused'], ['no signature', {permit: JSON.stringify({text: JSON.stringify(PERMIT)})}, 'paused'],
    ['changed after signing', {permit: (await signed({until: '2027-02-03T09:00:00Z'})).replace('T09', 'T19')}, 'paused'],
    ['number is no number', {permit: {number: '7'}}, 'paused'],
    ['closed', {permit: {open: false}}, 'closed'], ['closed, and the end is over', {permit: {open: false, until: '2027-01-01T00:00:00Z'}}, 'closed'],
    ['before the opening', {now: '2027-01-31T23:59:59Z'}, 'closed'], ['after the end, with a longer permit', {now: '2027-03-01T00:00:00Z', permit: {until: '2027-04-01T00:00:00Z'}}, 'closed'],
    ['no days in the settings', {opens: '', closes: ''}, 'closed'],
  ]) {
    const {store, send} = await world(change)
    const before = JSON.stringify([...store.items])
    assert.deepEqual(short(await send()), [503, want], name)
    assert.equal(JSON.stringify([...store.items]), before, name)
  }
})

test('a permit holds only for its time, also if the clock here is slow', async () => {
  const until = Date.parse(PERMIT.until), from = until - (SETTINGS.permitMinutes * 60 + SETTINGS.signatureSeconds) * 1000
  for (const [time, want] of [[from - 1, 'paused'], [from, 'arrived'], [until - 1, 'arrived'], [until, 'paused'], [until - 2 * HOUR, 'paused'], [until - 48 * HOUR, 'paused']]) {
    const {send} = await world({now: new Date(time).toISOString()})
    assert.equal((await send()).result, want, new Date(time).toISOString())
  }
  const {send} = await world({now: new Date(until - 48 * HOUR).toISOString(), permit: {open: false}})
  assert.equal((await send()).result, 'closed', 'the order to close has no beginning')
})

test('the permit is read anew for each request', async () => {
  const {store, send, clock} = await world()
  assert.equal((await send()).status, 202)
  store.items.set(SETTINGS.names.permit, {data: await signed({open: false, number: 8}), etag: '"x"'})
  assert.deepEqual(short(await send()), [503, 'closed'])
  store.items.set(SETTINGS.names.permit, {data: await signed({number: 9}), etag: '"y"'})
  assert.equal((await send()).status, 202)
  clock.now = PERMIT.until
  assert.deepEqual(short(await send()), [503, 'paused'])
})

test('the highest number wins', async () => {
  const {settings, store, send} = await world({permit: null})
  const keep = async (change, by) => keepPermit(settings, store, await signed(change, by))
  assert.equal(await keep({number: 7}), 'kept')
  const kept = store.items.get('permit').data
  for (const [name, change, by] of [['the same number with other contents', {number: 7, open: false}], ['an older one', {number: 6, until: '2027-02-03T23:00:00Z'}], ['by somebody else', {number: 9}, strange], ['another key', {number: 9, key: 'k2'}], ['no whole number', {number: 7.5}]]) {
    assert.equal(await keep(change, by), 'old', name)
    assert.equal(store.items.get('permit').data, kept, name)
  }
  assert.equal(await keep({number: 7}), 'kept', 'the same once more')
  assert.equal(await keep({number: 8, open: false}), 'kept')
  assert.equal(await keep({number: 7}), 'old', 'an old permit does not open a closed survey')
  assert.deepEqual(short(await send()), [503, 'closed'])
  // Several at the same time, in any order: the highest one stays.
  await Promise.all([12, 15, 11, 14, 13].map(number => keep({number})))
  assert.equal(JSON.parse(JSON.parse(store.items.get('permit').data).text).number, 15)
  store.items.set('permit', {data: 'damaged', etag: '"z"'})
  assert.equal(await keep({number: 16}), 'kept', 'a damaged one does not block for ever')
})

test('the same message twice is stored once', async () => {
  const {store, send} = await world({dayLimit: 1})
  const body = message()
  assert.equal((await send(body)).status, 202)
  assert.deepEqual(short(await send(body)), [202, 'arrived'], 'also when the limit is reached: it has arrived')
  assert.deepEqual([store.under('entry').length, store.sum('network'), store.sum('total')], [1, 1, 1])
  assert.deepEqual(short(await send()), [429, 'network'])
})

test('the same message many times at once is stored once', async () => {
  const {store, send} = await world({counterTries: 100})
  const body = message()
  const answers = await Promise.all(Array.from({length: 20}, () => send(body)))
  assert.deepEqual(counts(answers), {'202 arrived': 20})
  assert.equal(store.under('entry').length, 1)
})

test('50 parallel requests at the limit of a network', async () => {
  for (const counterTries of [5, SETTINGS.counterTries, 200]) {
    const {store, send, settings: {dayLimit}} = await world({counterTries, dayLimit: 40})
    const answers = await Promise.all(Array.from({length: 50}, () => send()))
    const found = counts(answers), arrived = found['202 arrived'] ?? 0
    assert.equal(arrived, store.under('entry').length)
    assert.ok(arrived <= dayLimit && store.sum('network') <= dayLimit, JSON.stringify(found))
    assert.equal(arrived + (found['429 network'] ?? 0) + (found['503 again'] ?? 0), 50, JSON.stringify(found))
    if (counterTries === 200) assert.deepEqual(found, {'202 arrived': dayLimit, '429 network': 50 - dayLimit})
  }
})

test('50 parallel requests at the limit of the survey', async () => {
  for (const [dayTotal, totalParts] of [[30, 16], [5, 16], [30, 1], [33, 4]]) {
    const {store, send} = await world({dayTotal, totalParts, counterTries: 200})
    const answers = await Promise.all(Array.from({length: 50}, (_, i) => send(undefined, {ip: `198.51.100.${i}`})))
    assert.deepEqual(counts(answers), {'202 arrived': dayTotal, '429 survey': 50 - dayTotal}, `${dayTotal} in ${totalParts}`)
    assert.deepEqual([store.under('entry').length, store.sum('total')], [dayTotal, dayTotal])
  }
})

test('one of the counters of the survey is full: the others are used', async () => {
  const {store, send} = await world({dayTotal: 32, totalParts: 4, counterTries: 1})  // a full one is no try
  for (const part of [0, 1, 3]) store.items.set(`total/${DAY}/${part}`, {data: '8', etag: `"f${part}"`})
  for (let i = 0; i < 8; i++) assert.equal((await send()).status, 202)
  assert.equal(store.items.get(`total/${DAY}/2`).data, '8')
  assert.deepEqual(short(await send()), [429, 'survey'])
})

test('a damaged counter lets nothing through', async () => {
  const {store, send} = await world({totalParts: 1})
  store.items.set(`total/${DAY}/0`, {data: 'x', etag: '"x"'})
  assert.deepEqual(short(await send()), [429, 'survey'])
})

test('a busy counter of the survey: the others are used, and the tries count for all together', async () => {
  const busy = async (parts, change = {}) => {
    const made = await world({totalParts: 4, dayTotal: 32, ...change}), set = made.store.set.bind(made.store)
    made.store.set = async (key, ...rest) => parts.some(part => key === `total/${DAY}/${part}`) ? {modified: false} : set(key, ...rest)
    return {...made, reads: () => made.store.calls.filter(([call, key]) => call === 'get' && key.startsWith('total')).length}
  }
  for (let i = 0; i < 10; i++) {
    const {store, send, reads} = await busy([0, 1, 3])
    assert.deepEqual(short(await send()), [202, 'arrived'])
    assert.deepEqual([store.under('total'), reads() <= 4], [[`total/${DAY}/2`], true])
  }
  const all = await busy([0, 1, 2, 3], {counterTries: 6})
  assert.deepEqual([short(await all.send()), all.reads()], [[503, 'again'], 6])
  // Three are full and one is busy: nobody knows yet whether the limit is reached.
  const last = await busy([2], {counterTries: 6})
  for (const part of [0, 1, 3]) last.store.items.set(`total/${DAY}/${part}`, {data: '8', etag: '"f"'})
  assert.deepEqual([short(await last.send()), last.reads()], [[503, 'again'], 6 + 3])
})

test('a counter that others change all the time ends after the tries of the settings', async () => {
  for (const [name, reads] of [['network', SETTINGS.counterTries], ['total', SETTINGS.counterTries]]) {
    const {store, send} = await world()
    const set = store.set.bind(store)
    store.set = async (key, ...rest) => key.startsWith(name) ? {modified: false} : set(key, ...rest)
    assert.deepEqual(short(await send()), [503, 'again'], name)
    assert.equal(store.calls.filter(([call, key]) => call === 'get' && key.startsWith(name)).length, reads)
    assert.equal(store.under('entry').length, 0)
  }
  const {settings, store} = await world()
  store.set = async () => ({modified: false})
  assert.equal(await keepPermit(settings, store, await signed({number: 8})), 'busy')
  assert.equal(store.calls.length, SETTINGS.counterTries)
})

test('a limit says when it ends', async () => {
  const {send, clock, store} = await world({...LONG, dayLimit: 1, permit: {until: '2027-02-05T00:00:00Z'}})
  await send()
  const answer = await send()
  assert.deepEqual([...short(answer), answer.headers['retry-after']], [429, 'network', String(Math.ceil((Date.parse('2027-02-04T00:00:00Z') - Date.parse(NOW)) / 1000))])
  clock.now = '2027-02-04T00:00:00Z'
  assert.equal((await send()).status, 202)
  assert.equal(store.under('random').length, 2)
})

test('two networks with one code share a limit, and the code changes with the day', async () => {
  const {store, send, clock} = await world({...LONG, codeBits: 1, dayLimit: 3, permit: {until: '2027-02-20T00:00:00Z'}})
  const answers = []
  for (let i = 0; i < 20; i++) answers.push(await send(undefined, {ip: `198.51.100.${i}`}))
  assert.ok(store.under('network').length <= 2)
  assert.deepEqual(counts(answers), {'202 arrived': 3 * store.under('network').length, '429 network': 20 - 3 * store.under('network').length})
  const wide = await world({...LONG, permit: {until: '2027-02-20T00:00:00Z'}})
  await wide.send()
  wide.clock.now = '2027-02-04T10:00:00Z'
  await wide.send()
  const [a, b] = wide.store.under('network').map(key => key.split('/')[2])
  assert.notEqual(a, b)
  assert.ok(clock)
})

test('one network: IPv4, IPv6 and IPv4 inside IPv6', async () => {
  let ipv6Bits = SETTINGS.ipv6Bits
  const codes = async (...all) => {
    const {store, send} = await world({codeBits: 64, ipv6Bits})
    for (const ip of all) assert.equal((await send(undefined, {ip})).status, 202, ip)
    return store.under('network').length
  }
  assert.equal(await codes('2001:db8:1234:5600::1', '2001:db8:1234:56ff:ffff::2', '2001:0DB8:1234:5601:0:0:0:3'), 1, 'the same first 56 bits')
  assert.equal(await codes('2001:db8:1234:5600::1', '2001:db8:1234:5700::1'), 2)
  assert.equal(await codes('203.0.113.77', '::ffff:203.0.113.77', '::ffff:cb00:714d'), 1)
  assert.equal(await codes('203.0.113.77', '203.0.113.78'), 2)
  ipv6Bits = 32
  assert.equal(await codes('::', '0.0.0.0'), 2, 'the two kinds have different codes, also with the same bits')
})

test('the address comes only from the context', async () => {
  const {store, send} = await world({codeBits: 64})
  for (const name of ['x-forwarded-for', 'x-nf-client-connection-ip', 'client-ip', 'forwarded', 'x-real-ip']) await send(undefined, {headers: {'content-type': 'application/json', [name]: `198.51.100.${name.length}`}})
  assert.equal(store.under('network').length, 1)
  for (const ip of [undefined, '', 'x', '203.0.113', 'a.example', '203.0.113.77/24', '1::2::3', '203.0.113.77:80']) {
    const broken = await world()
    assert.deepEqual(short(await broken.send(undefined, {ip: ip === undefined ? null : ip})), [503, 'again'], String(ip))
    assert.equal(broken.store.under('entry').length, 0)
  }
})

test('the storage fails at each step: never "arrived"', async () => {
  const good = await world()
  await good.send()
  const steps = good.store.calls.length
  assert.ok(steps >= 9, String(steps))
  for (let step = 1; step <= steps; step++) {
    const {store, send} = await world()
    store.fail = (_call, _key, number) => number === step
    const body = message()
    assert.deepEqual(short(await send(body)), [503, 'again'], `step ${step}`)
    assert.equal(store.under('entry').length, 0, `step ${step}`)
    store.fail = () => false
    assert.deepEqual(short(await send(body)), [202, 'arrived'], `again after step ${step}`)
    assert.equal(store.under('entry').length, 1)
  }
})

test('the storage has stored and its answer is lost', async () => {
  const {store, send} = await world({dayLimit: 1})
  store.after = key => { if (key.startsWith('entry')) { store.after = undefined; throw new Error('lost') } }
  const body = message()
  assert.deepEqual(short(await send(body)), [503, 'again'])
  assert.deepEqual(short(await send(body)), [202, 'arrived'])
  assert.equal(store.under('entry').length, 1)
})

test('another entry at the same name is not "arrived"', async () => {
  const {store, send} = await world()
  const body = message()
  await send(body)
  const [name] = store.under('entry')
  store.items.set(name, {data: JSON.stringify(message()), etag: '"other"'})
  assert.deepEqual(short(await send(body)), [503, 'again'])
})

test('it writes nothing itself', async t => {
  const said = []
  for (const name of ['log', 'info', 'warn', 'error', 'debug', 'trace']) t.mock.method(console, name, (...words) => said.push(words))
  const {store, send} = await world({dayLimit: 1})
  await send(); await send(); await send('x')
  store.fail = () => true
  await send()
  assert.deepEqual(said, [])
})

/*───── Cleaning ───────────────────────────────────────────────────────*/

const at = (day, hours = 0) => new Date(Date.parse(day) + hours * HOUR).toISOString()
const DUE = at(DAY, SETTINGS.cleanCounterHours + 1)  // the counters of this day have to go, its entries stay
const fill = (store, day, {random = 1, network = 3, total = 2, entry = 3} = {}) => {
  const put = (key, data = '1') => store.items.set(key, {data, etag: '"f"'})
  if (random) put(`random/${day}`)
  for (let i = 0; i < network; i++) put(`network/${day}/${i.toString(16)}`)
  for (let i = 0; i < total; i++) put(`total/${day}/${i}`)
  for (let i = 0; i < entry; i++) put(`entry/${day}/${i.toString(16).padStart(32, 'a')}`)
}
const cleaning = async ({now = NOW, ...change} = {}) => {
  const {store, clock, settings} = await world({now, ...change})
  clock.passed = 0
  return {store, clock, settings, clean: cleanUp(settings, store, () => new Date(clock.now), () => clock.passed)}
}

test('cleaning over the whole time: nothing goes too early, nothing stays too long', async () => {
  const {store, clock, clean} = await cleaning()
  store.turn = async () => {}
  fill(store, DAY)
  const permit = store.items.get('permit'), last = {}
  for (let hour = 0; hour <= 24 * 31; hour++) {
    clock.now = at(DAY, hour)
    for (const kind of ['random', 'network', 'total', 'entry']) if (store.under(kind).length) last[kind] = hour
    await clean()
  }
  // The last hour in which something was there before the run of this hour.
  assert.deepEqual(last, {random: SETTINGS.cleanCounterHours, network: SETTINGS.cleanCounterHours, total: SETTINGS.cleanCounterHours, entry: SETTINGS.cleanEntryDays * 24})
  assert.deepEqual([...store.items], [['permit', permit]])
})

test('today and yesterday around midnight stay', async () => {
  for (const [now, left] of [[at(DAY, 23.99), 9], [at(DAY, 24), 9], [at(DAY, SETTINGS.cleanCounterHours - 0.01), 9], [at(DAY, SETTINGS.cleanCounterHours), 3]]) {
    const {store, clean} = await cleaning({now})
    fill(store, DAY)
    await clean()
    assert.equal(store.items.size - 1, left, now)
  }
})

test('the random value of a day goes before its counters', async () => {
  const {store, clean} = await cleaning({now: DUE})
  fill(store, DAY)
  await clean()
  const deleted = store.calls.filter(([call]) => call === 'delete').map(([, key]) => key.split('/')[0])
  assert.deepEqual([deleted[0], deleted.length], ['random', 6])
})

test('the counters of a full day go in batches, with a stop in the middle, and the next run goes on', async () => {
  const {store, clock, clean} = await cleaning({now: DUE})
  fill(store, DAY, {network: SETTINGS.dayTotal, total: 16, entry: 5})
  let running = 0, most = 0
  store.turn = async function (call) {
    if (call !== 'delete') return
    most = Math.max(most, ++running)
    await new Promise(setImmediate)
    running--
    // Each batch takes three seconds.
    if (!running) clock.passed += 3000
  }
  const first = await clean()
  assert.equal(most, SETTINGS.cleanBatch)
  assert.equal(first.finished, false)
  const left = store.under('network').length
  assert.ok(left > 0 && left < SETTINGS.dayTotal, String(left))
  let runs = 1
  while (!(await clean()).finished) runs++
  assert.ok(runs < SETTINGS.counterHours - SETTINGS.cleanCounterHours, String(runs))
  assert.deepEqual([store.under('network').length, store.under('total').length, store.under('entry').length, store.under('random').length], [0, 0, 5, 0])
})

test('no time is left: the random value stays for the next run, and that is said', async () => {
  const {store, clock, clean} = await cleaning({now: DUE})
  fill(store, DAY, {network: 0, total: 0, entry: 0})
  store.turn = async call => { if (call === 'level') clock.passed += SETTINGS.cleanSeconds * 1000 }
  assert.deepEqual(await clean(), {deleted: 0, failed: 0, unknown: 0, finished: false})
  assert.equal(store.under('random').length, 1)
  store.turn = async () => {}
  assert.deepEqual(await clean(), {deleted: 1, failed: 0, unknown: 0, finished: true})
})

test('pages with only unknown names also end with the time', async () => {
  const {store, clock, clean} = await cleaning({now: DUE})
  store.page = 1
  for (let i = 0; i < 40; i++) store.items.set(`network/${DAY}/X${i}`, {data: '1', etag: '"s"'})
  let pages = 0
  store.turn = async call => { if (call === 'page') { pages++; clock.passed += 1000 } }
  assert.deepEqual([(await clean()).finished, pages], [false, SETTINGS.cleanSeconds])
})

test('a clock that is set during a run changes nothing', async () => {
  for (const hours of [-5, 5]) {
    const {store, clock, clean} = await cleaning({now: DUE})
    fill(store, DAY, {network: 3 * SETTINGS.cleanBatch})
    store.turn = async call => { if (call === 'delete') { clock.now = at(DUE, hours); clock.passed += 1 } }
    const {finished} = await clean()
    assert.deepEqual([finished, store.under('network').length, store.under('entry').length], [true, 0, 3], String(hours))
    // And the time of a run ends, whatever the clock shows.
    fill(store, DAY, {network: 3 * SETTINGS.cleanBatch})
    clock.now = DUE
    store.turn = async call => { if (call === 'delete') { clock.now = at(DUE, hours); clock.passed += 50 } }
    assert.equal((await clean()).finished, false)
  }
})

test('two runs at once, and an entry that arrives in between', async () => {
  const {store, clean, settings} = await cleaning({now: at(DAY, 24 * 29 + 1), closes: '2027-04-01T00:00:00Z', ...LONG, permit: {until: '2027-04-01T00:00:00Z'}})
  fill(store, DAY, {network: 40, entry: 40})
  const now = new Date(at(DAY, 24 * 29 + 1)), take = takeAnswers(settings, store, () => now)
  const [a, b, answer] = await Promise.all([clean(), clean(), take(new Request('https://survey.test/', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(message())}), {ip: IP})])
  assert.deepEqual([a.finished, b.finished, a.failed, b.failed, answer.status], [true, true, 0, 0, 202])
  assert.equal(store.under('entry').length, 1)
  assert.deepEqual([store.under('network').length, store.under('total').length, store.under('random').length], [1, 1, 1])
})

test('a deletion that fails is counted and tried again by the next run', async () => {
  const {store, clean} = await cleaning({now: DUE})
  fill(store, DAY)
  store.fail = (call, key) => call === 'delete' && key === `network/${DAY}/1`
  assert.deepEqual(await clean(), {deleted: 5, failed: 1, unknown: 0, finished: false})
  assert.deepEqual(store.under('network'), [`network/${DAY}/1`])
  store.fail = () => false
  assert.deepEqual(await clean(), {deleted: 1, failed: 0, unknown: 0, finished: true})
})

test('a random value that cannot be deleted keeps nothing else', async () => {
  const {store, clean} = await cleaning({now: DUE})
  fill(store, DAY)
  store.fail = (call, key) => call === 'delete' && key.startsWith('random')
  assert.equal((await clean()).failed, 1)
  assert.equal(store.under('network').length, 0)
})

test('an unknown name stays and is counted', async () => {
  const {store, clean} = await cleaning({now: at(DAY, 24 * 60)})
  fill(store, DAY)
  const strange = ['other', 'other/x', 'entry/x', 'entry/2027-13-45/aa', 'entry/2027-2-3/aa', `entry/${DAY}/XYZ`, `entry/${DAY}/aa/b`, `network/${DAY}/..`, 'random/x', `random/${DAY}/x`]
  for (const key of strange) store.items.set(key, {data: '1', etag: '"s"'})
  const found = await clean()
  assert.deepEqual([...store.items.keys()].sort(), ['permit', ...strange].sort())
  assert.equal(found.unknown, strange.length)
})

/*───── The way for the collector ──────────────────────────────────────*/

const collector = async ({now = NOW, ...change} = {}) => {
  const {store, clock, settings, send} = await world({now, ...change}), handler = serveCollector(settings, store, () => new Date(clock.now))
  const {timeHeader, signatureHeader} = settings.collector
  const ask = async (method, path, content = '', {by = keys, time = clock.now, sign = {}} = {}) => {
    const whole = `${settings.apiPath}/${path}`, words = {method, path: whole, time, content, line: `${settings.survey}/${settings.keyId}`, ...sign}
    const text = [words.line, words.method, words.path, words.time, createHash('sha256').update(words.content).digest('base64url')].join('\n')
    const headers = {[timeHeader]: time, [signatureHeader]: base64(await crypto.subtle.sign('Ed25519', by.privateKey, Buffer.from(text)))}
    const answer = await handler(new Request(`https://survey.test${whole}`, {method, headers, body: method === 'GET' ? undefined : content}))
    return {status: answer.status, body: await answer.json(), cache: answer.headers.get('cache-control')}
  }
  return {store, clock, settings, send, handler, ask}
}
const hash = text => createHash('sha256').update(text).digest('base64url')

test('list, read and delete', async () => {
  const {store, send, ask} = await collector()
  store.page = 2
  const bodies = Array.from({length: 5}, () => message())
  for (const body of bodies) await send(body)
  const list = await ask('GET', 'entries')
  assert.deepEqual([list.status, list.body.entries.length, list.cache], [200, 5, 'no-store'])
  for (const name of list.body.entries) {
    assert.match(name, new RegExp(`^${DAY}/[0-9a-f]+$`))
    const {status, body} = await ask('GET', `entries/${name}`)
    assert.equal(status, 200)
    assert.ok(bodies.some(sent => JSON.stringify(sent) === body.data))
    assert.deepEqual(await ask('DELETE', `entries/${name}`, hash('other')).then(({status, body}) => [status, body]), [409, {result: 'other'}])
    assert.ok(store.items.has(`entry/${name}`))
    for (let i = 0; i < 2; i++) assert.deepEqual(await ask('DELETE', `entries/${name}`, hash(body.data)).then(({status, body}) => [status, body]), [200, {result: 'gone'}], 'already gone is a success')
    assert.deepEqual(await ask('GET', `entries/${name}`).then(({status, body}) => [status, body]), [404, {result: 'gone'}])
  }
  assert.deepEqual((await ask('GET', 'entries')).body.entries, [])
  assert.equal(store.sum('total'), 5, 'the counters stay')
})

test('the list says what is too old and what is unknown', async () => {
  const {store, ask} = await collector()
  for (const day of ['2027-01-20', DAY]) fill(store, day)
  fill(store, '2027-01-19', {random: 0, network: 0, total: 1, entry: 0})
  store.items.set('other', {data: '', etag: ''})
  store.items.set(`entry/${DAY}/XYZ`, {data: '', etag: ''})
  const {body} = await ask('GET', 'entries')
  assert.deepEqual(body.oldest, {random: '2027-01-20', network: '2027-01-20', total: '2027-01-19', entry: '2027-01-20'})
  assert.deepEqual([body.unknown, body.entries.length], [2, 6])
  for (const name of ['', '/x', '/aa']) store.items.set(`entry/${DAY}/${name}`, {data: '', etag: ''})
  assert.equal((await ask('GET', 'entries')).body.unknown, 5, 'also without a last part')
})

test('a list has an end: the oldest days first, and no page more than needed', async () => {
  const days = ['2027-01-30', '2027-01-31', '2027-02-01', '2027-02-02'], collectorOf = listMost => collector({collector: {...SETTINGS.collector, listMost}})
  const {store, ask} = await collectorOf(12)
  store.page = 5
  for (const day of [...days].reverse()) fill(store, day, {entry: 8})
  store.items.set(`entry/${days[0]}/XYZ`, {data: '', etag: ''})
  store.items.set(`entry/${days[3]}/XYZ`, {data: '', etag: ''})
  const seen = []
  for (const [most, more] of [[12, true], [12, true], [8, false], [0, false]]) {
    store.calls = []
    const {body} = await ask('GET', 'entries')
    assert.deepEqual([body.entries.length, body.more], [most, more])
    assert.deepEqual(body.entries, [...body.entries].sort())
    assert.ok(body.entries.every(name => !seen.includes(name)))
    // Of the first list: the first day to its end, one page of the second, and nothing of the last two days.
    if (!seen.length) assert.deepEqual([store.calls.filter(([call]) => call === 'page').map(([, key]) => key.split('/')[1]), body.unknown], [[days[0], days[0], days[0], days[1]], 1])
    seen.push(...body.entries)
    for (const name of body.entries) store.items.delete(`entry/${name}`)
  }
  assert.equal(seen.length, 32)
  assert.deepEqual([...new Set(seen.map(name => name.split('/')[0]))], days)
  const exact = await collectorOf(8)
  fill(exact.store, days[0], {entry: 8})
  assert.equal((await exact.ask('GET', 'entries')).body.more, true, 'the number is reached: there can be others')
})

test('only the own computer, only now, and only what it has signed', async () => {
  const {store, send, ask, handler, settings} = await collector()
  const sent = message()
  await send(sent)
  const [key] = store.under('entry'), name = key.slice('entry/'.length), path = `entries/${name}`, data = store.items.get(key).data
  const before = JSON.stringify([...store.items]), good = hash(data), late = seconds => new Date(Date.parse(NOW) + seconds * 1000).toISOString()
  store.calls = []
  for (const [what, args] of Object.entries({
    'wrong key': [good, {by: strange}], 'too old': [good, {time: late(-SETTINGS.signatureSeconds - 1)}], 'from the future': [good, {time: late(SETTINGS.signatureSeconds + 1)}],
    'no time': [good, {time: 'x'}], 'other time': [good, {sign: {time: late(1)}}], 'other path': [good, {sign: {path: `${settings.apiPath}/entries/${DAY}/aa`}}],
    'other survey': [good, {sign: {line: '2027-2/k1'}}], 'other key': [good, {sign: {line: '2027-1/k2'}}],
    'other content': [good, {sign: {content: hash('x')}}], 'other method': [good, {sign: {method: 'GET'}}],
  })) assert.deepEqual(await ask('DELETE', path, ...args).then(({status, body}) => [status, body]), [401, {result: 'denied'}], what)
  const plain = await handler(new Request(`https://survey.test${settings.apiPath}/entries`))
  assert.equal(plain.status, 401)
  assert.deepEqual([JSON.stringify([...store.items]), store.calls], [before, []], 'nothing was changed or even read')
  for (const seconds of [-SETTINGS.signatureSeconds, SETTINGS.signatureSeconds]) assert.equal((await ask('GET', 'entries', '', {time: late(seconds)})).status, 200)
})

test('a "closed" also counts if the clocks differ, and nothing else does', async () => {
  for (const hours of [-1, 1]) {
    const {store, send, ask, handler, settings} = await collector(), time = at(NOW, hours), says = ({status, body}) => [status, body.result]
    const sent = message()
    await send(sent)
    const [key] = store.under('entry'), path = `entries/${key.slice('entry/'.length)}`, before = JSON.stringify([...store.items])
    const closed = await signed({number: 8, open: false}), good = hash(store.items.get(key).data)
    store.calls = []
    for (const [what, args] of Object.entries({
      open: ['PUT', 'permit', await signed({number: 8}), {time}], list: ['GET', 'entries', '', {time}], read: ['GET', path, '', {time}], delete: ['DELETE', path, good, {time}],
      'closed by somebody else': ['PUT', 'permit', await signed({number: 8, open: false}, strange), {time}], 'closed for another key': ['PUT', 'permit', await signed({number: 8, open: false, key: 'k2'}), {time}],
      'closed for another survey': ['PUT', 'permit', await signed({number: 8, open: false, survey: '2027-2'}), {time}], 'request of somebody else': ['PUT', 'permit', closed, {time, by: strange}],
      'closed at another address': ['DELETE', path, closed, {time}], 'closed with another method': ['POST', 'permit', closed, {time}], 'other time': ['PUT', 'permit', closed, {time, sign: {time: NOW}}],
      'no time': ['PUT', 'permit', closed, {time: 'x'}],
    })) assert.deepEqual(says(await ask(...args)), [401, 'denied'], `${what}, ${hours}`)
    assert.deepEqual([JSON.stringify([...store.items]), store.calls], [before, []])
    for (let i = 0; i < 2; i++) assert.deepEqual((({status, body}) => [status, body])(await ask('PUT', 'permit', closed, {time})), [200, {result: 'kept', number: 8}])
    assert.deepEqual(short(await send()), [503, 'closed'])
    assert.ok(handler && settings)
  }
})

test('without a good form of the signature nothing is read, and the answer is always the same', async () => {
  const {handler, settings: {apiPath, collector: {timeHeader, signatureHeader, signatureBytes, most}}} = await collector()
  const good = {[timeHeader]: NOW, [signatureHeader]: base64(new Uint8Array(signatureBytes))}
  const ask = async (headers, path = 'permit', length = most + 1, method = 'PUT') => {
    const request = new Request(`https://survey.test${apiPath}/${path}`, {method, headers, body: 'x'.repeat(length)})
    return [(await handler(request)).status, request.bodyUsed]
  }
  for (const [what, change] of Object.entries({
    'no headers': null, 'no time': {[timeHeader]: ''}, 'no signature': {[signatureHeader]: ''}, 'time is none': {[timeHeader]: 'x'}, 'signature too short': {[signatureHeader]: base64(new Uint8Array(signatureBytes - 1))},
    'signature too long': {[signatureHeader]: base64(new Uint8Array(signatureBytes + 1))}, 'other signs': {[signatureHeader]: `+${good[signatureHeader].slice(1)}`},
  })) for (const length of [1, most + 1, 1_000_000]) assert.deepEqual(await ask(change ? {...good, ...change} : {}, 'permit', length), [401, false], `${what}, ${length}`)
  // The clocks differ, and only a permit can be a "closed": the others are not read either.
  for (const [path, method] of [['entries/x', 'DELETE'], ['permit', 'DELETE'], ['entries', 'PUT']]) assert.deepEqual(await ask({...good, [timeHeader]: at(NOW, 1)}, path, 1, method), [401, false], path)
  assert.deepEqual(await ask({...good, 'content-length': String(most + 1)}, 'permit', 1), [413, false], 'announced as too large')
  assert.deepEqual(await ask(good), [413, true])
  assert.deepEqual(await ask(good, 'permit', most), [401, true])
})

test('the bytes of a request are signed, not their text', async () => {
  const {store, handler, settings: {apiPath, survey, keyId, collector: {timeHeader, signatureHeader}}} = await collector()
  const path = `${apiPath}/entries/${DAY}/aa`
  store.items.set(`entry/${DAY}/aa`, {data: 'x', etag: ''})
  const ask = async (sent, signedBytes) => {
    const text = [`${survey}/${keyId}`, 'DELETE', path, NOW, createHash('sha256').update(signedBytes).digest('base64url')].join('\n')
    return (await handler(new Request(`https://survey.test${path}`, {method: 'DELETE', body: sent, headers: {[timeHeader]: NOW, [signatureHeader]: base64(await crypto.subtle.sign('Ed25519', keys.privateKey, Buffer.from(text)))}}))).status
  }
  assert.equal(await ask(Buffer.from([0xff]), Buffer.from([0xff])), 409, 'signed, and not the digest of the entry')
  assert.equal(await ask(Buffer.from([0xff]), Buffer.from([0xfe])), 401)
})

test('a signed permit is no signed request, and the other way round', async () => {
  const {store, handler, settings} = await collector()
  const {text, signature} = JSON.parse(store.items.get('permit').data)
  const answer = await handler(new Request(`https://survey.test${settings.apiPath}/permit`, {method: 'PUT', headers: {[settings.collector.timeHeader]: NOW, [settings.collector.signatureHeader]: signature}, body: text}))
  assert.equal(answer.status, 401)
})

test('names outside of the entries cannot be reached', async () => {
  const {store, ask} = await collector()
  fill(store, DAY)
  const before = JSON.stringify([...store.items])
  for (const path of ['entries/permit', `entries/../permit`, 'entries/%2e%2e/permit', `entries/..%2Fpermit`, `entries/${DAY}/../../network/${DAY}/1`, `entries/${DAY}/..%2F..%2Fpermit`, `network/${DAY}/1`, `entries/${DAY}`, `entries/${DAY}/`,
    'entries/2027-13-45/aa', 'entries/x/aa', `entries/${DAY}/XYZ`, `entries/${DAY}/aa/bb`, 'entries/', 'other', '', `entries/${DAY}/aa?x=1`]) for (const method of ['GET', 'DELETE']) {
    // The address is signed as the server sees it.
    const seen = new URL(`https://survey.test${SETTINGS.apiPath}/${path}`), {status, body} = await ask(method, path, '', {sign: {path: seen.pathname + seen.search}})
    assert.deepEqual([status, body], [404, {result: 'nothing'}], `${method} ${path}`)
  }
  for (const [method, path] of [['POST', 'entries'], ['DELETE', 'entries'], ['PUT', `entries/${DAY}/aa`], ['GET', 'permit'], ['DELETE', 'permit']]) assert.equal((await ask(method, path)).status, 404, `${method} ${path}`)
  assert.equal(JSON.stringify([...store.items]), before)
})

test('a new permit over the way of the collector', async () => {
  const {store, ask} = await collector()
  const put = async (change, by) => ask('PUT', 'permit', await signed(change, by)).then(({status, body}) => [status, body])
  assert.deepEqual(await put({number: 8, open: false}), [200, {result: 'kept', number: 8}])
  assert.deepEqual(await put({number: 8, open: false}), [200, {result: 'kept', number: 8}], 'the same once more: it is there')
  assert.deepEqual(await put({number: 7}), [409, {result: 'old', number: 8}])
  assert.deepEqual(await put({number: 8}), [409, {result: 'old', number: 8}], 'the same number with other contents')
  assert.deepEqual(await put({number: 9}, strange), [409, {result: 'old', number: 8}])
  assert.equal(JSON.parse(JSON.parse(store.items.get('permit').data).text).open, false)
  // Others are faster each time: that says nothing about the number.
  const set = store.set
  store.set = async () => ({modified: false})
  assert.deepEqual(await put({number: 9}), [503, {result: 'again'}])
  store.set = set
  store.items.set('permit', {data: 'x', etag: '"x"'})
  assert.deepEqual(await ask('PUT', 'permit', 'x').then(({status, body}) => [status, body]), [409, {result: 'old', number: null}], 'the same damaged text is no permit')
  store.items.clear()
  assert.deepEqual(await ask('PUT', 'permit', 'x').then(({status, body}) => [status, body]), [409, {result: 'old', number: null}])
  assert.deepEqual(await ask('PUT', 'permit', 'x'.repeat(SETTINGS.collector.most + 1)).then(({status, body}) => [status, body]), [413, {result: 'size'}])
})

test('the way of the collector: an error of the storage is never a success', async () => {
  const {store, send, ask} = await collector()
  await send()
  const name = store.under('entry')[0].slice('entry/'.length), data = store.items.get(`entry/${name}`).data
  store.fail = call => call === 'delete'
  assert.deepEqual(await ask('DELETE', `entries/${name}`, hash(data)).then(({status, body}) => [status, body]), [503, {result: 'again'}])
  store.fail = () => true
  for (const args of [['GET', 'entries'], ['GET', `entries/${name}`], ['DELETE', `entries/${name}`, hash(data)], ['PUT', 'permit', await signed({number: 99})]]) assert.equal((await ask(...args)).status, 503, args[0])
})

/*───── Small parts ────────────────────────────────────────────────────*/

test('the first day that a clock knows is a day, and long bytes can be written', () => {
  assert.deepEqual(['1970-01-01', '1969-12-31', DAY, '1970-1-1', '1970-01-32', '', 'x'].map(isDay), [true, true, true, false, false, false, false])
  const long = new Uint8Array(1_000_000).fill(251)
  assert.equal(base64url(long), base64(long))
  assert.deepEqual(fromBase64url(base64(long)), long)
})

/*───── Status ─────────────────────────────────────────────────────────*/

test('the status', async () => {
  const show = async ({method = 'GET', fail, ...change} = {}) => {
    const {settings, store, clock} = await world(change)
    if (fail) store.fail = () => true
    const answer = await showStatus(settings, store, () => new Date(clock.now))(new Request('https://survey.test/status', {method}))
    return [answer.status, await answer.json(), answer.headers.get('cache-control')]
  }
  const say = open => [200, {open, survey: SETTINGS.survey, key: SETTINGS.keyId}, 'no-store']
  assert.deepEqual(await show(), say(true))
  for (const change of [{permit: null}, {permit: {open: false}}, {permit: {until: NOW}}, {now: '2027-01-01T00:00:00Z'}, {now: '2027-03-01T00:00:00Z'}]) assert.deepEqual(await show(change), say(false))
  assert.deepEqual(await show({fail: true}), [503, {result: 'again'}, 'no-store'])
  assert.deepEqual(await show({method: 'POST'}), [405, {result: 'method'}, 'no-store'])
})

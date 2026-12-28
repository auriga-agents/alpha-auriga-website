// The script that seals and sends an entry. It is made for a key of this test. NODE_PATH with Playwright also tests it in
// Chromium; go 1.26 or newer also opens a message as the own computer will do.
import {after, before, test} from 'node:test'
import assert from 'node:assert/strict'
import {execFileSync, spawnSync} from 'node:child_process'
import {existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs'
import {createRequire} from 'node:module'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {takeAnswers} from '../functions/survey/answers.ts'

let chromium
try { ({chromium} = createRequire(import.meta.url)('playwright')) } catch { /* reported as skipped below */ }
const skip = existsSync('functions/node_modules/hpke') ? false : 'needs npm ci in functions/'
// The libraries belong to functions/, not to the website.
const library = name => import(pathToFileURL(createRequire(new URL('../functions/package.json', import.meta.url)).resolve(name)))
const read = name => JSON.parse(readFileSync(new URL(name, import.meta.url)))
const SETTINGS = {...read('../configuration/survey-2027.json'), ...read('./survey-proposed.json')}
const {replies} = SETTINGS, results = {...SETTINGS.page.results, outdated: {}}  // the page learns it with outdated.patch
const ENTRY = {id: '75de4092-0000-4000-8000-000000000000', part: 1, language: 'de', kind: 'human', details: {}, answers: {reason: 'Ünïcode ✓ 🙂'}}
let dir, pair, send, suite

before(async () => {
  if (skip) return
  dir = mkdtempSync(join(tmpdir(), 'seal-'))
  const {AEAD_AES_256_GCM, CipherSuite, KDF_HKDF_SHA256} = await library('hpke'), {KEM_MLKEM768_X25519} = await library('@panva/hpke-noble')
  suite = new CipherSuite(KEM_MLKEM768_X25519, KDF_HKDF_SHA256, AEAD_AES_256_GCM)
  pair = await suite.GenerateKeyPair(true)
  const key = Buffer.from(await suite.SerializePublicKey(pair.publicKey)).toString('base64url')
  execFileSync('python3', ['-c', 'import sys\nfrom pathlib import Path\nfrom tests.test_survey_functions import configuration\nfrom tools import seal_script\n' +
    // The answer without a body stands first here: the order in the settings must not count.
    'import json\nreplies = json.loads(sys.argv[3])\n' +
    'Path(sys.argv[1], "seal.mjs").write_bytes(seal_script.script(configuration(sys.argv[1], sealingKey=sys.argv[2], replies=replies)))', dir, key, JSON.stringify({pause: replies.pause, ...replies})]);
  ({send} = await import(pathToFileURL(join(dir, 'seal.mjs'))))
})
after(() => dir && rmSync(dir, {recursive: true}))

/** Answers instead of the network, and keeps what was asked. */
const network = (t, ...answers) => {
  const asked = []
  t.mock.method(globalThis, 'fetch', async (address, options) => {
    asked.push({address, options})
    const next = answers.length > 1 ? answers.shift() : answers[0]
    if (next instanceof Error) throw next
    return next.clone()
  })
  return asked
}
const reply = (name, headers = {}) => Response.json(replies[name].body, {status: replies[name].status, headers})
const open = async (message, info = [SETTINGS.infoPrefix, message.survey, message.format, message.key].join('/')) => {
  const sealed = Buffer.from(message.sealed, 'base64url'), size = 1120
  return Buffer.from(await suite.Open(pair, sealed.subarray(0, size), sealed.subarray(size), {info: Buffer.from(info)}))
}

test('one request with the sealed entry and nothing else', {skip}, async t => {
  const asked = network(t, reply('arrived'))
  assert.deepEqual(await send({...ENTRY}), {result: 'arrived', retryAt: null})
  assert.equal(asked.length, 1)
  const {address, options} = asked[0], message = JSON.parse(options.body)
  assert.equal(address, '/api/survey/v1/answers')
  assert.deepEqual([options.method, options.credentials, options.referrerPolicy, options.redirect, options.cache, options.headers], ['POST', 'omit', 'no-referrer', 'error', 'no-store', {'content-type': 'application/json'}])
  assert.deepEqual(Object.keys(message), ['format', 'survey', 'key', 'sealed'])
  const text = await open(message)
  assert.equal(text.length, SETTINGS.paddedBytes)
  assert.deepEqual(JSON.parse(text), ENTRY)
  assert.match(text.toString(), /\} +$/)
  await assert.rejects(open(message, 'alpha-auriga/survey/2027-2/1/k1'))
  assert.ok(options.signal instanceof AbortSignal)
})

test('every message has the same size', {skip}, async t => {
  const asked = network(t, reply('arrived'))
  const most = SETTINGS.paddedBytes - Buffer.byteLength(JSON.stringify({...ENTRY, answers: {reason: ''}}))
  for (const reason of ['', 'x', 'ü'.repeat(1000), 'x'.repeat(most)]) assert.equal((await send({...ENTRY, answers: {reason}})).result, 'arrived')
  assert.equal(new Set(asked.map(({options}) => options.body.length)).size, 1)
  assert.deepEqual(await send({...ENTRY, answers: {reason: 'x'.repeat(most + 1)}}), {result: 'tooLong'})
  assert.equal(asked.length, 4, 'too long: nothing is sent')
})

test('the same entry is sealed once, another one again', {skip}, async t => {
  const asked = network(t, new TypeError('no network'), reply('again'), reply('arrived'))
  const entry = {...ENTRY}
  assert.deepEqual([(await send(entry)).result, (await send(entry)).result, (await send(entry)).result], ['unknown', 'again', 'arrived'])
  assert.equal(new Set(asked.map(({options}) => options.body)).size, 1)
  await send({...ENTRY})
  assert.notEqual(asked[3].options.body, asked[0].options.body)
})

test('two sends of one entry at once are one message', {skip}, async t => {
  const asked = network(t, reply('arrived')), entry = {...ENTRY}
  await Promise.all([send(entry), send(entry), send(entry)])
  assert.equal(asked.length, 3)
  assert.equal(new Set(asked.map(({options}) => options.body)).size, 1)
})

test('what cannot be sealed is not sent, and can be tried again', {skip}, async t => {
  const asked = network(t, reply('arrived')), entry = {...ENTRY}
  const subtle = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(crypto), 'subtle')
  Object.defineProperty(crypto, 'subtle', {value: undefined, configurable: true})
  try {
    assert.deepEqual(await Promise.all([send(entry), send(entry)]), [{result: 'outdated'}, {result: 'outdated'}])
  } finally { delete crypto.subtle }
  assert.equal(crypto.subtle, subtle.get.call(crypto))
  assert.equal(asked.length, 0)
  assert.equal((await send(entry)).result, 'arrived')
})

test('each answer of the function and of Netlify has its result', {skip}, async t => {
  const html = (status, headers = {}) => new Response('<html>', {status, headers: {'content-type': 'text/html', ...headers}})
  const cases = [
    ...Object.keys(replies).filter(name => name !== 'pause').map(name => [reply(name), replies[name].page]),
    [new Response(null, {status: 429}), 'pause'], [new Response('', {status: 429, headers: {'content-length': '0'}}), 'pause'], [html(429), 'pause'], [Response.json({limit: 'other'}, {status: 429}), 'pause'],
    [new Response(null, {status: 202}), 'unknown'], [html(200), 'unknown'], [html(404), 'unknown'], [html(500), 'unknown'], [html(502), 'unknown'], [new Response(null, {status: 503}), 'unknown'],
    [Response.json(null, {status: 503}), 'unknown'], [Response.json({result: 'arrived'}, {status: 500}), 'unknown'], [new DOMException('', 'TimeoutError'), 'unknown'],
  ]
  for (const [answer, want] of cases) {
    network(t, answer)
    const {result} = await send({...ENTRY})
    assert.equal(result, want)
    assert.ok(result in results)
    t.mock.restoreAll()
  }
})

test('a limit says from when it can be tried again', {skip}, async t => {
  network(t, reply('survey', {'retry-after': '3600'}))
  const {result, retryAt} = await send({...ENTRY})
  assert.equal(result, 'survey')
  assert.ok(Math.abs(new Date(retryAt) - Date.now() - 3_600_000) < 5000)
})

test('a time that says nothing is none', {skip}, async t => {
  for (const wait of ['0', '-5', '', ' ', '1.5', '1e3', 'soon', 'Wed, 03 Feb 2027 10:11:12 GMT']) {
    network(t, reply('survey', {'retry-after': wait}))
    assert.deepEqual(await send({...ENTRY}), {result: 'survey', retryAt: null}, wait)
    t.mock.restoreAll()
  }
})

test('without an answer the request ends after the time of the settings', {skip}, async t => {
  t.mock.timers.enable({apis: ['setTimeout']})
  // The first gives no answer at all, the second one without an end.
  for (const begin of [() => new Promise(() => {}), async () => new Response(new ReadableStream(), {status: 202})]) {
    let signal
    t.mock.method(globalThis, 'fetch', async (_address, options) => {
      signal = options.signal
      const answer = begin(), end = new Promise((_, refuse) => signal.addEventListener('abort', () => refuse(signal.reason)))
      const got = await Promise.race([answer, end])
      return {status: got.status, headers: got.headers, json: () => Promise.race([got.json(), end])}
    })
    const sent = send({...ENTRY})
    while (!signal) await new Promise(setImmediate)
    await new Promise(setImmediate)
    t.mock.timers.tick(SETTINGS.requestSeconds * 1000 - 1)
    assert.equal(signal.aborted, false)
    t.mock.timers.tick(1)
    assert.equal(signal.aborted, true)
    assert.deepEqual(await sent, {result: 'unknown'})
  }
})

test('no timer stays after an answer', {skip}, async t => {
  network(t, reply('arrived'), new TypeError('no network'))
  const set = t.mock.method(globalThis, 'setTimeout'), cleared = t.mock.method(globalThis, 'clearTimeout')
  for (const want of ['arrived', 'unknown']) assert.equal((await send({...ENTRY})).result, want)
  const own = set.mock.calls.filter(({arguments: [, time]}) => time === SETTINGS.requestSeconds * 1000).map(({result}) => result)
  assert.equal(own.length, 2)
  for (const timer of own) assert.ok(cleared.mock.calls.some(({arguments: [given]}) => given === timer))
})

test('what fails before the request goes out is "outdated", and the message stays the same', {skip}, async t => {
  const asked = network(t, reply('again'), reply('arrived')), entry = {...ENTRY}
  assert.equal((await send(entry)).result, 'again')
  const {fetch, AbortController} = globalThis
  for (const [name, value] of [['AbortController', undefined], ['fetch', undefined], ['fetch', () => { throw new TypeError('old browser') }]]) {
    globalThis[name] = value
    try { assert.deepEqual(await send(entry), {result: 'outdated'}, name) } finally { Object.assign(globalThis, {fetch, AbortController}) }
  }
  const {timeout} = AbortSignal
  AbortSignal.timeout = undefined
  try { assert.equal((await send(entry)).result, 'arrived', 'this one is not needed') } finally { AbortSignal.timeout = timeout }
  assert.equal(asked.length, 2)
  assert.equal(asked[0].options.body, asked[1].options.body)
})

/** The function with an open survey, and what its storage holds. */
const taker = async () => {
  const items = new Map(), keys = await crypto.subtle.generateKey('Ed25519', true, ['sign', 'verify'])
  const store = {
    get: async key => items.has(key) ? {data: items.get(key), etag: items.get(key)} : null,
    set: async (key, data) => { items.set(key, data); return {modified: true} },
  }
  const text = JSON.stringify({kind: 'permit', survey: SETTINGS.survey, key: SETTINGS.keyId, number: 1, open: true, until: '2027-02-02T01:00:00Z'})
  items.set('permit', JSON.stringify({text, signature: Buffer.from(await crypto.subtle.sign('Ed25519', keys.privateKey, Buffer.from(text))).toString('base64url')}))
  const handler = takeAnswers({...SETTINGS, opens: '2027-02-01T00:00:00Z', closes: '2027-03-01T00:00:00Z', signatureKey: Buffer.from(await crypto.subtle.exportKey('raw', keys.publicKey)).toString('base64url')}, store, () => new Date('2027-02-02T00:00:00Z'))
  const opened = async () => Promise.all([...items].filter(([key]) => key.startsWith('entry/')).map(async ([, data]) => JSON.parse(await open(JSON.parse(data)))))
  return {opened, take: (address, options) => handler(new Request(new URL(address, 'https://survey.test'), options), {ip: '203.0.113.1'})}
}

test('script and function fit together', {skip}, async t => {
  const {take, opened} = await taker()
  t.mock.method(globalThis, 'fetch', take)
  const entry = {...ENTRY}
  assert.deepEqual([(await send(entry)).result, (await send(entry)).result], ['arrived', 'arrived'])
  assert.deepEqual(await opened(), [ENTRY])
})

const go = spawnSync('go', ['version'], {encoding: 'utf8'}).stdout?.match(/go1\.(\d+)/)?.[1]
test('Go opens it, and refuses a wrong info, a wrong key and every changed part', {skip: skip || !(go >= 26) && 'needs go 1.26'}, async t => {
  const asked = network(t, reply('arrived'))
  await send({...ENTRY})
  const file = name => join(dir, name)
  writeFileSync(file('message.json'), asked[0].options.body)
  writeFileSync(file('key'), await suite.SerializePrivateKey(pair.privateKey))
  writeFileSync(file('go.mod'), `module seal\n\ngo 1.${go}\n`)
  writeFileSync(file('main.go'), `package main

import ("bytes"; "crypto/hpke"; "encoding/base64"; "encoding/json"; "fmt"; "os")

func must[T any](v T, err error) T { if err != nil { panic(err) }; return v }

func main() {
	kem, kdf, aead := hpke.MLKEM768X25519(), hpke.HKDFSHA256(), hpke.AES256GCM()
	key := must(kem.NewPrivateKey(must(os.ReadFile("key"))))
	var m struct{ Sealed string }
	if err := json.Unmarshal(must(os.ReadFile("message.json")), &m); err != nil { panic(err) }
	sealed := must(base64.RawURLEncoding.Strict().DecodeString(m.Sealed))
	refused := 0
	try := func(k hpke.PrivateKey, info string, data []byte) { if _, err := hpke.Open(k, kdf, aead, []byte(info), data); err != nil { refused++ } }
	try(key, os.Args[1]+"x", sealed)
	try(must(kem.GenerateKey()), os.Args[1], sealed)
	for _, at := range []int{0, 1087, 1088, 1119, 1120, len(sealed) - 1} { c := bytes.Clone(sealed); c[at] ^= 1; try(key, os.Args[1], c) }
	fmt.Print(refused, " ", string(bytes.TrimRight(must(hpke.Open(key, kdf, aead, []byte(os.Args[1]), sealed)), " ")))
}
`)
  const said = execFileSync('go', ['run', '-p', '1', '.', 'alpha-auriga/survey/2027-1/1/k1'], {cwd: dir, encoding: 'utf8', env: {...process.env, GOFLAGS: '', GOWORK: 'off', GOTOOLCHAIN: 'local'}})
  assert.equal(said, `8 ${JSON.stringify(ENTRY)}`)
})

test('in Chromium: the form, the script and the function together', {skip: skip || !chromium && 'needs Playwright: NODE_PATH=DIR/node_modules'}, async () => {
  const {take, opened} = await taker()
  const part = execFileSync('python3', ['-c', 'from tests.test_survey_page import DECIDED, changed\nprint(changed(DECIDED | {"page.state": "open"}).part("en"))'], {encoding: 'utf8'})
  const files = {'/survey.html': ['text/html', `<!doctype html><html lang="en"><meta charset="utf-8"><title>x</title><link rel="icon" href="data:,"><main>${part}</main></html>`],
    '/seal.js': ['text/javascript', readFileSync(join(dir, 'seal.mjs'))], '/survey-2027.js': ['text/javascript', readFileSync('js/survey-2027.js')]}
  const {messages} = read('../data/survey-2027/questions.json')
  const browser = await chromium.launch(process.env.SURVEY_CHROMIUM ? {executablePath: process.env.SURVEY_CHROMIUM} : {})
  try {
    const page = await browser.newPage(), asked = [], problems = []
    page.setDefaultTimeout(8000)
    page.on('pageerror', error => problems.push(error.message))
    // First Netlify answers itself, then the answer of the function is lost, then everything works.
    const instead = [route => route.fulfill({status: 429, body: ''}), async (route, take) => { await take(); await route.abort() }]
    await page.route('**/*', async route => {
      const request = route.request(), {pathname, origin} = new URL(request.url())
      if (origin !== 'https://survey.test') problems.push(origin)
      if (request.method() !== 'POST') return files[pathname] ? route.fulfill({contentType: files[pathname][0], body: files[pathname][1]}) : route.fulfill({status: 404, body: ''})
      asked.push(request)
      const answer = async () => {
        const given = await take(pathname, {method: 'POST', headers: {'content-type': request.headers()['content-type']}, body: request.postData()})
        return {status: given.status, headers: Object.fromEntries(given.headers), body: await given.text()}
      }
      return instead.length ? instead.shift()(route, answer) : route.fulfill(await answer())
    })
    await page.goto('https://survey.test/survey.html')
    await page.evaluate(() => { document.cookie = 'a=b' })
    await page.locator('[data-missing]').first().waitFor({state: 'detached'})
    const choose = (id, value) => page.locator(`[data-question="${id}"] input[value="${value}"]`).check()
    const press = async part => {
      const before = asked.length
      await page.locator(`[data-form=${part}] [data-send]`).click()
      await page.waitForFunction(part => document.activeElement?.matches(`[data-said=${part}]`), part)
      assert.equal(asked.length, before + 1)
      return (await page.locator(`[data-said=${part}] p`).allInnerTexts())[0]
    }
    await choose('kind', 'human')
    await choose('ai_can_be_conscious', 'unsure')
    assert.equal(await press('first'), messages.shortPause.en.replace('{burstSeconds}', SETTINGS.burstSeconds))
    assert.equal(await press('first'), messages.notSure.en)
    assert.equal((await opened()).length, 1, 'it had arrived')
    assert.equal(await press('first'), messages.firstArrived.en)
    await choose('presentation_read', 'yes')
    assert.equal(await press('second'), messages.secondArrived.en)
    const [first, second] = await opened()
    assert.deepEqual([(await opened()).length, first.part, first.kind, first.answers, second.part, second.answers], [2, 1, 'human', {ai_can_be_conscious: 'unsure'}, 2, {presentation_read: 'yes'}])
    assert.notEqual(first.id, second.id)
    assert.equal(new Set(asked.slice(0, 3).map(request => request.postData())).size, 1)
    for (const request of asked) {
      const headers = await request.allHeaders()
      assert.deepEqual([headers.cookie, headers.referer], [undefined, undefined])
    }
    assert.deepEqual(problems, [])
    assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length]), [0, 0])
  } finally { await browser.close() }
})

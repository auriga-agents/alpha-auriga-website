import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync, readdirSync} from 'node:fs'
import vm from 'node:vm'
import * as settings from '../js/cookie-consent.js'

class FakeStorage {
  constructor(items = {}) { Object.assign(this, items) }
  getItem(key) { return Object.hasOwn(this, key) ? this[key] : null }
  setItem(key, value) { this[key] = value }
  removeItem(key) { delete this[key] }
}

// A browser in which every entry of the list is stored, plus one foreign entry in each store
function browser(t) {
  const cookies = new Map([['other', '1']])
  const stores = {local: new FakeStorage({other: '1'}), session: new FakeStorage({other: '1'})}
  for (const {where, keys} of settings.STORED_ENTRIES)
    for (const key of keys) where === 'cookie' ? cookies.set(key, 'x') : stores[where].setItem(key, 'x')
  const events = []
  globalThis.localStorage = stores.local
  globalThis.sessionStorage = stores.session
  globalThis.document = {
    get cookie() { return [...cookies].map(pair => pair.join('=')).join('; ') },
    set cookie(text) {
      const [name, value] = text.split(';')[0].split('=')
      if (/max-age=0/i.test(text)) cookies.delete(name); else cookies.set(name, value)
    },
    dispatchEvent: event => events.push(event.detail)
  }
  t.after(() => { delete globalThis.localStorage; delete globalThis.sessionStorage; delete globalThis.document })
  return {events, left: () => [...cookies.keys(), ...Object.keys(stores.local), ...Object.keys(stores.session)].sort()}
}

test('deleting one entry leaves all others alone', t => {
  for (const entry of settings.STORED_ENTRIES) {
    const {events, left} = browser(t)
    const before = left()
    assert.equal(settings.deleteEntry(entry.id), true)
    assert.deepEqual(left(), before.filter(key => !entry.keys.includes(key)), entry.id)
    assert.deepEqual(events, [entry.id])
  }
})

test('delete all removes every listed entry and nothing else', t => {
  const {left} = browser(t)
  assert.deepEqual(settings.deleteAll(), [])
  assert.deepEqual(left(), ['other', 'other', 'other'])
})

test('every key that the modules store is on the list, in English and German', () => {
  const listed = settings.STORED_ENTRIES.flatMap(entry => entry.keys)
  assert.equal(new Set(listed).size, listed.length)
  for (const file of readdirSync('ts')) {
    const source = readFileSync('ts/' + file, 'utf8')
    for (const [, literal, name] of source.matchAll(/(?:local|session)Storage\.setItem\((?:"([^"]+)"|(\w+))/g)) {
      const key = literal ?? source.match(new RegExp('const ' + name + ' = "([^"]+)"'))?.[1]
      assert.ok(listed.includes(key), file + ': ' + key)
    }
  }
  for (const {id, text} of settings.STORED_ENTRIES)
    for (const lang of ['en', 'de']) assert.ok(text[lang]?.length === 2 && text[lang].every(Boolean), id + ' ' + lang)
})

const redirect = readFileSync('js/auto-lang-redirect.js', 'utf8')

function visit({stored, browser, path = '/', script = redirect}) {
  const localStorage = new FakeStorage(stored ? {aaLangPref: stored} : {})
  let target = path
  vm.runInNewContext(script, {localStorage, navigator: {language: browser},
    location: {pathname: path, replace: url => { target = url }}})
  return [target, localStorage.getItem('aaLangPref')]
}

test('language: the stored one, then the browser, then English', () => {
  assert.deepEqual(visit({stored: 'en', browser: 'de-DE'}), ['/', 'en'])
  assert.deepEqual(visit({stored: 'de', browser: 'en-GB'}), ['/de/', 'de'])
  assert.deepEqual(visit({browser: 'de-AT'}), ['/de/', 'de'])
  assert.deepEqual(visit({browser: 'en-US'}), ['/', 'en'])
  // As before, a first visit is only redirected from the home page
  assert.deepEqual(visit({browser: 'de-DE', path: '/index.html'}), ['/index.html', 'de'])
})

test('Chinese without pages opens English, never /zh/', () => {
  assert.deepEqual(visit({browser: 'zh-CN'}), ['/', null])
  assert.deepEqual(visit({stored: 'zh', browser: 'zh-CN'})[0], '/')
  assert.deepEqual(visit({stored: 'zh', browser: 'de-DE'})[0], '/de/')
})

test('Chinese works once it is on the list of languages', () => {
  const script = redirect.replace('["en", "de"]', '["en", "de", "zh"]')
  assert.notEqual(script, redirect)
  assert.deepEqual(visit({browser: 'zh-Hant-TW', script}), ['/zh/', 'zh'])
  assert.deepEqual(visit({stored: 'zh', browser: 'de-DE', script}), ['/zh/', 'zh'])
})

test('strings of a further language load from its own directory', async t => {
  globalThis.location = {pathname: '/zh/survey.html'}
  t.after(() => { delete globalThis.location })
  t.mock.method(globalThis, 'fetch', async url => {
    assert.equal(url, '/zh/data/i18n.zh.json')
    return Response.json({key: 'value'})
  })
  const {t: translate} = await import('../js/i18n.js?zh')
  assert.equal(await translate('key'), 'value')
})

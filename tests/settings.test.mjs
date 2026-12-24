import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync, readdirSync} from 'node:fs'
import vm from 'node:vm'
import * as settings from '../js/cookie-consent.js'

const optional = settings.STORED_ENTRIES.filter(entry => entry.level !== 'strictly-necessary')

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
    // Without the cookie choice there is no consent for the optional entries
    const gone = entry.id === 'cookie-choice' ? [...optional, entry] : [entry]
    assert.deepEqual(left(), before.filter(key => !gone.some(e => e.keys.includes(key))), entry.id)
    assert.deepEqual(events, gone.map(e => e.id))
  }
})

test('withdrawn consent deletes the optional entries and nothing else', t => {
  assert.deepEqual(optional.map(entry => entry.id), ['chat-history'])
  const {events, left} = browser(t)
  const before = left()
  settings.deleteWithdrawn(entry => entry.level === 'tracking')
  assert.deepEqual(left(), before)
  settings.deleteWithdrawn()
  assert.deepEqual(left(), before.filter(key => key !== 'aaChatHistory_v1'))
  settings.deleteWithdrawn()
  assert.deepEqual(events, ['chat-history'], 'nothing is reported when nothing is stored')
})

// The storage of the browser throws on every access, cookies work
function block(name) {
  Object.defineProperty(globalThis, name, {configurable: true, get() { throw new Error('blocked') }})
}

test('blocked storage does not stop the deletion of the other entries', t => {
  const {events, left} = browser(t)
  const before = left()
  block('localStorage')
  const local = settings.STORED_ENTRIES.filter(entry => entry.where === 'local')
  assert.deepEqual(settings.deleteAll(), local, 'every entry that could not be deleted is reported')
  const gone = settings.STORED_ENTRIES.filter(entry => entry.where !== 'local')
  assert.deepEqual(left(), before.filter(key => !gone.some(entry => entry.keys.includes(key))))
  assert.deepEqual(events, gone.map(entry => entry.id), 'no deletion is announced that did not happen')
  assert.equal(settings.deleteEntry('language'), false)
  assert.deepEqual(settings.deleteWithdrawn(), optional)
})

test('one key that cannot be deleted does not stop the others', t => {
  const {left} = browser(t)
  const {removeItem} = localStorage
  FakeStorage.prototype.removeItem = function (key) {
    if (key === 'aaLangPref') throw new Error('blocked')
    removeItem.call(this, key)
  }
  t.after(() => { FakeStorage.prototype.removeItem = removeItem })
  assert.deepEqual(settings.deleteAll().map(entry => entry.id), ['language'])
  assert.deepEqual(left(), ['aaLangPref', 'other', 'other', 'other'])
})

test('a changed consent script does not stop the deletion', t => {
  t.after(() => { delete globalThis.cookieconsent })
  const broken = {get userConsent() { throw new Error('changed') }, get noticeBannerContainer() { throw new Error('changed') }}
  for (const cookieConsentObject of [{}, broken, {userConsent: {}, noticeBannerContainer: {}}]) {
    const {left} = browser(t)
    globalThis.cookieconsent = {cookieConsentObject}
    assert.equal(settings.deleteEntry('cookie-choice'), true)
    assert.ok(!left().some(key => key.startsWith('cookie_consent_level') || key === 'aaChatHistory_v1'))
    assert.deepEqual(settings.deleteAll(), [])
  }
})

test('language links work without a click handler and only the receiving tab saves the choice', () => {
  const source = readFileSync('js/language-switch.js', 'utf8')
  for (const [path, error, expected] of [['/missing/page.html', true, '/de/'], ['/de/missing.html', true, '/de/'],
      ['/about.html', false, '/de/about.html']]) {
    const localStorage = new FakeStorage()
    const anchor = {href: 'https://example.org/de/'}
    const menu = {querySelectorAll: () => [anchor]}
    const document = {documentElement: {lang: 'en'}, querySelector: () => error,
      querySelectorAll: selector => selector.includes('bi-globe') ? [{closest: () => menu}] : []}
    vm.runInNewContext(source, {URL, localStorage, document, location: {href: 'https://example.org' + path}})
    assert.equal(anchor.href, 'https://example.org' + expected + '?aaLang=de')
    assert.equal(localStorage.getItem('aaLangPref'), null)
    document.documentElement.lang = 'de'
    const history = {replaceState: (_, __, url) => assert.equal(url.href, 'https://example.org' + expected)}
    vm.runInNewContext(source, {URL, localStorage, history, document, location: anchor})
    assert.equal(localStorage.getItem('aaLangPref'), 'de')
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

function visit({stored, browser, path = '/', search = '', hash = '', script = redirect}) {
  const localStorage = new FakeStorage(stored ? {aaLangPref: stored} : {})
  let target = path
  vm.runInNewContext(script, {URLSearchParams, localStorage, navigator: {language: browser},
    location: {pathname: path, search, hash, replace: url => { target = url }}})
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

test('reading links preserve queries and fragments; an explicit choice beats storage', () => {
  for (const name of ['events', 'development', 'meet']) {
    const path = '/' + name + '.html'
    assert.deepEqual(visit({browser: 'de', path, search: '?q=s', hash: '#entry'}), ['/de' + path + '?q=s#entry', 'de'])
    assert.deepEqual(visit({browser: 'de', stored: 'en', path: '/de' + path}), [path, 'en'])
    assert.deepEqual(visit({browser: 'de', stored: 'de', path, search: '?aaLang=en'}), [path, 'de'])
    // A link to a German page is a choice: it opens German, and nothing is stored that would undo it on the next page
    for (const browser of ['en-GB', 'fr-FR', 'de-DE']) assert.deepEqual(visit({browser, path: '/de' + path}), ['/de' + path, null])
  }
})

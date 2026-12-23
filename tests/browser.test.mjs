import {test} from 'node:test'
import assert from 'node:assert/strict'
import {existsSync, readFileSync, readdirSync} from 'node:fs'
import {hasCookieConsent} from '../js/cookie-consent.js'

test('relative ESM imports point directly at emitted browser files', () => {
  for (const file of readdirSync('js').filter(name => name.endsWith('.js'))) {
    const source = readFileSync('js/' + file, 'utf8')
    for (const [, path] of source.matchAll(/from\s+["'](\.\.?\/[^"']+)["']/g)) {
      assert.ok(path.endsWith('.js') && existsSync('js/' + path), file + ': ' + path)
    }
  }
})

test('only an explicit functionality preference enables chat persistence', () => {
  globalThis.document = {cookie: ''}
  for (const [value, expected] of [['', false], ['%', false], ['{}', false],
    ['{"functionality":false}', false], ['{"functionality":true}', true]]) {
    document.cookie = 'other=a; cookie_consent_level=' + encodeURIComponent(value)
    assert.equal(hasCookieConsent(), expected)
  }
  delete globalThis.document
})

test('German strings load from the German Quarto output, not the English root', async t => {
  globalThis.location = {pathname: '/de/survey.html'}
  t.mock.method(globalThis, 'fetch', async url => {
    assert.equal(url, '/de/data/i18n.de.json')
    return Response.json({'key': 'Wert'})
  })
  const {t: translate} = await import('../js/i18n.js')
  assert.equal(await translate('key'), 'Wert')
  delete globalThis.location
})

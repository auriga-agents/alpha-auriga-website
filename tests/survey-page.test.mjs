// The survey page in a browser: NODE_PATH=DIR/node_modules npm test, where DIR has Playwright (installed separately, like for tools/*-browser.cjs).
// Without SURVEY_SITE the page parts stand in a plain page. SURVEY_SITE=DIR tests pages of the real build: DIR/{preview,open}/{survey.html,de/survey.html}.
// SURVEY_SHOTS=DIR also takes pictures. Every request is answered from the files; nothing leaves this computer.
import {after, before, test} from 'node:test'
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs'
import {createRequire} from 'node:module'
import {tmpdir} from 'node:os'
import {extname, join} from 'node:path'

let chromium
try { ({chromium} = createRequire(import.meta.url)('playwright')) } catch { /* reported as skipped below */ }
const skip = chromium ? false : 'needs Playwright: NODE_PATH=DIR/node_modules'

const ORIGIN = 'https://survey.test'
const SIZES = [{width: 390, height: 844}, {width: 820, height: 1180}, {width: 1280, height: 900}, {width: 1180, height: 820}, {width: 320, height: 568}]
const LANDSCAPE = SIZES[3], NARROW = SIZES[4]
const LANGS = ['en', 'de']
const TOUCH = 44
const texts = JSON.parse(readFileSync('data/survey-2027/questions.json'))
const settings = JSON.parse(readFileSync('configuration/survey-2027.json'))
const {proposed: own, messages} = texts
const TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.webp': 'image/webp', '.woff2': 'font/woff2', '.woff': 'font/woff', '.svg': 'image/svg+xml'}
const RETRY = '2027-02-02T00:00:00Z'
const shots = process.env.SURVEY_SHOTS
let site, browser, keeper

// The theme of the website as plain CSS, from its own source, so that a new colour or picture also counts here.
const theme = () => {
  const old = existsSync('styles.css'), brand = old ? '' : readFileSync('_brand.yml', 'utf8')
  const colours = Object.fromEntries([...brand.matchAll(/^ +([a-z-]+): "(#[0-9a-f]{6})"/gim)].map(([, name, value]) => [name, value]))
  const parts = name => [1, 3, 5].map(at => parseInt(colours[name].slice(at, at + 2), 16)).join(', ')
  const source = readFileSync(old ? 'styles.css' : 'theme.scss', 'utf8')
  // The lists of the soft areas
  const lists = {}
  for (const [, name, text] of source.matchAll(/^\$(soft[a-z-]*): "(.*)";$/gm)) lists[name] = text.replace(/#\{\$([a-z-]+)\}/g, (_, other) => lists[other])
  return source.replace(/#\{\$(soft[a-z-]*)\}/g, (_, name) => lists[name]).replace(/@font-face\s*\{[^}]*\}/g, '').replace(/^(?:\/\/|\$).*$/gm, '')
    .replace(/rgba\(\$brand-([a-z-]+)/g, (_, name) => `rgba(${parts(name)}`).replace(/\$brand-([a-z-]+)/g, (_, name) => colours[name]).replace(/#\{(.*?)\}/g, '$1')
}

before(async () => {
  if (skip) return
  const built = process.env.SURVEY_SITE
  site = mkdtempSync(join(tmpdir(), 'survey-'))
  if (built) cpSync(built, site, {recursive: true})
  else {
    const program = 'import json\nfrom tests.test_survey_page import DECIDED, changed\n' +
      'print(json.dumps({state: {lang: changed(change).part(lang) for lang in ("en", "de")} for state, change in (("preview", {}), ("open", DECIDED | {"page.state": "open"}))}))'
    const parts = JSON.parse(execFileSync('python3', ['-c', program], {maxBuffer: 2 ** 26}))
    for (const [state, languages] of Object.entries(parts)) for (const [lang, part] of Object.entries(languages)) {
      const dir = join(site, state, lang === 'en' ? '' : lang)
      mkdirSync(dir, {recursive: true})
      writeFileSync(join(dir, 'survey.html'), `<!doctype html><html lang="${lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="form-action 'none'"><title>Survey</title><link rel="icon" href="data:,">
<style>*{box-sizing:border-box}.progress{display:flex;height:16px}body{margin:0;padding:26px;font:16px/1.5 sans-serif}\n${theme()}</style></head>
<body><script>addEventListener('DOMContentLoaded', () => document.querySelectorAll('a[href^="#"]').forEach(a => { a.href = 'survey.html' + a.getAttribute('href') }))</script><nav><a hreflang="en" href="/survey.html">English</a> <a hreflang="de" href="/de/survey.html">Deutsch</a></nav><main>${part}</main></body></html>`)
    }
  }
  const pictures = ['inanna-background.webp', ...settings.page.pictures.of.map(picture => picture.file)]
  if (!built) for (const state of ['preview', 'open']) for (const lang of ['', 'de']) for (const name of pictures) cpSync(`images/${name}`, join(site, state, lang, 'images', name))
  for (const state of ['preview', 'open']) for (const lang of ['', 'de']) cpSync('js/survey-2027.js', join(site, state, lang, 'survey-2027.js'))
  for (const lang of ['', 'de']) cpSync('tests/survey-2027-stand-in.mjs', join(site, 'open', lang, 'seal.js'))
  browser = await chromium.launch()
  // Only the complete browser keeps a page that somebody leaves.
  keeper = await chromium.launch({channel: 'chromium', ignoreDefaultArgs: ['--disable-back-forward-cache']})
})
after(async () => {
  await browser?.close()
  await keeper?.close()
  if (site) rmSync(site, {recursive: true})
})

const open = async (state, lang, {size = SIZES[0], results = [], without = [], keeps = false, hash = '', ...more} = {}) => {
  const context = await (keeps ? keeper : browser).newContext({viewport: size, hasTouch: size.width < 1000, locale: lang, serviceWorkers: 'block', ...more})
  const requests = [], problems = []
  await context.route('**/*', route => {
    const url = new URL(route.request().url()), file = join(site, state, url.pathname)
    requests.push(`${route.request().method()} ${url.href}`)
    if (without.some(name => url.pathname.endsWith(name))) return route.abort()
    if (url.origin === ORIGIN && !(url.search && file.endsWith('.html')) && route.request().method() === 'GET' && existsSync(file)) return route.fulfill({body: readFileSync(file), contentType: TYPES[extname(file)] ?? 'text/plain'})
    problems.push(route.request().url())
    return route.fulfill({status: 404, body: ''})
  })
  await context.addInitScript(all => { globalThis.surveyStandIn = {results: all, calls: []}
    addEventListener('pageshow', event => { globalThis.surveyKept = event.persisted })
  }, results)
  const page = await context.newPage()
  page.setDefaultTimeout(8000)
  page.on('pageerror', error => { if (!without.length) problems.push(error.message) })
  await page.goto(`${ORIGIN}/${lang === 'en' ? '' : lang + '/'}survey.html${hash}`)
  if (more.javaScriptEnabled !== false && !without.length) {
    await page.locator('[data-missing]').first().waitFor({state: 'detached'})
    // The notice about cookies of the real page
    const cookies = page.locator('.cc-nb-okagree')
    if (await cookies.count()) await cookies.click()
  }
  const calls = () => page.evaluate(() => globalThis.surveyStandIn.calls)
  return {page, context, requests, calls, close: async () => {
    assert.deepEqual(problems, [])
    await context.close()
  }}
}

const group = (page, id) => page.locator(`[data-question="${id}"]`)
const choose = (page, id, value) => group(page, id).locator(`input[value="${value}"]`).check()
const sendButton = (page, part) => page.locator(`[data-form=${part}] [data-send]`)
const said = (page, part) => page.locator(`[data-said=${part}]`)
const spoken = async (page, part) => (await said(page, part).locator('p').allInnerTexts()).map(text => text.trim())
const focused = place => place.evaluate(element => element === document.activeElement)
const stored = page => page.evaluate(async () => [{...localStorage}, {...sessionStorage}, document.cookie.split('; ').sort(), (await indexedDB.databases()).length, JSON.stringify(history.state)])
const first = texts.questions[0]
const inWords = (name, lang) => (messages[name] ?? own[name])[lang].replace('{burstSeconds}', settings.burstSeconds)
// A message about a limit without its sentence about the time
const withoutTime = (name, lang) => [...inWords(name, lang).split(/(?<=\.) /).filter(sentence => !sentence.includes('{time}')), own.later[lang]].join(' ')
const arrived = {result: 'arrived', retryAt: null}

const each = (name, run) => test(name, {skip}, run)

each('small screens: no sideways scrolling, large targets, every state', async () => {
  for (const state of ['preview', 'open']) for (const lang of LANGS) for (const size of SIZES) {
    const {page, close} = await open(state, lang, {size, results: [arrived]})
    const measure = async () => {
      const found = await page.evaluate(least => {
        const root = document.querySelector('[data-survey]'), edge = document.documentElement.clientWidth
        const seen = [...root.querySelectorAll('*')].filter(e => e.checkVisibility() && getComputedStyle(e).visibility === 'visible')
        const box = e => e.getBoundingClientRect()
        return {
          page: document.documentElement.scrollWidth - innerWidth,
          outside: seen.filter(e => box(e).width && (box(e).right > edge + 1 || box(e).left < -1)).map(e => e.outerHTML.slice(0, 80)),
          cut: seen.filter(e => e.matches('p, legend, label, button, h2, li, summary') && e.scrollWidth > e.clientWidth + 1).map(e => e.outerHTML.slice(0, 80)),
          small: seen.filter(e => e.matches('.choice, button, select, input[type=text], textarea, summary') && (box(e).height < least || box(e).width < least)).map(e => e.outerHTML.slice(0, 80)),
        }
      }, TOUCH)
      assert.ok(found.page <= 0, `${state} ${lang} ${size.width}: ${found.page} px too wide`)
      assert.deepEqual([found.outside, found.cut, found.small], [[], [], []], `${state} ${lang} ${size.width}`)
    }
    const picture = async (name, place) => {
      if (!shots || state !== 'preview' || size === LANDSCAPE && !/^[12]-/.test(name) || size === NARROW && !/^[14]-/.test(name)) return
      mkdirSync(shots, {recursive: true})
      if (place) await place.evaluate(e => e.scrollIntoView())
      await page.screenshot({path: join(shots, `${lang}-${size.width}-${name}.png`), fullPage: !place})
    }
    await picture('1-top', page.locator('[data-survey]'))
    await choose(page, 'kind', 'ai')
    await measure()
    await picture('2-details-of-an-ai', group(page, 'provider'))
    await choose(page, 'kind', 'human')
    await sendButton(page, 'first').click()
    await measure()
    await picture('3-refused', said(page, 'first'))
    await choose(page, first.id, 'unsure')
    await picture('4-questions', group(page, first.id))
    await picture('5-whole-page')
    await sendButton(page, 'first').click()
    await page.locator('[data-second]').waitFor()
    await measure()
    await picture('6-second-part', said(page, 'first'))
    await picture('7-second-part-whole')
    await page.locator('[data-skip]').click()
    await measure()
    await picture('8-end', page.locator('[data-links]'))
    await close()
  }
})

each('a question has no frame and no area of its own, its picture stands before it, and nothing overlaps', async () => {
  for (const lang of LANGS) for (const size of SIZES) {
    const {page, close} = await open('preview', lang, {size})
    const found = await page.locator('fieldset:visible').evaluateAll(all => all.map(group => {
      const box = e => e.getBoundingClientRect(), frame = box(group), legend = group.querySelector('legend'), question = box(legend), next = box(legend.nextElementSibling)
      return {id: group.dataset.question, lines: Math.round(question.height / parseFloat(getComputedStyle(legend).lineHeight)), top: question.top - frame.top, left: question.left - frame.left,
        right: frame.right - question.right, below: next.top - question.bottom, look: (({borderTopWidth, borderLeftWidth, backgroundColor, boxShadow}) => [borderTopWidth, borderLeftWidth, backgroundColor, boxShadow].join(' '))(getComputedStyle(group)),
        before: (({right, bottom}) => right <= frame.left || bottom <= frame.top)(box(group.previousElementSibling))}
    }))
    assert.ok(found.length > texts.questions.length)
    if (size === SIZES[0]) assert.ok(found.some(one => one.lines > 1))
    for (const one of found) {
      assert.ok(one.top === 0 && one.left === 0 && Math.abs(one.right) <= 1 && one.below >= 0 && one.before && one.look === '0px 0px rgba(0, 0, 0, 0) none', `${lang} ${size.width} ${JSON.stringify(one)}`)
    }
    await close()
  }
})

each('the button that removes an answer takes room only when there is one', async () => {
  const {page, close} = await open('preview', 'de')
  const place = group(page, first.id), remove = place.locator('[data-remove]')
  const height = () => place.evaluate(e => e.getBoundingClientRect().height)
  const rest = () => place.evaluate(e => e.getBoundingClientRect().bottom - [...e.querySelectorAll('.choice')].at(-1).getBoundingClientRect().bottom)
  const padding = await place.evaluate(e => parseFloat(getComputedStyle(e).paddingBottom))
  assert.ok(await rest() < padding + 8, `${await rest()} px below the last answer`)
  const before = await height()
  await choose(page, first.id, 'no')
  assert.ok(await remove.isVisible() && await height() >= before + TOUCH)
  await remove.click()
  assert.equal(await remove.isVisible(), false)
  assert.equal(await height(), before)
  assert.ok(await focused(place.locator('input').first()))
  await close()
})

each('the page uses the width of a tablet', async () => {
  for (const state of ['preview', 'open']) for (const lang of LANGS) for (const size of [SIZES[1], LANDSCAPE]) {
    const {page, close} = await open(state, lang, {size})
    const [width, most] = await page.locator('[data-survey]').evaluate(e => [e.getBoundingClientRect().width, parseFloat(getComputedStyle(e).maxWidth)])
    assert.ok(width >= Math.min(most, size.width * .88) - 1, `${lang} ${size.width}: ${width} of ${most} px`)
    await close()
  }
})

const noError = async (page, part) => {
  assert.equal(await page.locator('.error').count(), 0)
  assert.equal(await said(page, part).isVisible(), false)
  assert.equal(await page.locator('[aria-invalid]').count(), 0)
  assert.equal(await page.locator('[aria-describedby*="-error"]').count(), 0)
}

each('an error goes away as soon as its reason is gone, and the focus stays', async () => {
  for (const id of texts.enough) {
    const {page, close} = await open('open', 'de')
    await sendButton(page, 'first').click()
    // Not enough: the reason is still there.
    await choose(page, 'certainty', '4')
    await choose(page, 'ai_familiarity', '4_very')
    await group(page, 'reason').locator('textarea').fill('  ')
    assert.equal(await page.locator('.error').count(), 1)
    assert.ok(await said(page, 'first').isVisible())
    const question = texts.questions.find(q => q.id === id)
    const field = question.choices.length ? group(page, id).locator('input').first() : group(page, id).locator('textarea')
    await field.focus()
    await page.keyboard.press(question.choices.length ? 'Space' : 'x')
    await noError(page, 'first')
    assert.ok(await focused(field), id)
    await close()
  }
})

each('the error of a text goes away when it is short enough, or when nobody asks for it any more', async () => {
  const {page, calls, close} = await open('open', 'en', {results: [arrived]})
  const long = async (id, most) => {
    const field = group(page, id).locator('input[type=text], textarea')
    await field.evaluate((element, n) => { element.value = 'x'.repeat(n) }, most + 2)
    await sendButton(page, 'first').click()
    assert.equal(await group(page, id).locator('.error').innerText(), own.tooLong.en)
    await field.focus()
    await page.keyboard.press('End')
    return field
  }
  const reason = await long('reason', settings.reasonText)
  const help = (await reason.getAttribute('aria-describedby')).split(' ').filter(id => !id.endsWith('-error')).join(' ')
  await page.keyboard.press('Backspace')
  assert.equal(await page.locator('.error').count(), 1)
  await page.keyboard.press('Backspace')
  await noError(page, 'first')
  assert.ok(await focused(reason))
  assert.equal(await reason.getAttribute('aria-describedby'), help)
  await choose(page, 'kind', 'ai')
  await long('provider', settings.shortText)
  await group(page, 'provider').locator('input[value=unknown]').check()
  await noError(page, 'first')
  await long('model', settings.shortText)
  await choose(page, 'kind', 'human')
  await noError(page, 'first')
  await sendButton(page, 'first').click()
  await page.locator('[data-second]').waitFor()
  await sendButton(page, 'second').click()
  assert.equal(await page.locator('.error').count(), 1)
  await choose(page, 'view_changed', 'no')
  await noError(page, 'second')
  assert.equal((await calls()).length, 1)
  await close()
})

each('every question left out: refused at its place, nothing handed over', async () => {
  for (const state of ['preview', 'open']) for (const lang of LANGS) {
    const {page, calls, close} = await open(state, lang)
    await sendButton(page, 'first').click()
    assert.equal((await spoken(page, 'first'))[0], messages.nothingChosen[lang])
    assert.ok(await focused(said(page, 'first')))
    const main = group(page, first.id)
    assert.equal(await main.locator('.error').innerText(), messages.nothingChosen[lang])
    assert.ok((await main.getAttribute('aria-describedby')).split(' ').includes(await main.locator('.error').getAttribute('id')))
    await said(page, 'first').locator('a').click()
    assert.ok(await focused(main.locator('input').first()))
    assert.ok(await main.locator('.error').isVisible())
    assert.equal(await page.locator('[data-second]').isVisible(), false)
    assert.deepEqual(await calls(), [])
    // After an answer the error goes away with the next try.
    await choose(page, first.id, 'no')
    await sendButton(page, 'first').click()
    assert.equal(await page.locator('.error').count(), 0)
    await close()
  }
})

each('details alone, and questions 2 and 3 alone, are refused', async () => {
  const {page, calls, close} = await open('open', 'en')
  await choose(page, 'kind', 'human')
  await choose(page, 'age', '30_44')
  await group(page, 'nationality').locator('select').selectOption('DE')
  await choose(page, 'ai_familiarity', '4_very')
  await sendButton(page, 'first').click()
  assert.equal((await spoken(page, 'first'))[0], messages.nothingChosen.en)
  await choose(page, 'certainty', '4')
  await choose(page, 'meaning', 'self')
  await group(page, 'reason').locator('textarea').fill('  \n ')
  await sendButton(page, 'first').click()
  assert.equal((await spoken(page, 'first'))[0], messages.nothingChosen.en)
  assert.deepEqual(await calls(), [])
  await close()
})

each('one answer is enough, and an entry has only what was answered', async () => {
  for (const id of texts.enough) {
    const {page, calls, close} = await open('open', 'de', {results: [arrived]})
    const question = texts.questions.find(q => q.id === id), value = question.choices[0]?.id ?? 'Ein Grund'
    if (question.choices.length) await choose(page, id, value)
    else await group(page, id).locator('textarea').fill(` ${value} `)
    await sendButton(page, 'first').click()
    await page.locator('[data-second]').waitFor()
    const [{entry}] = await calls()
    assert.match(entry.id, /^[0-9a-f-]{36}$/)
    assert.deepEqual({...entry, id: ''}, {id: '', part: 1, language: 'de', kind: 'none', details: {}, answers: {[id]: value}})
    await close()
  }
})

each('the details follow the kind, and only those of this kind are handed over', async () => {
  const {page, calls, close} = await open('open', 'en', {results: [arrived]})
  assert.equal(await group(page, 'age').isVisible(), false)
  assert.equal(await group(page, 'ai_familiarity').isVisible(), true)
  await choose(page, 'kind', 'human')
  await choose(page, 'sex', 'female')
  await choose(page, 'kind', 'ai')
  assert.equal(await group(page, 'sex').isVisible(), false)
  const provider = group(page, 'provider')
  await provider.locator('input[value=unknown]').check()
  await provider.locator('input[type=text]').fill('A company')
  assert.equal(await provider.locator('input:checked').count(), 0)
  await group(page, 'model').locator('input[type=text]').fill('A model')
  await group(page, 'model').locator('input[value=unknown]').check()
  assert.equal(await group(page, 'model').locator('input[type=text]').inputValue(), '')
  await group(page, 'version').locator('input[value=""]').check()
  await choose(page, 'initiative', 'own')
  await choose(page, first.id, 'unsure')
  await choose(page, 'development', 'no')
  await group(page, 'development').locator('[data-remove]').click()
  assert.equal(await group(page, 'development').locator('input:checked').count(), 0)
  await sendButton(page, 'first').click()
  await page.locator('[data-second]').waitFor()
  const [{entry}] = await calls()
  assert.deepEqual([entry.kind, entry.details, entry.answers], ['ai', {provider: 'A company', model: 'unknown', initiative: 'own'}, {[first.id]: 'unsure'}])
  await close()
})

each('each result of send has its message, the focus, and the same entry again', async () => {
  const names = {pause: 'shortPause', network: 'limitNetwork', survey: 'limitSurvey', closed: 'surveyClosed', paused: 'surveyPaused', again: 'sendAgain', outdated: 'outdated', unknown: 'notSure'}
  for (const lang of LANGS) {
    const results = [...Object.keys(names).map(result => ({result, retryAt: RETRY})), {result: 'something new'}, 'throw', null, undefined, {}, {result: 'toString'}, {result: '__proto__'}, {result: 'network'}, {result: 'survey', retryAt: 'soon'}, arrived]
    const want = [...Object.values(names), ...Array(7).fill('notSure'), 'limitNetwork', 'limitSurvey', 'firstArrived'], timed = Object.keys(names).length
    const {page, calls, close} = await open('open', lang, {results, timezoneId: 'Europe/Berlin'})
    await choose(page, first.id, 'yes_future')
    for (const [i, name] of want.entries()) {
      await sendButton(page, 'first').click()
      await page.waitForFunction(n => globalThis.surveyStandIn.calls.length === n && !document.querySelector('[data-said=first]').hidden, i + 1)
      const time = {en: /February 2 at 01:00\sAM/, de: /2\. Februar um 01:00/}[lang]
      assert.equal(await page.locator('[data-progress=first]').textContent(), '')
      const text = (await spoken(page, 'first'))[0], [start, end] = inWords(name, lang).split('{time}')
      if (end !== undefined && i >= timed) assert.equal(text, withoutTime(name, lang))
      else {
        assert.ok(text.startsWith(start) && text.endsWith(end ?? ''), `${name}: ${text}`)
        if (end !== undefined) assert.match(text, time)
      }
      assert.ok(await focused(said(page, 'first')), name)
      assert.equal(await page.locator('[data-second]').isVisible(), name === 'firstArrived')
      if (name !== 'firstArrived') assert.equal(await group(page, first.id).locator('input').first().isDisabled(), name !== 'outdated')
    }
    const all = await calls()
    // The same entry each time, except after the result that lets the answers be changed.
    assert.deepEqual(all.map(call => call.again), [false, ...all.slice(1).map((_, i) => i !== Object.keys(names).indexOf('outdated'))])
    await close()
  }
})

each('too long: refused before sending; after send says so, the answers can be changed and the entry is a new one', async () => {
  const {page, calls, close} = await open('open', 'en', {results: [{result: 'tooLong'}, arrived]})
  const field = group(page, 'reason').locator('textarea')
  await field.fill('x'.repeat(settings.reasonText))
  await field.evaluate(element => { element.value += 'x' })
  await sendButton(page, 'first').click()
  assert.equal(await group(page, 'reason').locator('.error').innerText(), own.tooLong.en)
  assert.equal(await field.getAttribute('aria-invalid'), 'true')
  assert.deepEqual(await calls(), [])
  await field.fill('short')
  await sendButton(page, 'first').click()
  await page.waitForFunction(() => !document.querySelector('[data-said=first]').hidden)
  assert.equal((await spoken(page, 'first'))[0], own.tooLong.en)
  assert.equal(await field.getAttribute('aria-invalid'), null)
  await field.fill('shorter')
  await sendButton(page, 'first').click()
  await page.locator('[data-second]').waitFor()
  const [one, two] = await calls()
  assert.notEqual(one.entry.id, two.entry.id)
  assert.equal(two.entry.answers.reason, 'shorter')
  await close()
})

each('out of date: the texts can be copied, and sending again without a change says the same', async () => {
  for (const lang of LANGS) {
    const {page, calls, close} = await open('open', lang, {results: [{result: 'outdated'}, {result: 'outdated'}]})
    const field = group(page, 'reason').locator('textarea')
    await field.fill('My own text')
    await choose(page, first.id, 'no')
    for (const count of [1, 2]) {
      await sendButton(page, 'first').click()
      await page.waitForFunction(n => globalThis.surveyStandIn.calls.length === n && !document.querySelector('[data-said=first]').hidden, count)
      assert.deepEqual(await spoken(page, 'first'), [own.outdated[lang]])
      assert.ok(await field.isEnabled())
      await field.press('ControlOrMeta+a')
      assert.equal(await field.evaluate(e => e.value.slice(e.selectionStart, e.selectionEnd)), 'My own text')
      assert.equal(await group(page, first.id).locator('input[value=no]').isChecked(), true)
    }
    const [one, two] = await calls()
    assert.deepEqual(one.entry.answers, two.entry.answers)
    assert.equal(await page.locator('[data-second]').isVisible(), false)
    await close()
  }
})

each('out of date: who changes a text and sends again hands over the new text as a new entry, in both parts', async () => {
  const {page, calls, close} = await open('open', 'en', {results: [{result: 'outdated'}, arrived, {result: 'outdated'}, arrived]})
  const field = group(page, 'reason').locator('textarea')
  await field.fill('Old text')
  await sendButton(page, 'first').click()
  await said(page, 'first').waitFor()
  await field.fill('New text')
  await sendButton(page, 'first').click()
  await page.locator('[data-second]').waitFor()
  await choose(page, 'view_changed', 'no')
  await sendButton(page, 'second').click()
  await said(page, 'second').waitFor()
  await choose(page, 'view_changed', 'unsure')
  await sendButton(page, 'second').click()
  await page.locator('[data-links]').waitFor()
  const all = await calls()
  assert.deepEqual(all.map(call => call.entry.answers), [{reason: 'Old text'}, {reason: 'New text'}, {view_changed: 'no'}, {view_changed: 'unsure'}])
  assert.deepEqual(all.map(call => call.again), [false, false, false, false])
  assert.equal(new Set(all.map(call => call.entry.id)).size, 4)
  await close()
})

each('a second press while sending does nothing', async () => {
  const {page, calls, close} = await open('open', 'en', {results: [arrived]})
  await choose(page, first.id, 'no')
  await sendButton(page, 'first').evaluate(button => { button.click(); button.click() })
  await page.locator('[data-second]').waitFor()
  assert.equal((await calls()).length, 1)
  await close()
})

const toSecond = async (state, lang, results, more = {}) => {
  const all = await open(state, lang, {results: [arrived, ...results], ...more})
  await choose(all.page, 'kind', 'ai')
  await choose(all.page, first.id, 'no')
  await sendButton(all.page, 'first').click()
  await all.page.locator('[data-second]').waitFor()
  return all
}

each('second part: skipped, the focus goes to the links and nothing more is handed over', async () => {
  for (const lang of LANGS) {
    const {page, calls, close} = await toSecond('open', lang, [])
    assert.equal((await spoken(page, 'first'))[0], messages.firstArrived[lang])
    await said(page, 'first').locator('a').click()
    assert.ok(await focused(page.locator('[data-second] h2')))
    assert.equal(await page.locator('[data-links]').isVisible(), false)
    await page.locator('[data-skip]').click()
    assert.ok(await focused(page.locator('[data-links] h2')))
    assert.equal(await page.locator('form[data-form]:visible').count(), 0)
    assert.equal((await calls()).length, 1)
    await close()
  }
})

each('second part: empty is refused, half filled and full are sent, with a new ID and nothing of the first part', async () => {
  for (const answers of [{view_changed: 'other_way'}, {presentation_read: 'part', view_changed: 'no'}]) {
    const {page, calls, close} = await toSecond('open', 'de', [{result: 'network', retryAt: RETRY}, {result: 'unknown'}, arrived])
    await sendButton(page, 'second').click()
    assert.equal((await spoken(page, 'second'))[0], own.secondEmpty.de)
    assert.equal((await calls()).length, 1)
    for (const [id, value] of Object.entries(answers)) await choose(page, id, value)
    await sendButton(page, 'second').click()
    await page.waitForFunction(() => globalThis.surveyStandIn.calls.length === 2 && !document.querySelector('[data-said=second]').hidden)
    const said2 = await spoken(page, 'second')
    assert.equal(said2[0], messages.secondNotStored.de)
    assert.ok(said2[1].startsWith(messages.limitNetwork.de.split('{time}')[0]))
    assert.equal(await page.locator('[data-links]').isVisible(), false)
    await sendButton(page, 'second').click()
    await page.waitForFunction(() => globalThis.surveyStandIn.calls.length === 3 && !document.querySelector('[data-said=second]').hidden)
    assert.deepEqual(await spoken(page, 'second'), [messages.notSure.de])
    await sendButton(page, 'second').click()
    await page.locator('[data-links]').waitFor()
    assert.deepEqual(await spoken(page, 'second'), [messages.secondArrived.de])
    assert.ok(await focused(said(page, 'second')))
    const [one, two, three, four] = await calls()
    assert.deepEqual({...two.entry, id: ''}, {id: '', part: 2, kind: 'ai', answers})
    assert.notEqual(one.entry.id, two.entry.id)
    assert.deepEqual([two.again, three.again, four.again], [false, true, true])
    assert.equal(await page.locator('form[data-form]:visible').count(), 0)
    await close()
  }
})

each('second part: each result has its message, and none speaks of the first answers as if they were lost', async () => {
  const wanted = lang => ({tooLong: [], outdated: [], pause: [inWords('shortPause', lang)], closed: [], paused: [], again: [own.secondAgain[lang]],
    network: [withoutTime('limitNetwork', lang)], survey: [withoutTime('limitSurvey', lang)]})
  for (const lang of LANGS) for (const [result, more] of Object.entries(wanted(lang))) {
    const {page, close} = await toSecond('open', lang, [{result}])
    await choose(page, 'view_changed', 'no')
    await sendButton(page, 'second').click()
    await said(page, 'second').waitFor()
    assert.deepEqual(await spoken(page, 'second'), [messages.secondNotStored[lang], ...more], result)
    await close()
  }
})

each('skipping also takes the message of the second part away', async () => {
  const {page, close} = await toSecond('open', 'en', [])
  await sendButton(page, 'second').click()
  assert.ok(await said(page, 'second').isVisible())
  await page.locator('[data-skip]').click()
  assert.equal(await said(page, 'second').isVisible(), false)
  await close()
})

each('the timeline is not recommended before the end, and its link opens a new tab', async () => {
  const {page, close} = await toSecond('open', 'en', [arrived])
  const links = page.locator('[data-survey] a[href*="timeline"]')
  assert.equal(await links.count(), 1)
  assert.equal(await links.isVisible(), false)
  await choose(page, 'presentation_read', 'yes')
  assert.equal(await links.isVisible(), false)
  await sendButton(page, 'second').click()
  await links.waitFor()
  assert.equal(await links.getAttribute('target'), '_blank')
  await close()
})

each('the other language in the middle, and the back button: nothing is carried over and nothing stays', async () => {
  const {page, calls, close} = await open('open', 'en', {results: [arrived]})
  const before = await stored(page)
  await choose(page, 'kind', 'human')
  await choose(page, first.id, 'no')
  await group(page, 'reason').locator('textarea').fill('A reason')
  await page.goto(`${ORIGIN}/de/survey.html`)
  await page.locator('[data-missing]').first().waitFor({state: 'detached'})
  assert.equal(await page.locator('input:checked').count(), 0)
  await page.goBack()
  await page.locator('[data-missing]').first().waitFor({state: 'detached'})
  assert.equal(await page.locator('[data-survey] input:checked').count(), 0)
  assert.equal(await group(page, 'reason').locator('textarea').inputValue(), '')
  assert.equal(await group(page, 'age').isVisible(), false)
  await choose(page, first.id, 'no')
  await sendButton(page, 'first').click()
  await page.locator('[data-second]').waitFor()
  assert.equal((await calls()).length, 1)
  assert.deepEqual(await stored(page), before)
  await close()
})

const isEmpty = async (page, lang) => {
  assert.equal(await page.locator('[data-form=first]').isVisible(), true)
  assert.equal(await page.locator('[data-second]').isVisible(), false)
  assert.equal(await page.locator('[data-links]').isVisible(), false)
  assert.equal(await page.locator('[data-survey] input:checked').count(), 0)
  assert.deepEqual(await page.locator('[data-survey] :is(input[type=text], textarea, select)').evaluateAll(all => all.filter(e => e.value).length), 0)
  assert.equal(await group(page, 'age').isVisible(), false)
  for (const part of ['first', 'second']) {
    assert.equal(await said(page, part).isVisible(), false)
    assert.equal(await said(page, part).textContent(), '')
    assert.equal(await page.locator(`[data-progress=${part}]`).textContent(), '')
    assert.equal(await sendButton(page, part).isEnabled(), true)
  }
  assert.equal(await page.locator('[data-survey] fieldset :is(input, select, textarea):disabled').count(), 0)
  assert.equal(await page.locator('.error').count(), 0)
  assert.equal(await page.locator('[data-survey] details[open]').count(), 0)
}
// Leaves the page and comes back with the button of the browser, which has kept it.
const leaveAndComeBack = async (page, lang = 'en') => {
  await page.goto(`${ORIGIN}/${lang === 'en' ? 'de/' : ''}survey.html`)
  await page.goBack({waitUntil: 'commit'})
  await page.waitForFunction(() => globalThis.surveyKept !== undefined)
  assert.equal(await page.evaluate(() => globalThis.surveyKept), true, 'the browser has kept the page')
}

each('left while sending: the kept page is empty and stays so, however the sending ends', async () => {
  const ends = [...Object.keys(settings.page.results).map(result => ({result, retryAt: RETRY})), 'throw', null]
  for (const part of ['first', 'second']) for (const end of ends) {
    const {page, calls, close} = await open('open', 'en', {keeps: true, results: part === 'first' ? ['hold', arrived] : [arrived, 'hold', arrived]})
    await choose(page, 'kind', 'human')
    await choose(page, 'age', '30_44')
    await choose(page, first.id, 'no')
    await sendButton(page, 'first').click()
    if (part === 'second') {
      await page.locator('[data-second]').waitFor()
      await choose(page, 'view_changed', 'no')
      await sendButton(page, 'second').click()
    }
    await page.waitForFunction(() => globalThis.surveyStandIn.release)
    assert.equal(await page.locator(`[data-progress=${part}]`).innerText(), own.sending.en)
    for (const button of await page.locator('[data-send]:visible, [data-skip]:visible').all()) assert.equal(await button.isEnabled(), false)
    await leaveAndComeBack(page)
    await isEmpty(page)
    await page.evaluate(async how => {
      globalThis.surveyStandIn.release(how)
      await new Promise(done => setTimeout(done, 50))
    }, end)
    await isEmpty(page)
    await choose(page, first.id, 'unsure')
    await sendButton(page, 'first').click()
    await page.locator('[data-second]').waitFor()
    const all = (await calls()).filter(call => call.entry.part === 1), [one, two] = all
    assert.equal(all.length, 2)
    assert.notEqual(one.entry.id, two.entry.id)
    assert.deepEqual([two.again, two.entry.kind, two.entry.answers], [false, 'none', {[first.id]: 'unsure'}])
    await close()
  }
})

each('a page that the browser has kept begins again with the empty survey', async () => {
  const stages = {
    answered: async () => {},
    refused: async page => { await choose(page, first.id, 'no'); await group(page, first.id).locator('[data-remove]').click(); await sendButton(page, 'first').click() },
    'not sure': async page => { await choose(page, first.id, 'no'); await sendButton(page, 'first').click(); await said(page, 'first').waitFor() },
    'second part': async page => { await stages['not sure'](page); await sendButton(page, 'first').click(); await choose(page, 'view_changed', 'no') },
    skipped: async page => { await stages['second part'](page); await page.locator('[data-skip]').click() },
    sent: async page => { await stages['second part'](page); await sendButton(page, 'second').click(); await page.locator('[data-links]').waitFor() },
  }
  for (const [stage, go] of Object.entries(stages)) {
    const {page, calls, close} = await open('open', 'en', {keeps: true, results: [{result: 'unknown'}, arrived, arrived, arrived]})
    await page.locator('[data-survey] details').evaluateAll(all => all.forEach(e => { e.open = true }))
    await choose(page, 'kind', 'human')
    await group(page, 'reason').locator('textarea').fill(stage === 'refused' ? '' : 'A reason')
    await go(page)
    await leaveAndComeBack(page)
    await isEmpty(page)
    assert.equal(await page.evaluate(() => scrollY), 0, stage)
    const before = (await calls()).length
    await page.evaluate(() => { globalThis.surveyStandIn.results = [{result: 'arrived'}] })
    await choose(page, first.id, 'unsure')
    await sendButton(page, 'first').click()
    await page.locator('[data-second]').waitFor()
    const last = (await calls())[before]
    assert.deepEqual([last.again, last.entry.kind, last.entry.answers], [false, 'none', {[first.id]: 'unsure'}])
    await close()
  }
})

each('a finished part keeps nothing in its hidden form', async () => {
  const {page, close} = await toSecond('open', 'en', [arrived])
  const chosenIn = part => page.locator(`[data-form=${part}] input:checked`).count()
  assert.equal(await chosenIn('first'), 0)
  await choose(page, 'view_changed', 'no')
  await sendButton(page, 'second').click()
  await page.locator('[data-links]').waitFor()
  assert.equal(await chosenIn('second'), 0)
  assert.deepEqual(await page.locator('[data-for]').evaluateAll(all => all.filter(e => !e.hidden).map(e => e.dataset.for)), ['human ai none'])
  await close()
})

each('a jump inside the page leaves no trace in the address, shows its aim and does not cost a press of "back"', async () => {
  const {page, context, close} = await toSecond('open', 'en', [])
  const clean = `${ORIGIN}/survey.html`
  const inSight = async place => {
    assert.ok(await focused(place))
    const {top, bottom} = await place.evaluate(e => e.getBoundingClientRect())
    assert.ok(top >= 0 && top < SIZES[0].height && bottom > 0, `at ${top}`)
  }
  await page.evaluate(() => scrollTo(0, document.body.scrollHeight))
  await said(page, 'first').locator('a').evaluate(e => e.click())
  await inSight(page.locator('[data-second] h2'))
  for (const number of [1, 8]) {
    await page.locator('[data-second] h2').evaluate(e => e.scrollIntoView())
    const link = page.locator(`[data-second] a[href$="#aa-survey-source-${number}"]`)
    await link.click()
    await inSight(page.locator(`#aa-survey-source-${number}`))
    await link.click({button: 'middle'})
    assert.equal(page.url(), clean)
  }
  assert.equal(context.pages().length, 1)
  await page.goBack()
  assert.notEqual(page.url(), clean)
  await close()
})

each('a fragment in the address goes away at the start, and the rest of the address and the history stay', async () => {
  for (const state of ['preview', 'open']) for (const lang of LANGS) for (const hash of ['#aa-survey-source-3', '#aa-survey-presentation', '#']) {
    const {page, close} = await open(state, lang, {hash})
    assert.equal(page.url(), `${ORIGIN}/${lang === 'en' ? '' : 'de/'}survey.html`)
    assert.deepEqual(await page.evaluate(() => [history.length, history.state]), [2, null])
    await close()
  }
})

each('a fragment that came later goes away when somebody leaves, and the rest of the address stays', async () => {
  const {page, close} = await open('open', 'en', {keeps: true})
  await page.evaluate(() => history.replaceState({own: 1}, '', '?a=1#aa-survey-source-3'))
  await leaveAndComeBack(page)
  assert.equal(await page.evaluate(() => document.URL), `${ORIGIN}/survey.html?a=1`)
  assert.equal(page.url(), `${ORIGIN}/survey.html?a=1`)
  assert.deepEqual(await page.evaluate(() => history.state), {own: 1})
  await isEmpty(page)
  await close()
})

each('each source leads back to the number from which one came, with the keyboard too, and otherwise to the title of the part', async () => {
  for (const lang of LANGS) for (const size of [SIZES[0], SIZES[2]]) {
    const {page, close} = await toSecond('open', lang, [], {size, keeps: true})
    const clean = page.url(), title = page.locator('[data-second] h2')
    const back = number => page.locator(`#aa-survey-source-${number}`).getByRole('link', {name: own.backToText[lang], exact: true})
    const number = n => page.locator(`[data-second] p a[href$="#aa-survey-source-${n}"]`)
    // Really to be seen, not below the menu of the website
    const seen = async place => {
      assert.ok(await focused(place))
      assert.ok(await place.evaluate(e => {
        const {left, top, width, height} = e.getBoundingClientRect()
        return e.contains(document.elementFromPoint(left + Math.min(width, 20) / 2, top + height / 2))
      }))
    }
    assert.equal(await page.locator('.sources li').count(), texts.presentation.sources.length)
    for (const n of texts.presentation.sources.keys()) {
      assert.equal(await back(n + 1).count(), 1)
      await back(n + 1).click()
      await seen(title)
    }
    for (const n of [3, 8, 1]) {
      await number(n).focus()
      await page.keyboard.press('Enter')
      assert.ok(await focused(page.locator(`#aa-survey-source-${n}`)))
      for (let i = 0; i < 3 && !await focused(back(n)); i++) await page.keyboard.press('Tab')
      await page.keyboard.press('Enter')
      await seen(number(n))
    }
    // Two numbers that lead to the same source: the one that was used last counts.
    await number(5).evaluate(e => e.after(' ', Object.assign(e.cloneNode(true), {id: 'another'})))
    for (const which of ['last', 'first']) {
      await number(5)[which]().click()
      await back(5).click()
      await seen(number(5)[which]())
    }
    // A press with the middle button goes nowhere, so nobody came from there.
    await number(5).last().click({button: 'middle'})
    await back(5).click()
    await seen(number(5).first())
    // Nobody has come to this one, although others have been used.
    await back(2).click()
    await seen(title)
    assert.equal(page.url(), clean)
    // After leaving, the way is forgotten.
    await leaveAndComeBack(page, lang)
    await page.evaluate(() => { globalThis.surveyStandIn.results = [{result: 'arrived'}] })
    await choose(page, first.id, 'no')
    await sendButton(page, 'first').click()
    await page.locator('[data-second]').waitFor()
    await back(3).click()
    await seen(title)
    await close()
  }
})

each('the survey has no links of Quarto beside its titles', async () => {
  for (const state of ['preview', 'open']) for (const lang of LANGS) {
    const {page, close} = await open(state, lang)
    assert.equal(await page.locator('.anchorjs-link').count(), 0)
    await close()
  }
})

each('without the script nothing can be sent, and the page says so', async () => {
  for (const [state, options] of [['open', {without: ['survey-2027.js']}], ['open', {without: ['seal.js']}], ['open', {javaScriptEnabled: false}], ['preview', {without: ['survey-2027.js']}]]) for (const lang of LANGS) {
    const {page, requests, context} = await open(state, lang, options)
    const missing = page.locator('[data-missing]')
    await missing.first().waitFor()
    const name = state === 'preview' ? 'previewMissing' : 'scriptMissing'
    assert.deepEqual(await missing.allInnerTexts(), [own[name][lang], own[name][lang]])
    for (const button of await page.locator('[data-survey] button').all()) assert.ok(await button.isDisabled())
    await choose(page, first.id, 'no')
    const loaded = requests.length
    await page.keyboard.press('Enter')
    await page.waitForTimeout(200)
    assert.equal(requests.length, loaded)
    assert.equal(page.url(), `${ORIGIN}/${lang === 'en' ? '' : 'de/'}survey.html`)
    await context.close()
  }
})

each('all pictures load with the page, and none later, whoever answers and however far somebody comes', async () => {
  for (const lang of LANGS) for (const kind of ['', 'human', 'ai']) {
    const {page, requests, close} = await open('preview', lang, {size: {width: 390, height: 800}})
    const loaded = requests.length
    assert.equal(requests.filter(line => /survey-2027-.*\.webp$/.test(line)).length, settings.page.pictures.of.length)
    if (kind) await choose(page, 'kind', kind)
    const height = await page.evaluate(() => document.documentElement.scrollHeight)
    for (let top = 0; top < height; top += 800) {
      await page.evaluate(top => scrollTo({top, behavior: 'instant'}), top)
      await page.waitForTimeout(30)
    }
    assert.deepEqual(requests.slice(loaded), [], `${lang} ${kind}`)
    await close()
  }
})

each('the preview says that it is one, asks for no code that sends, and sends nothing', async () => {
  for (const lang of LANGS) {
    const {page, requests, calls, close} = await open('preview', lang)
    const notes = page.locator('.preview:visible')
    assert.deepEqual(await notes.allInnerTexts(), [own.previewTop[lang], own.previewButton[lang]])
    assert.equal(await sendButton(page, 'first').innerText(), own.previewSend[lang])
    const loaded = requests.length
    assert.deepEqual(requests.filter(line => !line.startsWith(`GET ${ORIGIN}/`) || /seal|functions|\/api\//.test(line)), [])
    await choose(page, first.id, 'no')
    await sendButton(page, 'first').click()
    assert.equal((await spoken(page, 'first'))[0], own.previewFirst[lang])
    assert.ok(await focused(said(page, 'first')))
    await choose(page, 'presentation_read', 'no')
    await sendButton(page, 'second').click()
    assert.deepEqual(await spoken(page, 'second'), [own.previewSecond[lang]])
    assert.equal(await page.locator('[data-links]').isVisible(), true)
    assert.equal(requests.length, loaded)
    assert.deepEqual(await calls(), [])
    await close()
  }
})

each('the open page never speaks of a preview', async () => {
  const {page, close} = await open('open', 'en')
  assert.equal(await page.locator('.preview').count(), 0)
  assert.equal(await sendButton(page, 'first').innerText(), own.send.en)
  await close()
})

each('keyboard and screen reader', async () => {
  for (const lang of LANGS) {
    const {page, calls, close} = await open('open', lang, {results: [arrived], size: SIZES[2]})
    for (const q of [texts.first, ...texts.questions, ...texts.details.groups[2].questions]) {
      const name = new RegExp(q.text[lang].replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$')
      assert.equal(await page.getByRole('group', {name}).count(), 1, q.id)
    }
    assert.equal(await page.getByRole('textbox', {name: texts.questions[11].text[lang]}).count(), 1)
    // From the first choice to the button with the keyboard alone
    await group(page, first.id).locator('input').first().focus()
    await page.keyboard.press('Space')
    await page.keyboard.press('ArrowDown')
    assert.equal(await group(page, first.id).locator('input:checked').getAttribute('value'), first.choices[1].id)
    const outline = await group(page, first.id).locator('.choice:has(:checked)').evaluate(e => getComputedStyle(e).outlineStyle)
    assert.equal(outline, 'solid')
    for (let i = 0; i < 80 && !await focused(sendButton(page, 'first')); i++) await page.keyboard.press('Tab')
    await page.keyboard.press('Enter')
    await page.locator('[data-second]').waitFor()
    assert.ok(await focused(said(page, 'first')))
    await page.keyboard.press('Tab')
    await page.keyboard.press('Enter')
    assert.ok(await focused(page.locator('[data-second] h2')))
    assert.equal((await calls()).length, 1)
    await close()
  }
})

each('a field says its help and its error once, and "sending" can be announced', async () => {
  const {page, close} = await open('open', 'en')
  await choose(page, 'kind', 'ai')
  for (const id of ['reason', 'provider', 'model', 'version']) {
    const field = group(page, id).locator('input[type=text], textarea')
    const help = await field.getAttribute('aria-describedby')
    assert.equal(await page.locator(`#${help}`).isVisible(), true)
    if (id !== 'reason') assert.equal(await page.locator(`#${help}`).innerText(), own.shortHelp.en.replace('{shortText}', settings.shortText))
    assert.equal(await group(page, id).getAttribute('aria-describedby'), null)
    await field.evaluate(e => { e.value = 'x'.repeat(e.maxLength + 1) })
    await sendButton(page, 'first').click()
    assert.equal(await field.getAttribute('aria-describedby'), `${help} ${await group(page, id).locator('.error').getAttribute('id')}`)
    assert.equal(await group(page, id).getAttribute('aria-describedby'), null)
    await field.fill('')
  }
  const status = page.getByRole('status')
  assert.deepEqual(await status.evaluateAll(all => all.map(e => [e.dataset.progress, e.textContent, getComputedStyle(e).display, e.getBoundingClientRect().height])), [['first', '', 'block', 0], ['second', '', 'block', 0]],
    'the empty lines are there before their text')
  await close()
})

each('letters twice as large: nothing of the survey is cut or wider than the page', async () => {
  for (const lang of LANGS) for (const size of [SIZES[0], NARROW]) {
    const {page, close} = await open('open', lang, {size, results: [arrived]})
    await page.addStyleTag({content: 'html { font-size: 32px !important }'})
    const outside = () => page.locator('[data-survey] *').evaluateAll(all => all.filter(e => e.checkVisibility() && e.getBoundingClientRect().right > document.documentElement.clientWidth + 1).map(e => e.outerHTML.slice(0, 90)))
    await choose(page, 'kind', 'ai')
    assert.deepEqual(await outside(), [])
    await choose(page, first.id, 'no')
    await sendButton(page, 'first').click()
    await page.locator('[data-second]').waitFor()
    assert.deepEqual(await outside(), [])
    await close()
  }
})

// The lowest contrast of everything in the survey, at the place of the picture behind it that is worst for it.
const contrasts = page => page.evaluate(async () => {
  const root = document.querySelector('[data-survey]'), body = getComputedStyle(document.body)
  const pen = Object.assign(document.createElement('canvas'), {width: 1, height: 1}).getContext('2d', {willReadFrequently: true})
  const colour = text => {
    pen.clearRect(0, 0, 1, 1)
    pen.fillStyle = text
    pen.fillRect(0, 0, 1, 1)
    const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data
    return [r, g, b, a / 255]
  }
  const over = ([r, g, b, a], under) => [r, g, b].map((value, i) => value * a + under[i] * (1 - a))
  const light = rgb => rgb.map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0)
  // The picture, under the lightest shade that the theme lays over it
  const picture = new Image()
  picture.src = body.backgroundImage.match(/url\("([^"]+)"\)/)[1]
  await picture.decode()
  const canvas = Object.assign(document.createElement('canvas'), {width: picture.naturalWidth, height: picture.naturalHeight}), draw = canvas.getContext('2d')
  draw.drawImage(picture, 0, 0)
  const shade = body.backgroundImage.match(/rgba?\([^)]+\)/g).map(colour).sort((a, b) => a[3] - b[3])[0]
  const data = draw.getImageData(0, 0, canvas.width, canvas.height).data, seen = new Set()
  for (let i = 0; i < data.length; i += 4) seen.add((data[i] | 7) << 16 | (data[i + 1] | 7) << 8 | (data[i + 2] | 7))
  const places = [...seen].map(rgb => over(shade, [rgb >> 16, rgb >> 8 & 255, rgb & 255]))
  const layers = element => {
    const found = []
    for (let e = element; e !== document.body; e = e.parentElement) {
      const {backgroundColor} = getComputedStyle(e)
      if (colour(backgroundColor)[3]) found.unshift(backgroundColor)
    }
    return found
  }
  const known = new Map()
  // The colour on its own ground, against another ground
  const ratio = (front, own, ground) => {
    const key = [front, own, ground].join('|')
    if (!known.has(key)) {
      const lay = (place, list) => list.reduce((under, text) => over(colour2(text), under), place)
      known.set(key, Math.min(...places.map(place => {
        const a = light(over(colour2(front), lay(place, own))), b = light(lay(place, ground))
        return (Math.max(a, b) + .05) / (Math.min(a, b) + .05)
      }).reduce((least, r) => [Math.min(least[0], r)], [Infinity])))
    }
    return known.get(key)
  }
  const colours = new Map(), colour2 = text => colours.get(text) ?? colours.set(text, colour(text)).get(text)
  const found = {text: [], edge: []}
  const note = (kind, element, r) => found[kind].push([Math.round(r * 100) / 100, `${element.tagName}.${element.className} ${element.textContent.trim().slice(0, 30)}`])
  const visited = body.getPropertyValue('--clr-link-visited')
  for (const e of root.querySelectorAll('*')) {
    if (!e.checkVisibility() || e.matches('option, style, script')) continue
    const style = getComputedStyle(e), ground = layers(e)
    if (e.matches('select, input[type=text], textarea') || [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())) {
      note('text', e, ratio(style.color, ground, ground))
      if (e.closest('a')) note('text', e, ratio(visited, ground, ground))
    }
    if (e.matches('.choice, select, input[type=text], textarea, button')) {
      if (!parseFloat(style.borderTopWidth)) throw new Error('no border')
      note('edge', e, ratio(style.borderTopColor, ground, ground))
      note('edge', e, ratio(style.borderTopColor, ground, layers(e.parentElement)))
    }
  }
  for (const e of root.querySelectorAll('select, input[type=text], textarea, a, button, summary, .choice input, [tabindex="-1"]')) {
    if (!e.checkVisibility()) continue
    const before = document.activeElement
    e.focus({preventScroll: true})
    const ring = e.closest('.choice') ?? e, style = getComputedStyle(ring)
    if (style.outlineStyle !== 'solid' || parseFloat(style.outlineWidth) < 2) throw new Error(`no ring: ${e.outerHTML.slice(0, 90)}`)
    const ground = layers(ring.parentElement)
    note('edge', ring, ratio(style.outlineColor, ground, ground))
    before.focus({preventScroll: true})
  }
  const least = list => list.sort((a, b) => a[0] - b[0])[0]
  return {text: least(found.text), edge: least(found.edge), places: places.length, brightest: Math.max(...places.map(light))}
})

each('text, links, edges and the ring of the keyboard stand out, also at the brightest place of the picture', async t => {
  for (const [state, size] of [['preview', SIZES[0]], ['open', SIZES[2]]]) {
    const {page, close} = await open(state, 'de', {size, results: [arrived]})
    const look = async stage => {
      await page.keyboard.press('Shift')
      const {text, edge, places} = await contrasts(page)
      t.diagnostic(`${size.width} ${stage}: text ${text.join(' ')} | edge ${edge.join(' ')}`)
      assert.ok(places > 100, 'the picture has loaded')
      assert.ok(text[0] >= 4.5, `${stage}: ${text}`)
      assert.ok(edge[0] >= 3, `${stage}: ${edge}`)
    }
    await page.locator('details').evaluate(e => { e.open = true })
    await choose(page, 'kind', 'human')
    await sendButton(page, 'first').click()
    await look('refused, human')
    await choose(page, first.id, 'no')
    await choose(page, 'kind', 'ai')
    await look('answered, AI')
    await sendButton(page, 'first').click()
    await page.locator('[data-second]').waitFor()
    await look('second part')
    await page.locator('[data-skip]').click()
    await look('end')
    await close()
  }
})

each('on paper everything is dark on white, and the images are gone', async () => {
  for (const lang of LANGS) {
    const {page, close} = await open('open', lang, {size: LANDSCAPE, results: [arrived]})
    const weak = () => page.evaluate(() => {
      const pen = Object.assign(document.createElement('canvas'), {width: 1, height: 1}).getContext('2d', {willReadFrequently: true})
      const contrast = text => {
        pen.fillStyle = 'white'
        pen.fillRect(0, 0, 1, 1)
        pen.fillStyle = text
        pen.fillRect(0, 0, 1, 1)
        const light = [...pen.getImageData(0, 0, 1, 1).data].slice(0, 3).map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0)
        return 1.05 / (light + .05)
      }
      const seen = [...document.querySelectorAll('[data-survey] *')].filter(e => e.checkVisibility() && !e.matches('option, script, style'))
      const says = e => e.matches('select, input[type=text], textarea') || [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())
      return [getComputedStyle(document.body).backgroundImage, ...seen.filter(e => e.matches('img')
        || says(e) && contrast(getComputedStyle(e).color) < 4.5
        || e.matches('.choice, select, input[type=text], textarea, button') && contrast(getComputedStyle(e).borderTopColor) < 3
        || !['rgba(0, 0, 0, 0)', 'transparent'].includes(getComputedStyle(e).backgroundColor) && contrast(getComputedStyle(e).backgroundColor) > 1.1).map(e => e.outerHTML.slice(0, 80))]
    })
    await page.locator('details').evaluate(e => { e.open = true })
    await choose(page, 'kind', 'ai')
    await choose(page, first.id, 'no')
    await page.emulateMedia({media: 'print'})
    assert.deepEqual(await weak(), ['none'], lang)
    await page.emulateMedia({media: 'screen'})
    await sendButton(page, 'first').click()
    await page.locator('[data-second]').waitFor()
    await page.emulateMedia({media: 'print'})
    assert.deepEqual(await weak(), ['none'], lang)
    await close()
  }
})

each('letters twice as large: the footer is not wider than the page', async () => {
  const words = {en: ['View source', 'Edit this page', 'Report an issue', 'Cookie preferences'], de: ['Quellcode anzeigen', 'Seite editieren', 'Problem melden', 'Cookie-Einstellungen']}
  for (const lang of LANGS) for (const size of [SIZES[0], NARROW]) {
    const {page, close} = await open('preview', lang, {size})
    // The footer and the rules for its middle part, as Quarto makes them
    await page.addStyleTag({content: 'footer { margin: 0 -26px } .nav-footer { display: flex; flex-wrap: wrap; padding: 0 1em; font-size: .825em } .nav-footer-center { flex: 100%; text-align: center } .toc-actions ul { display: flex; list-style: none; padding-left: 2rem } .toc-actions li { padding-right: 1.5em }'})
    await page.evaluate(([link, ...items]) => document.body.insertAdjacentHTML('beforeend', `<footer><div class="nav-footer"><div class="nav-footer-center"><div class="toc-actions"><ul>${items.map(text => `<li><a href="#">${text}</a></li>`).join('')}</ul></div><a href="#">${link}</a></div></div></footer>`),
      [words[lang][3], ...words[lang].slice(0, 3)])
    const wide = () => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    const rows = () => page.locator('.toc-actions li').evaluateAll(all => new Set(all.map(e => e.getBoundingClientRect().top)).size)
    assert.deepEqual([await wide() <= 0, await rows()], [true, 1], `${lang} ${size.width}: normal letters`)
    await page.addStyleTag({content: 'html { font-size: 32px !important } .nav-footer { font-size: .825rem }'})
    assert.ok(await wide() <= 0, `${lang} ${size.width}: ${await wide()} px too wide`)
    await close()
  }
})

each('motion only if the system allows it', async () => {
  for (const [reducedMotion, moves] of [['reduce', false], ['no-preference', true]]) {
    const {page, close} = await open('open', 'en', {reducedMotion})
    const time = await page.locator('.choice').first().evaluate(e => getComputedStyle(e).transitionDuration)
    assert.equal(/[1-9]/.test(time), moves)
    await close()
  }
})

each('the marks have different lines', async () => {
  const {page, close} = await open('preview', 'en')
  const lines = await page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.mark')].map(e => [e.className, getComputedStyle(e).borderBottomStyle])))
  assert.deepEqual(Object.values(lines).sort(), ['dashed', 'dotted', 'double', 'solid'])
  await close()
})

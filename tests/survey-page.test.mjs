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
const SIZES = [{width: 390, height: 844}, {width: 820, height: 1180}, {width: 1280, height: 900}, {width: 1180, height: 820}]
const LANDSCAPE = SIZES[3]
const LANGS = ['en', 'de']
const TOUCH = 44
const texts = JSON.parse(readFileSync('data/survey-2027/questions.json'))
const settings = JSON.parse(readFileSync('configuration/survey-2027.json'))
const {proposed: own, messages} = texts
const TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.webp': 'image/webp', '.woff2': 'font/woff2', '.woff': 'font/woff', '.svg': 'image/svg+xml'}
const RETRY = '2027-02-02T00:00:00Z'
const shots = process.env.SURVEY_SHOTS
let site, browser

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
<style>:root{--clr-link:#8cb4ff;--clr-border:#777;--clr-panel:#333;--clr-panel-solid:#2b3035;--clr-text-main:#dce4eb;--clr-text-light:#e0e0e0;--radius:4px}
*{box-sizing:border-box}body{margin:0;padding:12px;background:#1a1a1a;color:#dce4eb;font:16px/1.5 sans-serif}a{color:#8cb4ff}</style></head>
<body><nav><a hreflang="en" href="/survey.html">English</a> <a hreflang="de" href="/de/survey.html">Deutsch</a></nav><main>${part}</main></body></html>`)
    }
  }
  for (const state of ['preview', 'open']) for (const lang of ['', 'de']) cpSync('js/survey-2027.js', join(site, state, lang, 'survey-2027.js'))
  for (const lang of ['', 'de']) cpSync('tests/survey-2027-stand-in.mjs', join(site, 'open', lang, 'seal.js'))
  browser = await chromium.launch()
})
after(async () => {
  await browser?.close()
  if (site) rmSync(site, {recursive: true})
})

const open = async (state, lang, {size = SIZES[0], results = [], without = [], ...more} = {}) => {
  const context = await browser.newContext({viewport: size, hasTouch: size.width < 1000, locale: lang, serviceWorkers: 'block', ...more})
  const requests = [], problems = []
  await context.route('**/*', route => {
    const url = new URL(route.request().url()), file = join(site, state, url.pathname)
    requests.push(`${route.request().method()} ${url.href}`)
    if (without.some(name => url.pathname.endsWith(name))) return route.abort()
    if (url.origin === ORIGIN && !(url.search && file.endsWith('.html')) && route.request().method() === 'GET' && existsSync(file)) return route.fulfill({body: readFileSync(file), contentType: TYPES[extname(file)] ?? 'text/plain'})
    problems.push(route.request().url())
    return route.fulfill({status: 404, body: ''})
  })
  await context.addInitScript(all => { globalThis.surveyStandIn = {results: all, calls: []} }, results)
  const page = await context.newPage()
  page.setDefaultTimeout(8000)
  page.on('pageerror', error => { if (!without.length) problems.push(error.message) })
  await page.goto(`${ORIGIN}/${lang === 'en' ? '' : lang + '/'}survey.html`)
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
      if (!shots || state !== 'preview' || size === LANDSCAPE && !/^[12]-/.test(name)) return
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

each('each question stands inside its frame, as far from the top as from the sides', async () => {
  for (const lang of LANGS) for (const size of SIZES) {
    const {page, close} = await open('preview', lang, {size})
    const found = await page.locator('fieldset:visible').evaluateAll(all => all.map(group => {
      const box = e => e.getBoundingClientRect(), frame = box(group), legend = group.querySelector('legend'), question = box(legend), next = box(legend.nextElementSibling)
      return {id: group.dataset.question, lines: Math.round(question.height / parseFloat(getComputedStyle(legend).lineHeight)), top: question.top - frame.top, left: question.left - frame.left,
        right: frame.right - question.right, below: next.top - question.bottom}
    }))
    assert.ok(found.length > texts.questions.length)
    if (size === SIZES[0]) assert.ok(found.some(one => one.lines > 1))
    for (const one of found) {
      assert.ok(one.top > 0 && Math.abs(one.top - one.left) <= 1 && Math.abs(one.left - one.right) <= 1 && one.below >= 0, `${lang} ${size.width} ${JSON.stringify(one)}`)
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
  const names = {pause: 'shortPause', network: 'limitNetwork', survey: 'limitSurvey', closed: 'surveyClosed', paused: 'surveyPaused', again: 'sendAgain', unknown: 'notSure'}
  for (const lang of LANGS) {
    const results = [...Object.keys(names).map(result => ({result, retryAt: RETRY})), {result: 'something new'}, 'throw', {result: 'network'}, arrived]
    const want = [...Object.values(names), 'notSure', 'notSure', 'sendAgain', 'firstArrived']
    const {page, calls, close} = await open('open', lang, {results, timezoneId: 'Europe/Berlin'})
    await choose(page, first.id, 'yes_future')
    for (const [i, name] of want.entries()) {
      await sendButton(page, 'first').click()
      await page.waitForFunction(n => globalThis.surveyStandIn.calls.length === n && !document.querySelector('[data-said=first]').hidden, i + 1)
      const time = {en: /February 2 at 01:00\sAM/, de: /2\. Februar um 01:00/}[lang]
      const text = (await spoken(page, 'first'))[0], [start, end] = messages[name][lang].replace('{burstSeconds}', settings.burstSeconds).split('{time}')
      assert.ok(text.startsWith(start) && text.endsWith(end ?? ''), `${name}: ${text}`)
      if (end !== undefined) assert.match(text, time)
      assert.ok(await focused(said(page, 'first')), name)
      assert.equal(await page.locator('[data-second]').isVisible(), name === 'firstArrived')
      if (name !== 'firstArrived') assert.ok(await group(page, first.id).locator('input').first().isDisabled())
    }
    const all = await calls()
    assert.deepEqual(all.map(call => call.again), [false, ...all.slice(1).map(() => true)])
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

each('a second press while sending does nothing', async () => {
  const {page, calls, close} = await open('open', 'en', {results: [arrived]})
  await choose(page, first.id, 'no')
  await sendButton(page, 'first').evaluate(button => { button.click(); button.click() })
  await page.locator('[data-second]').waitFor()
  assert.equal((await calls()).length, 1)
  await close()
})

const toSecond = async (state, lang, results) => {
  const all = await open(state, lang, {results: [arrived, ...results]})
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
    assert.equal(await page.locator('form[data-form]').count(), 0)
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
    assert.equal(await page.locator('form[data-form]').count(), 0)
    await close()
  }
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

each('a page that the browser keeps and shows again is empty', async () => {
  // The browser of the tests keeps no pages, so the test sends the event of leaving itself.
  const leave = page => page.evaluate(() => dispatchEvent(new PageTransitionEvent('pagehide', {persisted: true})))
  const {page, calls, close} = await open('open', 'en', {results: [{result: 'unknown'}, arrived]})
  await choose(page, 'kind', 'human')
  await choose(page, first.id, 'no')
  await sendButton(page, 'first').click()
  await page.waitForFunction(() => !document.querySelector('[data-said=first]').hidden)
  await leave(page)
  assert.equal(await page.locator('[data-survey] input:checked').count(), 0)
  assert.equal(await group(page, 'age').isVisible(), false)
  await choose(page, first.id, 'unsure')
  await sendButton(page, 'first').click()
  await page.locator('[data-second]').waitFor()
  const [one, two] = await calls()
  assert.notEqual(one.entry.id, two.entry.id)
  await choose(page, 'view_changed', 'no')
  await leave(page)
  assert.equal(await page.locator('form[data-form]').count(), 0)
  assert.equal(await page.locator('[data-links]').isVisible(), true)
  await close()
})

each('without the script nothing can be sent, and the page says so', async () => {
  for (const [state, options] of [['open', {without: ['survey-2027.js']}], ['open', {without: ['seal.js']}], ['open', {javaScriptEnabled: false}], ['preview', {without: ['survey-2027.js']}]]) for (const lang of LANGS) {
    const {page, requests, context} = await open(state, lang, options)
    const missing = page.locator('[data-missing]')
    await missing.first().waitFor()
    assert.deepEqual(await missing.allInnerTexts(), [own.scriptMissing[lang], own.scriptMissing[lang]])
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

each('the preview says that it is one, asks for no code that sends, and sends nothing', async () => {
  for (const lang of LANGS) {
    const {page, requests, calls, close} = await open('preview', lang)
    const notes = page.locator('.preview:visible')
    assert.deepEqual(await notes.allInnerTexts(), [own.previewTop[lang], own.previewButton[lang]])
    assert.equal(await sendButton(page, 'first').innerText(), own.previewSend[lang])
    const loaded = requests.length
    assert.equal(requests.filter(url => url.includes('seal')).length, 0)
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

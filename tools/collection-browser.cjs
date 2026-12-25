// node tools/collection-browser.cjs LIVE_FIXTURE OVERLAY SCREENSHOTS [chromium|firefox|webkit]
// The history page and the bibliography in the real page shell. All HTTP traffic is intercepted.
// LIVE_FIXTURE is a digest-verified local copy of the published files. Playwright is installed separately.
const playwright = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const [live, overlay, shots, engine = 'chromium'] = process.argv.slice(2);
const root = 'http://127.0.0.1:39188';
const WIDTHS = [360, 390, 768, 1440];
const LANGS = {de: '/de/', en: '/'};
let browser, count = 0;
const ok = text => { count++; console.log('ok', text); };
fs.mkdirSync(shots, {recursive: true});

async function open(lang, name, width, {js = true, hash = '', agree = js} = {}) {
  const context = await browser.newContext({locale: lang === 'de' ? 'de-DE' : 'en-GB', viewport: {width, height: width < 800 ? 844 : 900},
    javaScriptEnabled: js, hasTouch: width < 800, reducedMotion: 'reduce', serviceWorkers: 'block'});
  const problems = [];
  await context.route('**/*', route => {
    const request = route.request(), url = new URL(request.url());
    const file = url.pathname.endsWith('/') ? url.pathname + 'index.html' : url.pathname;
    if (url.origin === root && request.method() === 'GET' && !file.includes('..') && !file.includes('/.'))
      for (const dir of [overlay, live]) if (fs.existsSync(path.join(dir, file))) return route.fulfill({path: path.join(dir, file)});
    problems.push('blocked ' + request.url());
    return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  page.on('pageerror', e => problems.push('error ' + e.message));
  page.on('console', m => { if (['error', 'warning'].includes(m.type())) problems.push('console ' + m.text()); });
  await page.goto(root + LANGS[lang] + name + '.html' + hash);
  await page.evaluate(() => document.fonts.ready);
  if (agree) await page.locator('.cc-nb-okagree').click();
  if (js) await page.waitForTimeout(300);  // the site sets its scroll offset after 250 ms
  return {page, problems, close: async what => { assert.deepEqual(problems, [], what); await context.close(); }};
}
const shot = (page, name, fullPage = false) => page.screenshot({path: path.join(shots, name + '.png'), fullPage});
const noOverflow = async (page, what) => {
  const [size, width] = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
  assert.ok(size <= width, `${what}: page is ${size} px wide in ${width}`);
};

/* Lowest contrast of all visible text, over a picture that is black or, under the dark layers, light grey. */
const contrast = page => page.evaluate(() => {
  const parse = s => { const m = (s.match(/[\d.]+/g) || [0, 0, 0, 0]).map(Number); return [m[0], m[1], m[2], m[3] ?? 1]; };
  const lum = c => { const f = c.slice(0, 3).map(v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]; };
  let low = [99];
  const walk = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const e = walk.currentNode.parentElement;
    if (!walk.currentNode.data.trim() || !e.checkVisibility() || e.closest('.sr, title, .drawing')) continue;
    const style = getComputedStyle(e), chain = [];
    for (let n = e; n && n !== document.body; n = n.parentElement) chain.unshift(parse(getComputedStyle(n).backgroundColor));
    for (const base of [0, 60]) {
      let back = [base, base, base];
      for (const c of chain) back = back.map((v, i) => v * (1 - c[3]) + c[i] * c[3]);
      const a = lum(parse(e.closest('svg') ? style.fill : style.color)), b = lum(back);
      const ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
      if (ratio < low[0]) low = [ratio, e.getAttribute('class') || e.tagName, walk.currentNode.data.slice(0, 40)];
    }
  }
  return low;
});
const small = page => page.evaluate(() => [...document.querySelectorAll('main a:not(svg a), main button, main summary, main input, main select')]
  .filter(e => e.checkVisibility() && !e.closest('p, .src, .rel, .said, .langs, td:not(.work, [data-l]), .csl-entry'))  // links inside running text are exempt
  .filter(e => { const r = e.getBoundingClientRect(); return r.width < 24 || r.height < 24; }).map(e => e.textContent.slice(0, 40)));

/* Pairs of visible labels (and labels against foreign marks) that touch. */
const collisions = (page, scope, texts, marks) => page.evaluate(([scope, texts, marks]) => {
  const out = [];
  for (const area of document.querySelectorAll(scope)) {
    const see = s => s ? [...area.querySelectorAll(s)].filter(n => n.getClientRects().length && n.getBoundingClientRect().width) : [];
    const box = n => { const r = n.getBoundingClientRect(); return n.tagName === 'text' ? {l: r.left + 1, r: r.right - 1, t: r.top + r.height * .2, b: r.bottom - r.height * .2} : {l: r.left, r: r.right, t: r.top, b: r.bottom}; };
    const T = see(texts), M = see(marks);
    const hit = (a, b) => a.l < b.r && a.r > b.l && a.t < b.b && a.b > b.t;
    T.forEach((a, i) => {
      for (const c of T.slice(i + 1)) if (hit(box(a), box(c))) out.push([a.textContent, c.textContent]);
      for (const m of M) if (hit(box(a), box(m))) out.push([a.textContent, 'mark']);
      const r = a.getBoundingClientRect();
      if (r.left < -.5 || r.right > innerWidth + .5) out.push([a.textContent, 'leaves the window']);
    });
  }
  return out;
}, [scope, texts, marks]);
const free = (page, selector) => page.evaluate(s => {  // the target is in view and nothing of the site or the filter covers it
  const r = document.querySelector(s).getBoundingClientRect(), covers = [...document.querySelectorAll('#quarto-header, .filter')].map(n => n.getBoundingClientRect());
  return r.top >= Math.max(...covers.filter(c => c.top < 200).map(c => c.bottom), 0) - 1 && r.top < innerHeight - 40;
}, selector);

async function shell(lang, width, name) {
  const what = `${name} ${lang} ${width}`, {page, close} = await open(lang, name, width);
  const other = lang === 'de' ? 'en' : 'de';
  if (width < 992) { await page.locator('.navbar-toggler').click(); await page.waitForTimeout(400); }
  const link = page.locator('.dropdown:has(.bi-globe) .dropdown-item');
  assert.equal(await link.evaluate(a => a.pathname), LANGS[other] + name + '.html');
  const active = await page.locator('#quarto-header .nav-link.active').evaluateAll(list => list.map(n => n.textContent.trim()));
  assert.deepEqual(active, [name === 'events' ? (lang === 'de' ? 'Zeitlinien' : 'Timelines') : (lang === 'de' ? 'Bibliographie' : 'Bibliography')]);
  await page.locator('.nav-link:has(.bi-globe)').click();
  await link.click();
  await page.waitForURL(root + LANGS[other] + name + '.html');
  assert.equal(await page.evaluate(() => localStorage.getItem('aaLangPref')), other);
  assert.equal(await page.locator('main h1').count(), 1);
  assert.ok(await page.locator('footer a[href*="creativecommons"]').count());
  await close(what); ok(what + ': menu and language switch');
}

async function history(lang, width, js) {
  const what = `events ${lang} ${width} ${js ? 'script' : 'no script'}`, {page, close} = await open(lang, 'events', width, {js});
  await noOverflow(page, what);
  assert.equal(await page.locator('.map:visible .star').count(), 90);
  assert.equal(await page.locator('.map:visible .edge').count(), 60);
  assert.equal(await page.locator('.entry').count(), 90);
  assert.equal(await page.locator('.saying').count(), 58);
  assert.equal(await page.locator('.entry[open], .era[open], .person[open], .info[open]').count(), 0);
  assert.equal(await page.locator('.filter').isVisible(), js);
  if (js) await shot(page, `events-${lang}-${width}-first`);
  else {
    assert.ok(await page.locator('noscript a[hreflang], a[href$=".md"]').first().isVisible());
    await page.locator('.map:visible [data-star=transformer] .globe').click();
    assert.ok(page.url().endsWith('#e-transformer'));
    assert.ok(await page.locator('#e-transformer').isVisible());
    await page.locator('.voices a').first().click();
    assert.ok(await page.locator('#s-asimov-garden-robots-1964').isVisible());
  }
  await close(what); ok(what);
}

async function historyOpen(lang, width) {
  const what = `events ${lang} ${width}`, {page, close} = await open(lang, 'events', width);
  assert.deepEqual(await collisions(page, '.map', '.name, .track, .tick, .era-name', '.globe'), [], what + ' network');
  await page.locator('.others').evaluate(n => { n.open = true; });
  assert.deepEqual(await collisions(page, '.lane .ruler', 'text', ''), [], what + ' ruler');
  assert.deepEqual(await collisions(page, '.person > summary', '.goal', '.ball, .hollow, .full, .cross'), [], what + ' lane');
  await page.evaluate(() => document.querySelectorAll('main details').forEach(d => { d.open = true; }));
  assert.deepEqual(await collisions(page, '.series, .axis, .spot', '.pname-svg, .scale, .tick, .marks text', '.marks circle, .marks path, .point'), [], what + ' curve');
  await noOverflow(page, what + ' all open');
  // no gap next to an opened box: every entry takes the whole row
  const rows = await page.evaluate(() => [...document.querySelectorAll('.entries')].flatMap(g => [...g.children].map(n => Math.round(g.clientWidth - n.offsetWidth))));
  assert.ok(rows.every(n => n === 0), what + ' gap');
  assert.deepEqual(await small(page), [], what + ' targets');
  const near = await page.evaluate(() => {
    const c = [...document.querySelectorAll('.star .globe')].filter(n => n.getClientRects().length).map(n => { const r = n.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, n.closest('.star').dataset.star]; });
    return c.flatMap((a, i) => c.slice(i + 1).filter(d => Math.hypot(a[0] - d[0], a[1] - d[1]) < 24).map(d => [a[2], d[2]]));
  });
  assert.deepEqual(near, [], what + ' spheres');
  // the styles of the site and the page leave the graphics as they were drawn
  const changed = await page.evaluate(() => [...document.querySelectorAll('.drawing text')].filter(t => {
    const c = getComputedStyle(t), a = n => t.getAttribute(n), box = t.getBBox(), view = t.closest('svg').viewBox.baseVal;
    return c.fontSize !== a('font-size') + 'px' || c.fontWeight !== (a('font-weight') || '400') || c.textAnchor !== (a('text-anchor') || 'start') ||
      !c.fontFamily.startsWith('Roboto') || c.letterSpacing !== 'normal' || box.x < 0 || box.x + box.width > view.width;
  }).map(t => t.textContent));
  assert.deepEqual(changed, [], what + ' graphics');
  assert.equal(await page.locator('.drawing > svg[role=img]').count(), 148);
  const low = await contrast(page);
  assert.ok(low[0] >= 4.5, what + ' contrast ' + low);
  if (width === 1440 || width === 390) await shot(page, `events-${lang}-${width}-open`, false);
  await close(what); ok(`${what}: labels, targets, contrast ${low[0].toFixed(1)}, everything open`);
}

async function historyUse(lang, width) {
  const what = `events ${lang} ${width}`, {page, close} = await open(lang, 'events', width);
  const star = page.locator('.map:visible [data-star=transformer]');
  const click = l => width < 800 ? l.tap() : l.click();
  if (width < 1100) {  // long lines show only their ends until a sphere is chosen
    assert.ok(await page.locator('.map.phone .ends').count() > 5);
    assert.equal(await page.locator('.map.phone .whole:visible').count(), 0);
  }
  await click(star.locator('.globe'));
  assert.ok(await page.locator('.peek').isVisible());
  assert.equal(await page.locator('.map:visible .prev').count(), 2);
  assert.equal(await page.locator('.map:visible .next').count(), 11);
  if (width < 1100) assert.ok(await page.locator('.map.phone .on .whole:visible').count() > 0);
  assert.ok(await page.evaluate(() => { const a = document.querySelector('.star.on .globe').getBoundingClientRect(), c = document.querySelector('.peek').getBoundingClientRect(); return a.bottom < c.top || a.top > c.bottom || a.left > c.right; }), what + ' panel covers the chosen sphere');
  await shot(page, `events-${lang}-${width}-focus`);
  await page.locator('.peek .go button').first().click();
  assert.equal(await page.locator('.star.on').getAttribute('data-star'), 'attention');
  await page.keyboard.press('Escape');
  assert.ok(await page.locator('.peek').isHidden());
  await star.focus(); await page.keyboard.press('Enter');
  assert.equal(await page.locator('.star.on').getAttribute('data-star'), 'transformer');
  await page.keyboard.press('ArrowRight');
  assert.equal(await page.locator('.star.on').getAttribute('data-star'), 'gender-shades');
  await page.locator('.peek p a').click();
  assert.ok(await free(page, '#e-gender-shades'), what + ' entry in view');
  assert.ok(await page.evaluate(() => document.activeElement.closest('.entry')?.querySelector('#e-gender-shades') !== null));
  for (const [n, id] of ['isaac-asimov', 'ray-kurzweil', 'demis-hassabis', 'elon-musk', 'daniel-kokotajlo', 'ben-goertzel'].entries()) {
    await page.locator('.voices a').nth(n).click();
    assert.ok(await page.locator('#v-' + id).isVisible() && await free(page, '#p-' + id), `${what} ${id}`);
  }
  await shot(page, `events-${lang}-${width}-goertzel`);
  const buttons = page.locator('.filter button');
  for (let i = 5; i >= 0; i--) {
    await buttons.nth(i).focus(); await page.keyboard.press('Space');
    assert.equal(await page.locator('.filter [aria-pressed=true]').count(), 1);
    const [from, to] = (await buttons.nth(i).getAttribute('value')).split(':').map(Number);
    assert.equal(await page.evaluate(([from, to]) => [...document.querySelectorAll('main [data-year]')].filter(n => n.hasAttribute('hidden') !== (+n.dataset.year < from || +n.dataset.year > to)).length, [from, to]), 0);
    await noOverflow(page, what + ' period ' + i);
  }
  await buttons.nth(5).click(); await page.locator('.voices a').first().click();  // a jump out of the period brings all years back
  assert.equal(await buttons.first().getAttribute('aria-pressed'), 'true');
  await close(what); ok(what + ': panel, keyboard, six names, periods');
}

async function addresses(lang, width) {
  for (const [name, hash, target] of [['events', '#inner-speech', '#e-inner-speech'], ['events', '#s-simon-any-work-1965', '#s-simon-any-work-1965'],
    ['events', '#computing', '#h-computing'], ['bibliography', '#w-room', '#w-room']]) {
    const what = `${name} ${lang} ${width} ${hash}`, {page, close} = await open(lang, name, width, {hash, agree: false});
    assert.ok(await page.locator(target).isVisible() && await free(page, target.replace('#e-', '#e-')), what);
    if (hash === '#inner-speech') {
      assert.match(await page.locator(target).innerText(), lang === 'de' ? /Bei dreien lassen sich vorgestellte Sätze/ : /In three of them, imagined sentences/);
      await shot(page, `events-${lang}-${width}-entry`);
    }
    await close(what);
  }
  ok(`${lang} ${width}: old and new addresses open their entry`);
}

async function library(lang, width, js) {
  const what = `bibliography ${lang} ${width} ${js ? 'script' : 'no script'}`, {page, close} = await open(lang, 'bibliography', width, {js});
  const visible = () => page.locator('.works tbody tr:not([hidden])').count();
  await noOverflow(page, what);
  assert.equal(await visible(), 148);
  assert.equal(await page.locator('#find').isVisible(), js);
  if (!js) {
    await page.goto(page.url() + '#w-bat'); await page.waitForTimeout(150);
    if (engine === 'chromium') assert.ok(await page.locator('#w-bat').isVisible(), what + ' address opens the entry');
    await close(what); ok(what); return;
  }
  await shot(page, `bibliography-${lang}-${width}-first`);
  const counter = () => page.locator('.count').textContent(), find = async s => { await page.fill('[name=q]', s); await page.waitForTimeout(300); };
  await find(lang === 'de' ? 'nagel fledermaus' : 'nagel bat'); assert.ok(await page.locator('#t-bat').isVisible(), await counter());
  await find('capek'); assert.ok(await page.locator('#t-capek-rur').isVisible());
  await find('no such work xyz'); assert.ok(await visible() === 0 && (await counter()).length > 40);
  await find(lang === 'de' ? 'Fehlerrückführung' : 'backpropagation'); assert.ok(await page.locator('.hit').count() > 0);
  await page.locator('#find').scrollIntoViewIfNeeded(); await shot(page, `bibliography-${lang}-${width}-search`);
  await page.locator('.reset').click(); assert.equal(await visible(), 148);
  let sum = 0;
  for (const k of ['paper', 'book', 'science-fiction']) { await page.locator(`[data-kind="${k}"]`).click(); sum += await visible(); }
  assert.equal(sum, 148); await page.locator('[data-kind=""]').click();
  for (const field of ['t', 'p']) {
    sum = 0;
    for (const o of await page.locator(`[name=${field}] option`).evaluateAll(a => a.map(x => x.value).filter(Boolean))) { await page.selectOption(`[name=${field}]`, o); sum += await visible(); }
    assert.equal(sum, 148, field); await page.selectOption(`[name=${field}]`, '');
  }
  await page.locator('.only').click(); assert.equal(await visible(), 26);
  await page.evaluate(() => { location.hash = '#w-hopfield'; }); await page.waitForTimeout(150);
  assert.ok(await visible() === 148 && await page.locator('#w-hopfield').isVisible(), what + ' link to a hidden work');
  if (!await page.locator('.shelf table').isVisible()) await page.locator('.shelf>summary').click();
  await page.locator('.shelf th[data-t=mind] button').click(); assert.equal(await visible(), 28);
  await noOverflow(page, what + ' overview'); await page.locator('.reset').click();
  await page.locator('a.m[href$="#w-bat"]').focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(150);
  assert.equal(await page.evaluate(() => document.activeElement.querySelector('h3')?.id), 't-bat');
  assert.ok(await free(page, '#t-bat'));
  await shot(page, `bibliography-${lang}-${width}-entry`);
  await page.evaluate(() => document.querySelectorAll('main details').forEach(d => { d.open = true; }));
  await noOverflow(page, what + ' all open');
  const low = await contrast(page);
  assert.ok(low[0] >= 4.5, what + ' contrast ' + low);
  assert.deepEqual(await small(page), [], what + ' targets');
  await close(what); ok(`${what}: search, filters, keyboard, contrast ${low[0].toFixed(1)}`);
}

async function search(lang) {  // the search of the site finds the new entries and opens them
  for (const [name, query, hash] of [['events', 'Transformer', /events\.html/], ['bibliography', 'Frankenstein', /bibliography\.html/]]) {
    const {page, close} = await open(lang, 'index', 1440);
    await page.locator('#quarto-search button').first().click();
    await page.locator('.aa-Input:visible').fill(query);
    const hit = page.locator(`.search-result-link[href*="${name}.html"][href*="#"]`).first();
    await hit.waitFor(); await hit.click();
    await page.waitForURL(url => hash.test(url.pathname) && url.hash.length > 1);
    await page.waitForTimeout(500);
    const id = new URL(page.url()).hash.slice(1);
    assert.ok(await page.locator('#' + id).isVisible(), `${lang} ${query} ${id}`);
    await close(`search ${lang} ${query}`);
  }
  ok(`${lang}: search of the site opens the entries`);
}

(async () => {
  browser = await playwright[engine].launch(engine === 'chromium' ? {args: ['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND']} : {});
  const failures = [];
  const run = async (test, ...args) => { try { await test(...args); } catch (e) { failures.push(`${test.name} ${args.join(' ')}: ${e.message.slice(0, 900)}`); console.log('FAIL', failures.at(-1)); } };
  try {
    for (const lang of ['de', 'en']) {
      for (const width of WIDTHS) {
        for (const js of [true, false]) { await run(history, lang, width, js); await run(library, lang, width, js); }
        await run(historyOpen, lang, width); await run(historyUse, lang, width); await run(addresses, lang, width);
      }
      for (const width of [390, 1440]) for (const name of ['events', 'bibliography']) await run(shell, lang, width, name);
      await run(search, lang);
    }
    console.log(count, 'cases passed,', failures.length, 'failed in', engine, browser.version());
    if (failures.length) process.exitCode = 1;
  } finally { await browser.close(); }
})();

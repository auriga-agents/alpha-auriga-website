// node tools/results-browser.cjs LIVE_FIXTURE OVERLAY SCREENSHOTS
// Results, privacy notice, development and home pages in the real page shell. All HTTP traffic is intercepted.
// LIVE_FIXTURE is a digest-verified local copy of the published files. Playwright is installed separately.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const [live, overlay, shots] = process.argv.slice(2);
const root = 'http://127.0.0.1:39188';
const LANGS = {en: '/', de: '/de/'};
const TEXT = {
  en: {line: '2025 · 16 participants', notice: 'Only the minimum personal data', closed: 'Survey and discussion closed', find: 'moderately familiar', nav: 'Results'},
  de: {line: '2025 · 16 Teilnehmende', notice: 'Es werden nur die für den Betrieb', closed: 'Umfrage und Diskussion geschlossen', find: 'mäßig vertraut', nav: 'Ergebnisse'}};
let count = 0;
const ok = text => { count++; console.log('ok', text); };
fs.mkdirSync(shots, {recursive: true});

(async () => {
  const browser = await chromium.launch();
  const open = async (lang, name, width, js = true) => {
    const context = await browser.newContext({locale: lang === 'de' ? 'de-DE' : 'en-GB', viewport: {width, height: width < 800 ? 844 : 900},
      javaScriptEnabled: js, reducedMotion: 'reduce', serviceWorkers: 'block'});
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
    await page.goto(root + LANGS[lang] + name + '.html');
    await page.evaluate(() => document.fonts.ready);
    if (js) await page.locator('.cc-nb-okagree').click();
    const size = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
    assert.ok(size[0] <= size[1], `${lang} ${name} ${width}: page is ${size[0]} px wide`);
    return {page, close: async () => { assert.deepEqual(problems, []); await context.close(); }};
  };

  for (const lang of Object.keys(LANGS)) for (const width of [390, 1440]) {
    const t = TEXT[lang];
    for (const js of [true, false]) {
      const {page, close} = await open(lang, 'results', width, js);
      const main = page.locator('main');
      assert.ok((await main.innerText()).includes(t.line));
      const charts = await main.locator('svg').evaluateAll(all => all.map(svg => {
        const box = svg.getBoundingClientRect(), rects = [...svg.querySelectorAll('rect[height="30"]')].map(r => r.getBoundingClientRect());
        const texts = [...svg.querySelectorAll('text')].map(e => ({box: e.getBoundingClientRect(), size: parseFloat(getComputedStyle(e).fontSize), text: e.textContent, middle: e.getAttribute('text-anchor')}));
        const touch = (a, b) => a.left < b.right - .5 && b.left < a.right - .5 && a.top < b.bottom - .5 && b.top < a.bottom - .5;
        return {width: box.width, label: svg.getAttribute('aria-label'), bars: rects.length, sizes: texts.map(x => x.size),
          outside: texts.filter(x => x.box.left < box.left - 1 || x.box.right > box.right + 1).map(x => x.text),
          loose: texts.filter(x => x.middle && !rects.some(r => x.box.left >= r.left && x.box.right <= r.right)).map(x => x.text),
          collisions: texts.flatMap((a, i) => texts.slice(i + 1).filter(b => touch(a.box, b.box)).map(b => a.text + ' / ' + b.text))};
      }));
      assert.deepEqual(charts.map(c => c.bars), [4, 7, 8]);
      for (const c of charts) {
        assert.ok(c.width > 300 && c.label.length > 40 && Math.min(...c.sizes) >= 14, JSON.stringify(c));
        assert.deepEqual([c.outside, c.loose, c.collisions], [[], [], []]);
      }
      assert.equal(await page.getByRole('img', {name: /16|\d/}).filter({has: page.locator('rect')}).count(), 3);
      if (js) await page.screenshot({path: path.join(shots, `results-${lang}-${width}.png`), fullPage: true});
      await close();
      ok(`results ${lang} ${width} ${js ? 'with' : 'without'} scripts`);
    }
    for (const [name, text] of [['about', t.notice], ['development', t.closed], ['index', '']]) {
      const {page, close} = await open(lang, name, width);
      const main = await page.locator('main').innerText();
      assert.ok(main.includes(text), name);
      assert.ok(!/withdr|zurückgezogen|note on privacy|Hinweis zum Datenschutz/i.test(main), name);
      if (name === 'about') await page.getByRole('heading', {name: lang === 'de' ? 'Datenschutzhinweis' : 'Privacy notice'}).scrollIntoViewIfNeeded();
      await page.screenshot({path: path.join(shots, `${name}-${lang}-${width}.png`), fullPage: name !== 'about'});
      await close();
      ok(`${name} ${lang} ${width}`);
    }
  }
  for (const lang of Object.keys(LANGS)) {
    const t = TEXT[lang], {page, close} = await open(lang, 'index', 1440);
    await page.locator('#quarto-search button').first().click();
    await page.locator('.aa-Input').fill(t.find);
    await page.locator('.aa-Item a[href*="results.html"]').first().click();
    await page.waitForURL('**/results.html*');
    assert.ok((await page.locator('main').innerText()).includes(t.line));
    await page.locator('.navbar-nav').getByRole('link', {name: t.nav, exact: true}).click();
    await page.waitForURL('**/results.html');
    await close();
    ok(`search and menu lead to the results, ${lang}`);
  }
  await browser.close();
  console.log(count + ' checks passed');
})().catch(error => { console.error(error); process.exit(1); });

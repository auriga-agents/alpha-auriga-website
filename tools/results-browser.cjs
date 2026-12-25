// node tools/results-browser.cjs CONFIGURATION LIVE_FIXTURE OVERLAY SCREENSHOTS
// Results, privacy notice, development and home pages in the real page shell. All HTTP traffic is intercepted.
// LIVE_FIXTURE is a digest-verified local copy of the published files. Playwright is installed separately.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const [configuration, live, overlay, shots] = process.argv.slice(2);
const repository = path.dirname(__dirname);
// tools/settings.py checks the configuration against its schema, so every key below exists.
const settings = JSON.parse(execFileSync('python3', ['-m', 'tools.settings', path.resolve(configuration)], {cwd: repository}));
const {browser: limits, languages, release: {pages}} = settings;
const counts = JSON.parse(fs.readFileSync(path.join(repository, settings.counts)));
const shown = row => Object.values(row).filter(n => n > 0).length;
const bars = [shown(counts.overall), ...Object.values(counts.groups).map(groups => Object.values(groups).reduce((sum, row) => sum + shown(row), 0))];
let count = 0;
const ok = text => { count++; console.log('ok', text); };
fs.mkdirSync(shots, {recursive: true});

(async () => {
  const browser = await chromium.launch();
  const open = async (lang, name, viewport, js) => {
    const context = await browser.newContext({locale: languages[lang].browser.locale, viewport, javaScriptEnabled: js, reducedMotion: 'reduce', serviceWorkers: 'block'});
    const problems = [];
    await context.route('**/*', route => {
      const request = route.request(), url = new URL(request.url()), file = url.pathname;
      if (url.origin === limits.origin && request.method() === 'GET' && !file.includes('..') && !file.includes('/.'))
        for (const dir of [overlay, live]) if (fs.existsSync(path.join(dir, file))) return route.fulfill({path: path.join(dir, file)});
      problems.push('blocked ' + request.url());
      return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(limits.timeoutMs);
    page.on('pageerror', e => problems.push('error ' + e.message));
    page.on('console', m => { if (['error', 'warning'].includes(m.type())) problems.push('console ' + m.text()); });
    await page.goto(`${limits.origin}/${languages[lang].directory}${name}.html`);
    await page.evaluate(() => document.fonts.ready);
    if (js) await page.locator(limits.consentButton).click();
    const size = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
    assert.ok(size[0] <= size[1], `${lang} ${name} ${viewport.width}: page is ${size[0]} px wide`);
    return {page, close: async () => { assert.deepEqual(problems, []); await context.close(); }};
  };
  const line = lang => `${counts.year} · ${counts.participants} ${languages[lang].people}`;

  for (const [lang, texts] of Object.entries(languages)) for (const viewport of limits.sizes) {
    const {width} = viewport;
    for (const js of [true, false]) {
      const {page, close} = await open(lang, pages.results, viewport, js);
      const main = page.locator('main');
      assert.ok((await main.innerText()).includes(line(lang)));
      const charts = await main.locator('svg').evaluateAll((all, {height, touch, edge}) => all.map(svg => {
        const box = svg.getBoundingClientRect(), rects = [...svg.querySelectorAll(`rect[height="${height}"]`)].map(r => r.getBoundingClientRect());
        const words = [...svg.querySelectorAll('text')].map(e => ({box: e.getBoundingClientRect(), size: parseFloat(getComputedStyle(e).fontSize), text: e.textContent, middle: e.getAttribute('text-anchor')}));
        const meet = (a, b) => a.left < b.right - touch && b.left < a.right - touch && a.top < b.bottom - touch && b.top < a.bottom - touch;
        return {width: box.width, label: svg.getAttribute('aria-label'), bars: rects.length, sizes: words.map(x => x.size),
          outside: words.filter(x => x.box.left < box.left - edge || x.box.right > box.right + edge).map(x => x.text),
          loose: words.filter(x => x.middle && !rects.some(r => x.box.left >= r.left && x.box.right <= r.right)).map(x => x.text),
          collisions: words.flatMap((a, i) => words.slice(i + 1).filter(b => meet(a.box, b.box)).map(b => a.text + ' / ' + b.text))};
      }), {height: settings.drawing.bar.height, touch: limits.touch, edge: limits.edge});
      assert.deepEqual(charts.map(c => c.bars), bars);
      for (const c of charts) {
        assert.ok(c.width > limits.smallestChart && c.label.length > limits.shortestDescription && Math.min(...c.sizes) >= limits.smallestText, JSON.stringify(c));
        assert.deepEqual([c.outside, c.loose, c.collisions], [[], [], []]);
      }
      assert.equal(await main.getByRole('img', {name: /\d/}).count(), bars.length);
      if (js) await page.screenshot({path: path.join(shots, `${pages.results}-${lang}-${width}.png`), fullPage: true});
      await close();
      ok(`${pages.results} ${lang} ${width} ${js ? 'with' : 'without'} scripts`);
    }
    for (const [name, text] of [[pages.notice, texts.browser.notice], [pages.development, texts.browser.development], [pages.home, '']]) {
      const {page, close} = await open(lang, name, viewport, true);
      const main = await page.locator('main').innerText();
      assert.ok(main.includes(text), name);
      for (const gone of texts.browser.gone) assert.ok(!main.toLowerCase().includes(gone.toLowerCase()), `${name}: ${gone}`);
      if (name === pages.notice) await page.getByRole('heading', {name: texts.noticeHeading}).scrollIntoViewIfNeeded();
      await page.screenshot({path: path.join(shots, `${name}-${lang}-${width}.png`), fullPage: name !== pages.notice});
      await close();
      ok(`${name} ${lang} ${width}`);
    }
  }
  const widest = limits.sizes.reduce((a, b) => a.width > b.width ? a : b);
  for (const [lang, texts] of Object.entries(languages)) {
    const {page, close} = await open(lang, pages.home, widest, true);
    await page.locator(limits.searchButton).first().click();
    await page.locator(limits.searchField).fill(texts.browser.search);
    await page.locator(`${limits.searchItem} a[href*="${pages.results}.html"]`).first().click();
    await page.waitForURL(`**/${pages.results}.html*`);
    assert.ok((await page.locator('main').innerText()).includes(line(lang)));
    await page.locator(limits.menu).getByRole('link', {name: texts.browser.menu, exact: true}).click();
    await page.waitForURL(`**/${pages.results}.html`);
    await close();
    ok(`search and menu lead to the results, ${lang}`);
  }
  await browser.close();
  console.log(count + ' checks passed');
})().catch(error => { console.error(error); process.exit(1); });

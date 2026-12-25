// node tools/results-browser.cjs CONFIGURATION LIVE_FIXTURE OVERLAY SCREENSHOTS
// The survey rings in the real page shell: layout, highlight by mouse, touch and keyboard, no script, less motion.
// All HTTP traffic is intercepted. LIVE_FIXTURE is a digest-verified local copy of the published files. Playwright is installed separately.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const [configuration, live, overlay, shots] = process.argv.slice(2);
const repository = path.dirname(__dirname);
// tools/settings.py checks the configuration against its schema, so every key below exists.
const settings = JSON.parse(execFileSync('python3', ['-m', 'tools.settings', path.resolve(configuration)], {cwd: repository}));
const {browser: limits, languages, release: {pages}, drawing: {look}} = settings;
const counts = JSON.parse(fs.readFileSync(path.join(repository, settings.counts)));
const names = settings.answers.map(answer => answer.id);
const merged = id => settings.merged.find(entry => entry.of.includes(id)).id;
const groups = Object.entries(counts.groups).flatMap(([chart, rows]) => Object.entries(rows).map(([group, row]) => ({chart, group, row})));
const total = row => Object.values(row).reduce((sum, n) => sum + n, 0);
const plain = text => text.replace(/\s+/g, ' ').trim();
let count = 0;
const ok = text => { count++; console.log('ok', text); };
fs.mkdirSync(shots, {recursive: true});

(async () => {
  const browser = await chromium.launch();
  const open = async (lang, name, viewport, js, more) => {
    const context = await browser.newContext({locale: languages[lang].browser.locale, viewport, javaScriptEnabled: js, serviceWorkers: 'block', ...more});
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
  const line = lang => `${counts.year} · ${counts.participants} ${languages[lang].role}`;
  const counted = (lang, id) => {
    const t = languages[lang], answer = merged(id);
    const share = (chart, [group, row]) => `${t.groups[chart][group]} ${t.share.replace('{n}', row[answer]).replace('{all}', total(row))}`;
    return [`${t.merged[answer]}:`, ...Object.entries(counts.groups).map(([chart, rows]) => Object.entries(rows).map(entry => share(chart, entry)).join(' · '))].join(' ');
  };

  // What a visitor sees, measured on the page.
  const measure = page => page.evaluate(({touch, edge}) => {
    const box = element => { const {left, right, top, bottom, width, height} = element.getBoundingClientRect(); return {left, right, top, bottom, width, height}; };
    const meet = (a, b) => a.left < b.right - touch && b.left < a.right - touch && a.top < b.bottom - touch && b.top < a.bottom - touch;
    return [...document.querySelectorAll('main svg[role=img]')].map(svg => {
      const scale = svg.getBoundingClientRect().width / svg.viewBox.baseVal.width;
      const words = [...svg.querySelectorAll('text')].map(e => ({box: box(e), size: parseFloat(getComputedStyle(e).fontSize) * scale, text: e.textContent}));
      const inside = (part, text) => { const b = text.getBBox(); return [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]].every(([x, y]) => part.isPointInFill(new DOMPoint(x, y))); };
      return {box: box(svg), section: svg.closest('section').id, label: svg.getAttribute('aria-label'), sizes: words.map(w => w.size),
        parts: [...svg.querySelectorAll('g')].map(g => g.querySelector('text').textContent), middle: [...svg.querySelectorAll(':scope > text')].map(e => e.textContent),
        loose: [...svg.querySelectorAll('g')].filter(g => !inside(g.querySelector('path'), g.querySelector('text'))).map(g => g.textContent),
        outside: words.filter(w => w.box.left < svg.getBoundingClientRect().left - edge || w.box.right > svg.getBoundingClientRect().right + edge).map(w => w.text),
        collisions: words.flatMap((a, i) => words.slice(i + 1).filter(b => meet(a.box, b.box)).map(b => a.text + ' / ' + b.text))};
    });
  }, {touch: limits.touch, edge: limits.edge});
  const state = page => page.evaluate(() => ({
    pressed: [...document.querySelectorAll('.aa-legend button')].map(b => b.getAttribute('aria-pressed') === 'true'),
    dim: [...document.querySelectorAll('.aa-ring g')].map(g => g.classList.contains('aa-dim')),
    counts: document.querySelector('.aa-rings output').textContent,
    tops: [...document.querySelectorAll('.aa-ring')].map(e => Math.round(e.getBoundingClientRect().top + scrollY))}));
  // The parts of all rings in the order of the page, as the answers that they stand for.
  const parts = [...names.map(id => [id]), ...groups.flatMap(({row}) => settings.merged.filter(entry => row[entry.id]).map(entry => entry.of))];
  const expect = async (page, lang, chosen, tops) => {
    const now = await state(page);
    assert.deepEqual(now.pressed, names.map(id => chosen.includes(id)));
    assert.deepEqual(now.dim, parts.map(of => chosen.length > 0 && !of.some(id => chosen.includes(id))));
    assert.equal(plain(now.counts), chosen.length ? counted(lang, chosen[0]) : '');
    if (tops) assert.deepEqual(now.tops, tops);  // nothing moves
    return now.tops;
  };
  const widest = limits.sizes.reduce((a, b) => a.width > b.width ? a : b);
  const narrowest = limits.sizes.reduce((a, b) => a.width < b.width ? a : b);

  for (const [lang, texts] of Object.entries(languages)) for (const viewport of limits.sizes) {
    const {width} = viewport;
    for (const js of [true, false]) {
      const {page, close} = await open(lang, pages.results, viewport, js, {});
      const main = page.locator('main'), text = plain(await main.innerText());
      for (const part of [line(lang), texts.question, ...Object.values(texts.charts), ...Object.values(texts.answers), ...Object.values(texts.groups).flatMap(Object.values)]) assert.ok(text.includes(part), part);
      const [all, ...small] = await measure(page);
      assert.deepEqual([all.section, ...small.map(ring => ring.section)], [Object.keys(texts.charts)[0], ...groups.map(group => group.chart)]);
      assert.deepEqual(all.parts, Object.values(counts.overall).map(String));
      assert.deepEqual(small.map(ring => ring.parts), groups.map(({row}) => Object.values(row).filter(n => n).map(String)));
      assert.deepEqual([all, ...small].map(ring => ring.middle), [counts.participants, ...groups.map(({row}) => total(row))].map(n => [String(n), texts.kind]));
      for (const ring of [all, ...small]) {
        assert.ok(ring.label.length > limits.shortestDescription && Math.min(...ring.sizes) >= limits.smallestText, JSON.stringify(ring));
        assert.deepEqual([ring.outside, ring.loose, ring.collisions], [[], [], []]);
      }
      assert.ok(all.box.width > limits.smallestChart && small.every(ring => ring.box.width < all.box.width && ring.box.width > limits.smallestGroupChart));
      const [a, b, c, d] = small.map(ring => ring.box);
      assert.ok(a.top === b.top && c.top === d.top && a.right < b.left && a.left === c.left && a.bottom < c.top, 'pairs');
      const beside = all.box.right < a.left && a.top < all.box.bottom && d.right > all.box.right, below = all.box.bottom < a.top;
      assert.ok({beside, below}[viewport.small], 'place of the small rings');
      const colors = await page.locator('.aa-legend rect').evaluateAll(all => all.map(e => [getComputedStyle(e).fill, getComputedStyle(e).stroke]));
      const paint = await page.evaluate(all => all.map(color => { const {style} = document.createElement('i'); style.color = color; return style.color; }), settings.answers.map(answer => answer.fill));
      assert.deepEqual(colors, paint.map(color => [color, 'none']));
      assert.equal(await main.getByRole('img', {name: /\d/}).count(), small.length + 1);
      const chips = await page.locator('.aa-legend [data-answers]').evaluateAll(all => all.map(e => ({height: e.getBoundingClientRect().height, width: e.getBoundingClientRect().width, size: parseFloat(getComputedStyle(e).fontSize)})));
      for (const chip of chips) assert.ok(Math.min(chip.height, chip.width) >= limits.touchTarget && chip.size >= limits.smallestText, JSON.stringify(chip));
      assert.equal(await page.locator('.aa-legend button').count(), js ? names.length : 0);
      const file = [pages.results, lang, width, ...(js ? [] : ['no-script'])].join('-');
      await page.screenshot({path: path.join(shots, file + '.png'), fullPage: true});
      await close();
      ok(file);
    }

    // Each answer on and off, in the legend by mouse. Then the other ways.
    const {page, close} = await open(lang, pages.results, viewport, true, {hasTouch: true});
    const button = id => page.locator('.aa-legend button').nth(names.indexOf(id));
    const tops = await expect(page, lang, [], null);
    for (const id of names) {
      await button(id).click();
      await expect(page, lang, [id], tops);
      await button(id).click();
      await expect(page, lang, [], tops);
    }
    await button(names[0]).click();
    await button(names[1]).click();
    await expect(page, lang, [names[1]], tops);
    const shot = names.find(id => groups.some(({row}) => !row[merged(id)]));
    await button(shot).click();
    await page.mouse.move(0, 0);
    await page.evaluate(() => scrollTo(0, 0));
    await page.waitForTimeout(limits.settleMs);
    await page.screenshot({path: path.join(shots, `${pages.results}-${lang}-${width}-${texts.answers[shot].toLowerCase()}.png`), fullPage: true});
    await button(shot).click();
    for (const [i, of] of parts.entries()) for (const way of ['click', 'tap']) {
      const text = page.locator('.aa-ring g').nth(i).locator('path');
      const at = await page.locator('.aa-ring g').nth(i).locator('text').boundingBox(), own = await text.boundingBox();
      const position = {x: at.x + at.width / 2 - own.x, y: at.y + at.height / 2 - own.y};
      await text[way]({position});
      await expect(page, lang, of, tops);
      await text[way]({position});
      await expect(page, lang, [], tops);
    }
    await button(names[0]).tap();
    await expect(page, lang, [names[0]], tops);
    await button(names[0]).tap();
    await expect(page, lang, [], tops);
    await button(names[0]).focus();
    for (const [i, id] of names.entries()) {
      if (i) await page.keyboard.press('Tab');
      const focus = await page.evaluate(() => { const e = document.activeElement, s = getComputedStyle(e); return {text: e.textContent, visible: e.matches(':focus-visible') && s.outlineStyle === 'solid' && parseFloat(s.outlineWidth) > 1}; });
      if (i) assert.deepEqual(focus, {text: texts.answers[id], visible: true});
      for (const key of ['Enter', 'Space']) {
        await page.keyboard.press(key);
        await expect(page, lang, [id], tops);
        await page.keyboard.press(key);
        await expect(page, lang, [], tops);
      }
    }
    await close();
    ok(`highlight by mouse, touch and keyboard ${lang} ${width}`);
  }

  // Lowest contrast of each number in the rings. The colour of the text is the computed one, and the picture shows that it is
  // painted. What is behind comes from a second picture without the numbers, and the worst pixel in the box of the number counts.
  const reader = await (await browser.newContext()).newPage();
  const contrasts = async page => {
    const found = [];
    for (const ring of await page.locator('.aa-ring').all()) {
      const texts = await ring.evaluate(svg => {
        svg.scrollIntoView({block: 'center', behavior: 'instant'});
        return [...svg.querySelectorAll('text')].map(e => {
          const {left, top, right, bottom} = e.getBoundingClientRect(), color = getComputedStyle(e).fill;
          return {text: e.textContent, dim: !!e.closest('.aa-dim'), color, box: [Math.floor(left), Math.floor(top), Math.ceil(right), Math.ceil(bottom)]};
        });
      });
      await page.waitForTimeout(limits.settleMs);
      const show = value => ring.evaluate((svg, value) => { for (const e of svg.querySelectorAll('text')) e.style.visibility = value; }, value);
      const full = await page.screenshot();
      await show('hidden');
      const empty = await page.screenshot();
      await show('');
      found.push(...await reader.evaluate(async ({texts, pictures, rule}) => {
        const [full, empty] = await Promise.all(pictures.map(async data => {
          const image = new Image();
          image.src = 'data:image/png;base64,' + data;
          await image.decode();
          const context = Object.assign(document.createElement('canvas'), {width: image.width, height: image.height}).getContext('2d', {willReadFrequently: true});
          context.drawImage(image, 0, 0);
          return (x, y) => { const [r, g, b] = context.getImageData(x, y, 1, 1).data; return [r, g, b]; };
        }));
        const light = color => color.map(v => v / rule.brightest).map(v => v <= rule.threshold ? v / rule.slope : ((v + rule.offset) / (1 + rule.offset)) ** rule.power)
          .reduce((sum, v, i) => sum + v * rule.weights[i], 0) + rule.glare;
        return texts.map(({text, dim, color, box: [left, top, right, bottom]}) => {
          const [r, g, b] = color.match(/[\d.]+/g).map(Number), own = light([r, g, b]);
          const painted = new Set();
          let ratio = Infinity;
          for (let x = left; x < right; x++) for (let y = top; y < bottom; y++) {
            const back = light(empty(x, y));
            ratio = Math.min(ratio, Math.max(own, back) / Math.min(own, back));
            painted.add(full(x, y).join());
          }
          return {text, dim, color, painted: painted.has([r, g, b].join()), ratio};
        });
      }, {texts, pictures: [full, empty].map(data => data.toString('base64')), rule: limits.contrast}));
    }
    await page.evaluate(() => scrollTo(0, 0));
    return found;
  };
  const readable = async (page, what) => {
    const all = await contrasts(page), low = all.reduce((a, b) => a.ratio < b.ratio ? a : b);
    console.log(`   ${what}: ${all.length} numbers, ${all.filter(one => one.dim).length} dimmed, smallest contrast ${low.ratio.toFixed(2)} (${low.text}, ${low.color})`);
    assert.ok(all.every(one => one.painted), JSON.stringify(all.filter(one => !one.painted)));
    assert.ok(low.ratio >= limits.contrast.smallest, JSON.stringify(all.filter(one => one.ratio < limits.contrast.smallest)));
  };

  // A forced-colors mode replaces the colours of the buttons. The pressed one must still look different, and nothing may move.
  for (const lang of Object.keys(languages)) for (const viewport of [narrowest, widest]) for (const colorScheme of ['light', 'dark']) {
    const {page, close} = await open(lang, pages.results, viewport, true, {forcedColors: 'active', colorScheme});
    assert.ok(await page.evaluate(() => matchMedia('(forced-colors: active)').matches));
    const file = [pages.results, lang, viewport.width, 'forced-colors', colorScheme].join('-');
    await readable(page, file + ', no highlight');
    const buttons = () => page.locator('.aa-legend button').evaluateAll(all => all.map(e => {
      const {x, y, width, height} = e.getBoundingClientRect(), style = getComputedStyle(e);
      return {box: [x + scrollX, y + scrollY, width, height], back: style.backgroundColor, line: style.textDecorationLine, thickness: style.textDecorationThickness};
    }));
    const before = await buttons(), chosen = names.find(id => groups.some(({row}) => !row[merged(id)])), place = names.indexOf(chosen);
    assert.ok(before.every(button => button.line === 'none'));
    await page.locator('.aa-legend button').nth(place).click();
    await expect(page, lang, [chosen], null);
    await page.mouse.move(0, 0);
    await page.evaluate(() => { document.activeElement.blur(); scrollTo(0, 0); });
    const now = await buttons();
    assert.deepEqual(now.map(button => button.box), before.map(button => button.box));
    assert.equal(new Set(now.map(button => button.back)).size, 1);
    assert.deepEqual(now.map(button => button.line), names.map(id => id === chosen ? 'underline' : 'none'));
    assert.equal(now[place].thickness, look.pressedLine);
    await page.waitForTimeout(limits.settleMs);
    await readable(page, file + ', highlight');
    await page.screenshot({path: path.join(shots, file + '.png'), fullPage: true});
    await page.locator('.aa-legend').screenshot({path: path.join(shots, file + '-legend.png')});
    await page.locator('.aa-legend button').nth(place).click();
    assert.deepEqual(await buttons(), before);
    // Another answer, so that the parts of the first one are measured dimmed too.
    const other = names.find(id => merged(id) !== merged(chosen));
    await page.locator('.aa-legend button').nth(names.indexOf(other)).click();
    await expect(page, lang, [other], null);
    await readable(page, file + ', other highlight');
    await close();
    ok(file);
  }

  for (const reducedMotion of ['reduce', 'no-preference']) {
    const {page, close} = await open(Object.keys(languages)[0], pages.results, narrowest, true, {reducedMotion});
    const time = await page.locator('.aa-ring path').first().evaluate(e => getComputedStyle(e).transitionDuration);
    assert.equal(parseFloat(time) > 0, reducedMotion !== 'reduce');
    await close();
    ok('motion ' + reducedMotion);
  }
  for (const [lang, texts] of Object.entries(languages)) {
    const {page, close} = await open(lang, pages.home, widest, true, {});
    await page.locator(limits.searchButton).first().click();
    await page.locator(limits.searchField).fill(texts.browser.search);
    await page.locator(`${limits.searchItem} a[href*="${pages.results}.html"]`).first().click();
    await page.waitForURL(`**/${pages.results}.html*`);
    assert.ok((await page.locator('main').innerText()).includes(line(lang)));
    await page.locator(limits.menu).getByRole('link', {name: texts.browser.menu, exact: true}).click();
    await page.waitForURL(`**/${pages.results}.html`);
    for (const chart of Object.keys(texts.charts)) {
      await page.goto(`${limits.origin}/${texts.directory}${pages.results}.html#${chart}`);
      assert.equal(await page.evaluate(() => document.querySelector(':target').querySelector('h2').textContent), texts.charts[chart]);
    }
    await close();
    ok(`search, menu and anchors lead to the results, ${lang}`);
  }
  await browser.close();
  console.log(count + ' checks passed');
})().catch(error => { console.error(error); process.exit(1); });

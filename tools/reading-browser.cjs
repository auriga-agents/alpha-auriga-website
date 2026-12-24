// Optional: node tools/reading-browser.cjs OVERLAY SCREENSHOTS (requires Playwright + Chromium).
// Fulfill loopback requests directly from the overlay and pinned local assets. No HTTP server.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '..');
const [overlay, screenshots] = process.argv.slice(2);
const origin = 'http://127.0.0.1';

function fixture(url) {
  const file = url.pathname.slice(1);
  if (url.origin !== origin || file.includes('..')) return;
  if (/^(de\/)?(events|development|meet)\.(html|md)$/.test(file)) return path.join(overlay, file);
  if (/^(de\/)?styles.css$/.test(file)) return path.join(root, 'releases/2026-12-24-settings', file);
  if (/^(de\/)?site_libs\/bootstrap\/bootstrap-[a-f0-9]+\.min\.css$/.test(file))
    return path.join(root, 'releases/2026-12-24-interim', file);
  if (/^(de\/)?images\/inanna-background.webp$/.test(file)) return path.join(root, 'images', path.basename(file));
  if (file.startsWith('site_libs/quarto-contrib/bookup_fonts_gwf-0.0/fonts/'))
    return path.join(root, '_extensions/juba/bookup/fonts', path.basename(file));
}

async function check(browser, width, javaScriptEnabled) {
  const context = await browser.newContext({javaScriptEnabled, viewport: {width, height: width === 390 ? 844 : 960}, serviceWorkers: 'block'});
  const blocked = [];
  await context.route('**/*', route => {
    const request = route.request();
    const file = fixture(new URL(request.url()));
    if (request.method() !== 'GET' || !file || !fs.existsSync(file)) {
      blocked.push(request.url());
      return route.abort();
    }
    return route.fulfill({path: file});
  });
  const page = await context.newPage();
  for (const prefix of ['', 'de/']) for (const name of ['events', 'development', 'meet']) {
    const slug = prefix + name;
    await page.goto(origin + '/' + slug + '.html');
    await page.evaluate(() => document.fonts.ready);
    assert.deepEqual(blocked, []);
    assert.equal(await page.locator('main h1').count(), 1);
    assert(await page.locator('main h1').isVisible());
    const heading = await page.locator('main h1').boundingBox();
    const links = await page.locator('header').first().boundingBox();
    assert(links.y + links.height <= heading.y, 'Header overlaps heading: ' + slug);
    assert(await page.locator('main h2').count() > 0);
    if (name === 'events') {
      const entries = JSON.parse(fs.readFileSync(path.join(root, 'data/reading/events.json'), 'utf8')).events;
      assert.equal(await page.locator('main section').count(), entries.length);
      for (const entry of entries) assert(await page.locator('#' + entry.id + ' h2').isVisible());
    }
    assert.equal(await page.locator('form, input, iframe, script:not([type="application/ld+json"])').count(), 0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width, slug);
    assert(await page.evaluate(() => document.fonts.check('16px Roboto')));
    if (prefix && !javaScriptEnabled)
      await page.screenshot({path: path.join(screenshots, name + '-' + width + '.png'), fullPage: true});
    for (const expected of [prefix ? '/de/' : '/', (prefix ? '/' : '/de/') + name + '.html', '/' + slug + '.md']) {
      await page.keyboard.press('Tab');
      assert.equal(await page.evaluate(() => document.activeElement.getAttribute('href')), expected);
    }
    console.log(slug, width, javaScriptEnabled ? 'JS on' : 'JS off', 'OK');
  }
  await context.close();
  assert.deepEqual(blocked, []);
}

(async () => {
  fs.mkdirSync(screenshots, {recursive: true});
  const browser = await chromium.launch({headless: true});
  try {
    console.log('Chromium', browser.version());
    for (const width of [1440, 390]) for (const js of [false, true]) await check(browser, width, js);
  } finally {
    await browser.close();
  }
})().catch(err => {console.error(err); process.exitCode = 1;});

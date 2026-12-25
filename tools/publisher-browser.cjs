// node tools/publisher-browser.cjs CONFIGURATION SITE SCREENSHOTS (requires Playwright + Chromium)
// SITE comes from `SITEPUB_OUT=SITE go test -run TestRealSite ./cmd/sitepub`. Every request is answered from SITE;
// nothing leaves this computer.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright');
const [configuration, site, screenshots] = process.argv.slice(2);
// tools/settings.py checks the configuration against its schema, so every key below exists.
const settings = JSON.parse(execFileSync('python3', ['-m', 'tools.settings', path.resolve(configuration)], {cwd: path.dirname(__dirname)}));
const {origin, landing, notice, expected, search, translation, shared} = settings;
const report = landing + settings.report, finished = landing + settings.finished;
fs.mkdirSync(screenshots, {recursive: true});

async function check(browser, viewport, colorScheme) {
  const {width} = viewport;
  const context = await browser.newContext({viewport, colorScheme, locale: settings.locale, serviceWorkers: 'block'});
  const problems = [], loaded = new Set();
  await context.route('**/*', route => {
    const request = route.request(), url = new URL(request.url());
    let file = path.join(site, url.pathname);
    if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, fs.readdirSync(file).find(name => name.startsWith('index.')));
    if (url.origin !== origin) problems.push('foreign: ' + request.url());
    else if (request.method() !== 'GET') problems.push(request.method() + ' ' + url.pathname);
    else if (!fs.existsSync(file)) problems.push('missing: ' + url.pathname);
    else {
      loaded.add(url.pathname);
      return route.fulfill({path: file});
    }
    return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(settings.timeoutMs);
  page.on('console', message => { if (['error', 'warning'].includes(message.type())) problems.push('console: ' + message.text()); });
  page.on('pageerror', error => problems.push('script: ' + error.message));
  const picture = (name, fullPage) => page.screenshot({path: path.join(screenshots, `${name}-${width}-${colorScheme}.png`), fullPage});
  const open = async address => {
    await page.goto(origin + address, {waitUntil: 'networkidle'});
    await page.evaluate(() => document.fonts.ready);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Too wide: ' + address);
  };
  // Quarto's script writes the addresses of links anew, so compare where they lead.
  const follow = async address => {
    const links = page.locator('main li a');
    const index = (await links.evaluateAll(list => list.map(a => new URL(a.href).pathname))).indexOf(address);
    assert(index >= 0, 'No link to ' + address);
    await links.nth(index).click();
    await page.waitForURL(origin + address);
  };
  const banner = page.locator('#termsfeed-com---nb');
  const decline = () => banner.getByRole('button', {name: notice.decline}).click();

  // The QMD report
  await open(report);
  assert.deepEqual(problems, []);
  assert(await banner.isVisible(), 'No cookie notice');
  assert((await banner.innerText()).includes(notice.text));
  await picture('notice', false);
  await decline();
  assert(!await banner.isVisible(), 'The cookie notice stays');
  await page.reload({waitUntil: 'networkidle'});
  assert.equal(await page.locator('#termsfeed-com---nb:visible').count(), 0, 'The cookie notice comes back');
  assert(await page.evaluate(font => document.fonts.check(font), expected.font), 'A font is missing');
  assert.equal(await page.locator('main .claim-card').count(), expected.cards);
  assert.deepEqual(await page.locator('main .report-badge').allInnerTexts(), expected.badges);
  assert((await page.locator('main pre').first().innerText()).includes(expected.data), 'The data block does not show the original text');
  assert.equal(await page.locator('main p a').first().evaluate(a => new URL(a.href).pathname), landing);
  assert(await page.locator('main figure img').evaluate(img => img.complete && img.naturalWidth > 0), 'The figure is missing');
  assert.equal(await page.locator('#chat-window, #open-chat-btn').count(), 0, 'The closed chat is there');
  assert.equal(await page.locator('.nav-footer-left a').first().innerText(), expected.license);
  await picture('report', true);

  // The look of the report, the same in both color schemes of the device
  const looks = settings.looks.filter(look => [...loaded].some(name => name.endsWith(look.sheet)));
  assert.equal(looks.length, 1, 'The style sheet of the report is unknown');
  const [look] = looks;
  const css = (selector, name) => page.locator(selector).first().evaluate((e, name) => getComputedStyle(e)[name], name);
  assert.equal(await css('body', 'backgroundColor'), look.ground);
  assert.equal(await css('main', 'backgroundColor'), look.panel);
  assert.equal(await css('.claim-card', 'border'), look.card);
  for (const part of ['.navbar', '.nav-footer']) assert(await page.locator(part).isVisible(), 'Not visible: ' + part);
  const table = page.locator('main table').first(), cell = table.locator('tbody td').first();
  const place = async () => (await cell.boundingBox()).x, before = await place();
  const wide = await table.evaluate(e => { e.scrollLeft = e.scrollWidth; return e.scrollLeft > 0; });
  assert(wide || width >= settings.menuWidth, 'The table does not scroll in its own box');
  if (wide) {
    assert.equal(await place() === before, look.fixedColumn === 'yes', 'The first column of the table');
    if (look.fixedColumn === 'yes') assert.equal(await cell.evaluate(e => getComputedStyle(e).backgroundColor), look.panel);
    await picture('table', false);
  }
  await page.locator('main a.claim-ref').first().click();
  assert.equal(await page.evaluate(() => decodeURIComponent(location.hash)), expected.claim);

  const menu = async () => {
    if (width < settings.menuWidth && !await page.locator('#navbarCollapse').evaluate(e => e.classList.contains('show'))) {
      await page.locator('.navbar-toggler').click();
      await page.locator('#navbarCollapse.show').waitFor();
    }
  };
  // The script loads the texts of the dialog from the directory of the page.
  await menu();
  await page.locator('a[href$="#citationModal"]').click();
  await page.locator('#citationModal.show').waitFor(); // fades in
  assert.equal(await page.locator('#citationModal .code-copy-button').getAttribute('title'), expected.copy);
  await page.locator('#citationModal .btn-close').click();
  await page.locator('#citationModal').waitFor({state: 'hidden'});

  // The report has no translation, so the language menu leads to the home page in that language.
  await menu();
  const item = page.locator('a.dropdown-item', {hasText: translation.menu});
  await item.locator('xpath=ancestor::li[contains(@class,"dropdown")][1]').locator('a.dropdown-toggle').click();
  assert.equal(await item.evaluate(a => new URL(a.href).pathname + new URL(a.href).search), translation.address);
  await item.click({noWaitAfter: true});
  await page.waitForURL(url => url.pathname === translation.page);
  problems.length = 0; // that home page is not part of this test

  // The landing page, and the search, whose index stays at its place
  await context.clearCookies();
  await open(landing);
  await picture('landing', true);
  await decline();
  await page.locator('#quarto-search button').first().click();
  await page.locator('.aa-Input').fill(search.word);
  await page.locator('.aa-Item').first().waitFor();
  assert(loaded.has(search.index));
  await page.keyboard.press('Escape');
  await open(landing);
  await follow(report);
  await page.waitForLoadState('networkidle');

  // The finished report from the same landing page, and its way back
  await open(landing);
  await follow(finished);
  await open(finished);
  await picture('finished', true);
  assert.equal(await page.locator('.claim-card').count(), expected.cards);
  assert(await page.locator('figure img').evaluate(img => img.complete && img.naturalWidth > 0), 'The figure of the finished report is missing');
  await page.locator('a.claim-ref').first().click();
  assert.equal(await page.evaluate(() => decodeURIComponent(location.hash)), expected.claim);
  await page.locator('header a').click();
  await page.waitForURL(origin + landing);
  await page.waitForLoadState('networkidle');
  assert.deepEqual(problems, []);
  const own = [...loaded].filter(name => name.startsWith(shared.prefix));
  for (const file of shared.files) assert(own.some(name => name.endsWith(file)), 'Not loaded: ' + file);
  await context.close();
  return own.length;
}

(async () => {
  const browser = await chromium.launch({args: ['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND']});
  try {
    for (const screen of settings.screens) {
      for (const scheme of settings.colorSchemes) console.log(`Width ${screen.width}, ${scheme}: ok, ${await check(browser, screen, scheme)} shared files loaded`);
    }
    console.log('Chromium ' + browser.version());
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exit(1);
});

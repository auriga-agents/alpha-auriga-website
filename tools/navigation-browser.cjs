// node tools/navigation-browser.cjs LIVE_FIXTURE OVERLAY SCREENSHOTS
// All HTTP traffic intercepted. LIVE_FIXTURE is a digest-verified local snapshot.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const [live, overlay, shots] = process.argv.slice(2);
const root = 'http://127.0.0.1:39188';
const issues = [];
let browser;
const pages = ['', 'de/'].flatMap(prefix => fs.readdirSync(path.join(live, prefix))
  .filter(p => p.endsWith('.html')).map(p => '/' + prefix + p));
assert.equal(pages.length, 23);

async function open(width, locale, after, javaScriptEnabled = true) {
  const context = await browser.newContext({locale, viewport: {width, height: width === 390 ? 844 : 960},
    javaScriptEnabled, serviceWorkers: 'block'});
  await context.route('**/*', route => {
    const request = route.request();
    const url = new URL(request.url());
    const file = url.pathname.endsWith('/') ? url.pathname + 'index.html' : url.pathname;
    if (url.origin === root && request.method() === 'GET' && !file.includes('..') && !file.includes('/.')) {
      for (const dir of after ? [overlay, live] : [live]) {
        if (fs.existsSync(path.join(dir, file))) return route.fulfill({path: path.join(dir, file)});
      }
    }
    issues.push('blocked: ' + request.url());
    return route.abort();
  });
  context.on('page', p => p.on('pageerror', err => issues.push(p.url() + ': ' + err.message)));
  const page = await context.newPage();
  context.setDefaultTimeout(4500);
  return {context, page};
}
async function go(page, file) {
  await page.goto(root + file);
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(140);
}
async function agree(page) {
  await page.locator('.cc-nb-okagree').click();
  await page.waitForTimeout(220);
}
async function navbar(page, width) {
  if (width === 390) {
    await page.locator('.navbar-toggler').click();
    await page.waitForTimeout(400);
  }
}
async function search(page, query) {
  await page.locator('#quarto-search button').first().click();
  await page.locator('.aa-Input:visible').fill(query);
  await page.locator('.search-result-link').first().waitFor();
  await page.waitForTimeout(350);
}
async function pictures(after, width) {
  const {context, page} = await open(width, 'de-DE', after);
  const dir = path.join(shots, after ? 'after' : 'before');
  fs.mkdirSync(dir, {recursive:true});
  const shot = async name => {
    await page.waitForTimeout(180);
    await page.screenshot({path: path.join(dir, name + '.png')});
  };
  await go(page, '/de/index.html');
  await agree(page);
  if (width === 1440) await shot('startseite');
  await navbar(page, width);
  if (after) await page.locator('#nav-menu-timeline').click();
  await page.mouse.move(0,0);
  await shot(width === 390 ? 'telefon' : 'menue');
  if (after) await page.locator('#nav-menu-about').click();
  await page.mouse.move(0,0);
  await shot(width === 390 ? 'telefon-ueber' : 'menue-ueber');
  if (width === 1440) {
    await go(page, '/de/timeline.html');
    await shot('zeitlinie');
    await go(page, '/de/timeline.html#sec-2027-inanna-emergence');
    await page.waitForTimeout(800);
    await shot('jahr');
    await go(page, '/de/events.html');
    await shot('ereignisse');
    await go(page, '/de/index.html');
    await search(page, 'Aurora');
    await shot('suche');
    const hits = await page.locator('.search-result-link[href*="timeline.html"]').allInnerTexts();
    assert.ok(hits.length && (!after || hits.every(text => text.trimStart().startsWith('Fiktion:'))), hits);
  }
  await context.close();
}

async function matrix(width, locale, scripts) {
  let count = 0;
  for (const file of pages) {
    const reading = /\/(events|development|meet)\.html$/.test(file);
    if (!reading && !scripts) continue;
    const {context, page} = await open(width, locale, true, scripts);
    try {
      await go(page, file);
      const redirected = scripts && reading;
      const de = file.startsWith('/de/') || redirected && locale.startsWith('de');
      const expected = (de ? '/de/' : '/') + path.basename(file);
      assert.equal(new URL(page.url()).pathname, expected);
      assert.ok((await page.locator('html').getAttribute('lang')).startsWith(de ? 'de' : 'en'));
      const md = expected.replace('.html', '.md');
      assert.equal(await page.locator('link[type="text/markdown"]').getAttribute('href'), md);
      const markdown = page.getByRole('link', {name:'Markdown', exact:true});
      assert.equal(await markdown.evaluate(a => a.href), root + md);
      assert.ok(await markdown.isVisible(), 'Markdown');
      if (scripts) {
        if (file.includes('presentation')) {
          await page.locator('.reveal.ready section.present').first().waitFor();
          await page.locator('.cc-nb-okagree').waitFor();
        } else {
          await agree(page);
          await navbar(page, width);
          for (const [id, length] of [['timeline', 2], ['about', 3]]) {
            await page.locator('#nav-menu-' + id).click();
            const group = page.locator(`ul[aria-labelledby="nav-menu-${id}"] .dropdown-item:visible`);
            assert.equal(await group.count(), length, 'menu: ' + id);
          }
        }
      }
      if (reading) {
        assert.ok(await page.locator('main h1').isVisible());
        if (!scripts) {
          const other = page.locator('noscript a[hreflang]');
          assert.ok(await other.isVisible());
          assert.ok(await other.evaluate(a => document.elementFromPoint(a.getBoundingClientRect().x + 2, a.getBoundingClientRect().y + 3) === a));
        }
        assert.ok(await page.locator('main p').count() > 2);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'horizontal overflow');
        assert.ok(await page.locator('footer a[href*="github.com"]').isVisible());
        assert.ok(await page.locator('footer a[href*="creativecommons"]').isVisible());
        if (scripts) {
          await page.keyboard.press('Escape');
          await page.evaluate(() => document.querySelector('#open_preferences_center').click());
          await page.locator('.aa-stored').first().waitFor();
        }
      }
      count++;
    } catch (e) { issues.push(`${width} ${locale} JS=${scripts} ${file}: ${e.message.slice(0,200)}`); }
    finally { await context.close(); }
  }
  console.log(width, locale, 'scripts', scripts, 'passed', count);
}

async function switches(width, de) {
  for (const slug of ['events', 'meet', 'development', 'about', 'timeline', 'index', ...(de ? [] : ['404', 'survey-concept'])]) {
    const {context, page} = await open(width, de ? 'de-DE' : 'en-GB', true);
    const route = (de ? '/de/' : '/') + slug + '.html';
    await go(page, route);
    await agree(page);
    await navbar(page, width);
    await page.locator('.nav-link:has(.bi-globe)').click();
    const link = page.locator('.dropdown:has(.bi-globe) .dropdown-item');
    const choice = de ? 'en' : 'de';
    const [tab] = await Promise.all([context.waitForEvent('page'), link.click({button:'middle'})]);
    await tab.waitForLoadState('load');
    const target = (de ? '/' : '/de/') + (['index','404','survey-concept'].includes(slug) ? '' : slug + '.html');
    assert.equal(tab.url(), root + target);
    assert.equal(page.url(), root + route);
    if (slug === 'survey-concept') { await context.close(); continue; }
    assert.equal(await tab.evaluate(() => localStorage.getItem('aaLangPref')), choice);
    await go(tab, (de ? '/de/' : '/') + 'meet.html#inanna');
    assert.equal(tab.url(), root + (de ? '/' : '/de/') + 'meet.html#inanna');
    await tab.close();
    await link.click();
    await page.waitForURL(root + target);
    await context.close();
  }
  console.log(width, de ? 'de' : 'en', 'choice and new tab passed');
}

(async () => {
  browser = await chromium.launch({args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND']});
  try {
    for (const width of [1440,390]) for (const after of [false,true]) await pictures(after, width);
    if (!process.env.SHOTS_ONLY) for (const width of [1440,390]) for (const locale of ['de-DE','en-GB']) {
      for (const scripts of [true,false]) await matrix(width, locale, scripts);
      await switches(width, locale.startsWith('de'));
    }
    if (!process.env.SHOTS_ONLY) for (const de of [true,false]) {
      const {context,page} = await open(1440, de ? 'de-DE' : 'en-GB', true);
      for (const [slug,query] of [['events','Neuralink'], ['meet','Nisaba'], ['development',de ? 'Korrekturen' : 'Repairs'], ['timeline','Inanna']]) {
        await go(page, de ? '/de/' : '/');
        if (slug === 'events') await agree(page);
        await search(page, query);
        const hits = await page.locator(`.search-result-link[href*="${slug}.html"]`).allInnerTexts();
        assert.ok(hits.length, query);
        if (slug === 'timeline') assert.ok(hits.every(hit => hit.trimStart().startsWith(de ? 'Fiktion:' : 'Fiction:')));
      }
      await context.close();
      console.log(de ? 'de' : 'en', 'new pages and fiction hits passed');
    }
    assert.deepEqual(issues, []);
    console.log('No script errors or blocked requests.');
  } finally { await browser.close(); }
})().catch(err => {console.error(err, issues); process.exitCode = 1;});

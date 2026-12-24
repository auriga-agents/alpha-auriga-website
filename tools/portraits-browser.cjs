// node tools/portraits-browser.cjs LIVE_FIXTURE OVERLAY SCREENSHOTS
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
async function check(locale, width, after) {
  const dir = path.join(shots, after ? 'after' : 'before');
  fs.mkdirSync(dir, {recursive:true});
  const {context, page} = await open(width, locale, after);
  const shot = (name, fullPage=false) => page.screenshot({path:path.join(dir,`${name}-${locale}-${width}.png`),fullPage});
  await go(page, '/survey-presentation.html');
  await page.waitForTimeout(600);
  const button = page.locator('.cc-nb-okagree');
  const bounds = await button.boundingBox();
  console.log(locale, width, after, 'accept button', bounds);
  await shot('slides');
  if (after || width > 390) {
    assert(bounds.y>=0 && bounds.y+ bounds.height <= page.viewportSize().height);
    await agree(page);
  } else {
    assert(bounds.y<0);
    await go(page,'/survey-concept.html');
    await agree(page);
  }
  await go(page, locale==='de-DE'?'/de/meet.html':'/meet.html');
  const images=page.locator('main img');
  assert.equal(await images.count(),after?3:0);
  if(after){
    const sizes=await images.evaluateAll(nodes => nodes.map(n => [n.naturalWidth,n.width,n.height]));
    assert(sizes.every(([n,w,h])=>n===384 && w===h && w===sizes[0][1]));
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  await shot('meet',true);
  await go(page,'/survey-concept.html');
  await navbar(page,width);
  const link=page.locator('a.dropdown-item').filter({hasText:'Deutsch'});
  await link.locator('xpath=ancestor::li[contains(@class,"dropdown")][1]').locator('a.dropdown-toggle').first().click();
  await shot('concept');
  await page.evaluate(()=>localStorage.removeItem('aaLangPref'));
  assert.equal(await link.getAttribute('href'),root+(after?'/de/?aaLang=de':'/de/'));
  if(after){
    await link.click();
    await page.waitForURL(root+'/de/');
    assert.equal(await page.evaluate(()=>localStorage.getItem('aaLangPref')),'de');
  }
  await context.close();
}
(async()=>{
  browser=await chromium.launch({executablePath:process.env.CHROME});
  try {
    for (const width of [390,1440]) for (const locale of ['de-DE','en-US'])
      for (const after of [false,true]) await check(locale,width,after);
    assert.deepEqual(issues,[]);
  } finally {await browser.close()}
})();

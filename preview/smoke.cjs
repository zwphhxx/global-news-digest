// Optional local check. No production browser dependency.
const { chromium, webkit } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const url = pathToFileURL(process.argv[2]).href;

async function exercise(browser, width) {
  const page = await browser.newPage({ viewport:{width, height:860} });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.setDefaultTimeout(5000);
  await page.goto(url);
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  for (const name of ['home','news','company','voice','events','search','saved']) {
    await page.locator('header a[href="#'+name+'"]').first().click();
    assert(await fits(), name);
  }
  await page.click('header a[href="#search"]');
  await page.fill('input[type=search]', '2330');
  await page.click('.row h2 a');
  await page.click('.toolbar [data-action=save]');
  await page.click('.toolbar [data-action=back]');
  await page.waitForSelector('.searchbox');
  assert.equal(await page.inputValue('input[type=search]'), '2330');
  await page.click('header a[href="#saved"]');
  await page.reload();
  assert.equal(await page.locator('.row').count(), 1);
  await page.click('header a[href="#events"]');
  await page.click('.follow');
  assert.equal(await page.locator('.timeline article').count(), 2);
  await page.click('.timeline h3 a');
  await page.locator('.term').first().click();
  await page.click('dialog button');
  assert(!await page.locator('dialog').isVisible());
  await page.click('[data-action=theme]');
  assert(await page.locator('html.dark').count());
  await page.click('header a[href="#news"]');
  await page.click('[data-action=filters]');
  await page.selectOption('[name=day]', '12/11');
  const last = page.locator('.row h2 a').last();
  await last.scrollIntoViewIfNeeded();
  const before = await page.evaluate(() => scrollY);
  await last.click();
  await page.goBack();
  await page.waitForSelector('[name=day]');
  assert.equal(await page.inputValue('[name=day]'), '12/11');
  assert(Math.abs(await page.evaluate(() => scrollY) - before) <= 2, 'scroll');
  if (width === 320) {
    const ids = await page.evaluate(() =>
      JSON.parse(document.querySelector('#edition').textContent).stories.map(x=>x.contentId));
    for (const id of ids) {
      await page.goto(url+'#article/'+encodeURIComponent(id));
      await page.waitForFunction(id => document.querySelector('.toolbar [data-id]')?.dataset.id === id, id);
      assert(await fits(),id);
      assert(await page.locator('.sources a').count(),id);
      if (await page.locator('.visual img').count()) {
        await page.locator('.visual img').evaluate(img=>img.decode());
        await page.locator('.visual img').evaluate(img=>img.dispatchEvent(new Event('error')));
        assert.equal(await page.locator('.visual .photo').count(),0);
      }
    }
  }
  assert.deepEqual(errors, []);
  console.log(browser.browserType().name(), width, 'OK');
  await page.close();
}

async function run(engine) {
  const browser = await engine.launch(engine === chromium ? {channel: "chrome"} : {});
  try {
    for (const width of [320,390,430,768,1366]) await exercise(browser,width);
  } finally {
    await browser.close();
  }
}
Promise.all([run(chromium),run(webkit)]).catch(err=>{console.error(err);process.exitCode=1});

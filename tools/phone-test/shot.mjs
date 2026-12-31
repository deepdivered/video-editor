// Opens a page as a phone (412 x 915, touch), saves a picture, prints page errors and anything wider than the screen.
import { chromium } from 'playwright';
const [url, out = 'shot.png'] = process.argv.slice(2);
const b = await chromium.launch();
try {
  const c = await b.newContext({ viewport: { width: 412, height: 915 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  const p = await c.newPage(), errs = [];
  p.on('pageerror', e => errs.push(e.message));
  p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  await p.goto(url); await p.waitForTimeout(2500);
  await p.screenshot({ path: out });
  console.log(JSON.stringify({ title: await p.title(), width: await p.evaluate(() => document.documentElement.scrollWidth), errors: errs }));
} finally { await b.close(); }

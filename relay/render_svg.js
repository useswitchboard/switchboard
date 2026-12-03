// Render an SVG (or HTML) file to a square PNG with Playwright/Chromium.
// Usage: node relay/render_svg.js in.svg out.png [size=512]
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const [inp, out, sizeArg] = process.argv.slice(2);
  const size = parseInt(sizeArg || '512', 10);
  const src = fs.readFileSync(inp, 'utf8');
  const html = `<!doctype html><html><body style="margin:0;width:${size}px;height:${size}px;overflow:hidden">
    <div style="width:${size}px;height:${size}px">${src}</div>
    <style>svg{width:${size}px!important;height:${size}px!important;display:block}</style></body></html>`;
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: size, height: size } });
  await p.setContent(html);
  await p.screenshot({ path: out, clip: { x: 0, y: 0, width: size, height: size } });
  await b.close();
})().catch(e => { console.error(e.message); process.exit(1); });

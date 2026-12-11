// Run against a staged, patched official release, using synthetic backends only:
// METACUBEXD_UI=/path/to/stage PLAYWRIGHT_MODULE=/path/to/playwright/index.mjs node tests/test_mihomo_dashboard_browser.mjs
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {extname, resolve, sep} from 'node:path';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
if (!process.env.METACUBEXD_UI) throw new Error('Set METACUBEXD_UI to a staged patched release');
const root = resolve(process.env.METACUBEXD_UI);
const mime = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png'};
const server = createServer(async (req, res) => {
  const path = new URL(req.url, 'http://localhost').pathname;
  const file = resolve(root, '.' + (path === '/ui/' ? '/index.html' : path.replace(/^\/ui/, '')));
  if (!path.startsWith('/ui/') || !file.startsWith(root + sep)) { res.writeHead(404); res.end(); return; }
  try {
    const content = await readFile(file);
    res.writeHead(200, {'Content-Type': mime[extname(file)] || 'application/octet-stream'});
    res.end(content);
  } catch { res.writeHead(404); res.end(); }
});
await new Promise(done => server.listen(0, '127.0.0.1', done));
const base = `http://127.0.0.1:${server.address().port}`;
let browser;
try {
  browser = await chromium.launch({headless: true});
  for (const width of [1280, 390]) {
    const context = await browser.newContext({viewport: {width, height: 1000}, locale: 'en-US', serviceWorkers: 'block'});
    try {
      await context.addInitScript(() => {
        localStorage.setItem('selectedEndpoint', 'dns-test');
        localStorage.setItem('endpointList', JSON.stringify([{id: 'dns-test', url: 'https://mihomo.example.test', secret: 'fixture-secret'}]));
        localStorage.setItem('curTheme', 'dark');
      });
      let failSnapshot = false;
      const errors = [], writes = [], snapshots = [], bundles = [];
      const page = await context.newPage();
      page.on('pageerror', error => errors.push(error.message));
      page.on('request', request => { if (request.url().includes('workbench-config-')) bundles.push(request.url()); });
      await page.route('https://mihomo.example.test/**', async route => {
        const request = route.request(), path = new URL(request.url()).pathname;
        if (!['GET', 'OPTIONS'].includes(request.method())) writes.push(path);
        if (path === '/ui/workbench-dns.json') {
          snapshots.push(request.headers());
          return route.fulfill(failSnapshot ? {status: 404, json: {}} : {json: {
            schema: 1, source: 'saved-config', dns: {enable: true, 'enhanced-mode': 'redir-host',
              nameserver: ['https://cloudflare-dns.com/dns-query', '172.16.213.102'], 'nameserver-hidden-count': 2},
          }});
        }
        const config = {port: 7890, 'socks-port': 7891, 'redir-port': 0, 'tproxy-port': 0, 'mixed-port': 7893,
          mode: 'rule', 'log-level': 'info', 'allow-lan': false, 'unified-delay': false, ipv6: false,
          tun: {enable: false, device: 'utun', stack: 'system', 'dns-hijack': null,
            'auto-route': true, 'auto-detect-interface': true, 'file-descriptor': 0}};
        return route.fulfill({json: path === '/version' ? {meta: true, version: 'v1.19.34'} :
          path === '/configs' ? config : path === '/proxies' ? {proxies: {}} : {}});
      });
      await page.routeWebSocket('wss://mihomo.example.test/**', () => {});
      await page.route('https://api.github.com/**', route => {
        const release = {tag_name: 'v1.280.0', body: '', assets: []};
        return route.fulfill({json: new URL(route.request().url()).pathname.endsWith('/releases') ? [release] : release});
      });
      async function showDns() {
        if (width < 640) await page.getByRole('button', {name: 'DNS Query', exact: true}).click();
        await page.getByTestId('workbench-dns').waitFor();
      }
      await page.goto(`${base}/ui/#/config`);
      await showDns();
      await page.waitForFunction(() => document.querySelector('[data-testid="workbench-dns-mode"]')?.textContent === 'redir-host');
      const panel = page.getByTestId('workbench-dns');
      assert.match(await panel.innerText(), /已保存配置/);
      assert.match(await panel.innerText(), /172\.16\.213\.102/);
      assert.match(await panel.innerText(), /2 个自定义 DNS/);
      assert.equal(await panel.locator('input,select,textarea,button').count(), 0);
      assert.ok(snapshots.length > 0);
      assert.ok(snapshots.every(headers => headers.authorization === 'Bearer fixture-secret'));
      assert.ok(bundles.length > 0, 'The router must load the versioned patched bundle');
      await panel.scrollIntoViewIfNeeded();
      await page.waitForTimeout(500); // Complete the upstream page transition before capture.
      if (process.env.DNS_SCREENSHOT_DIR) await page.screenshot({path: `${process.env.DNS_SCREENSHOT_DIR}/patched-${width}.png`});
      const dialog = page.waitForEvent('dialog');
      const click = page.getByRole('button', {name: 'Panel v1.279.1', exact: true}).click();
      const notice = await dialog;
      assert.equal(notice.type(), 'alert');
      assert.match(notice.message(), /wb mihomo update ui/);
      await notice.dismiss();
      await click;
      failSnapshot = true;
      await page.reload();
      await showDns();
      await page.waitForFunction(() => document.querySelector('[data-testid="workbench-dns-status"]')?.textContent.includes('无法读取'));
      assert.equal(await page.getByTestId('workbench-dns-mode').innerText(), 'unknown');
      assert.doesNotMatch(await panel.innerText(), /172\.16\.213\.102/);
      assert.deepEqual(errors, []);
      assert.deepEqual(writes, []);
      assert.equal(await page.evaluate(() => localStorage.getItem('selectedEndpoint')), 'dns-test');
      console.log(`DNS production UI ${width}px: authenticated snapshot, read-only, missing snapshot, versioned route and update protection PASS`);
    } finally { await context.close(); }
  }
} finally {
  await browser?.close();
  await new Promise(done => server.close(done));
}

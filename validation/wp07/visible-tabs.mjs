// Controlled UI workload: ephemeral credentials stay in the SSH pipe and memory.
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { writeFile, mkdir } from 'node:fs/promises';
import net from 'node:net';
import assert from 'node:assert/strict';
import path from 'node:path';
const { chromium } = createRequire(import.meta.url)('playwright');
const key = process.env.MM_QA_KEY_PATH;
assert(key, 'MM_QA_KEY_PATH must identify the owner-managed SSH key');
const opts = ['-F', '.ssh/config', '-i', key, '-o', 'UserKnownHostsFile=.ssh/known_hosts',
  '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes'];
const base = '/home/gabriele/rust-develop/minimalMonitor/validation/wp07/';
const run = process.env.MM_QA_REMOTE_RUN || 'run-20261212';
const binaryRun = process.env.MM_QA_BINARY_RUN || 'run-fixes-20261028';
assert(/^run-[a-zA-Z0-9_-]+$/.test(run) && /^run-[a-zA-Z0-9_-]+$/.test(binaryRun));
const burst = process.env.MM_QA_LOGIN_BURST === '1' ? ' --login-burst' : '';
const command = `cd ${base}${run} && python3 validation/wp07/measure-linux.py ` +
  `${base}${binaryRun}/target/release/minimalmonitor --seconds 120 --browser-bridge${burst}`;
const remote = spawn('ssh', [...opts, 'remote-dev', command], { stdio: ['ignore', 'pipe', 'pipe'] });
let remoteError = '', output = '', bridge;
remote.stderr.on('data', data => { remoteError += data.toString(); });
const remoteExit = new Promise((resolve, reject) => {
  remote.on('error', reject);
  remote.on('close', resolve);
});
const bridgeReady = new Promise((resolve, reject) => {
  const timer = setTimeout(() => reject(new Error('bridge startup deadline')), 90000);
  remote.stdout.on('data', data => {
    output += data.toString();
    let newline;
    while ((newline = output.indexOf('\n')) >= 0) {
      const line = output.slice(0, newline); output = output.slice(newline + 1);
      if (line.startsWith('WP07_BROWSER_BRIDGE ')) {
        bridge = JSON.parse(line.slice('WP07_BROWSER_BRIDGE '.length));
        clearTimeout(timer); resolve(bridge);
      }
    }
  });
  remoteExit.then(code => { clearTimeout(timer); if (!bridge) reject(new Error(`remote exited ${code}`)); }, reject);
});
let tunnel, browsers = [], failure, result;
try {
  const { port, cookie } = await bridgeReady;
  tunnel = spawn('ssh', [...opts, '-v', '-N', '-L', `127.0.0.1:${port}:127.0.0.1:${port}`,
    '-o', 'ExitOnForwardFailure=yes', 'remote-dev'], { stdio: ['ignore', 'ignore', 'pipe'] });
  await new Promise((resolve, reject) => {
    let diagnostics = '';
    const timer = setTimeout(() => reject(new Error('SSH forward setup deadline')), 10000);
    tunnel.stderr.on('data', data => {
      diagnostics += data.toString();
      if (diagnostics.includes(`Local forwarding listening on 127.0.0.1 port ${port}.`)) {
        clearTimeout(timer); resolve();
      }
    });
    tunnel.on('exit', code => { clearTimeout(timer); reject(new Error(`SSH forward exited ${code}`)); });
    tunnel.on('error', reject);
  });
  let connected = false;
  for (let i = 0; i < 80 && !connected; i++) {
    connected = await new Promise(resolve => {
      const s = net.connect(port, '127.0.0.1');
      s.once('connect', () => { s.destroy(); resolve(true); });
      s.once('error', () => resolve(false));
    });
    if (!connected) await new Promise(resolve => setTimeout(resolve, 100));
  }
  assert(connected, 'local SSH forwarding did not start');
  const origin = `http://localhost:${port}`;
  const tabs = [];
  for (let i = 0; i < 2; i++) {
    const browser = await chromium.launch({ channel: 'msedge', headless: false,
      args: [`--window-position=${i * 800},0`, '--window-size=800,900',
        '--disable-backgrounding-occluded-windows'] });
    browsers.push(browser);
    const context = await browser.newContext({ viewport: null });
    const equals = cookie.indexOf('=');
    await context.addCookies([{ name: cookie.slice(0, equals), value: cookie.slice(equals + 1),
      domain: 'localhost', path: '/', httpOnly: true, sameSite: 'Lax' }]);
    const page = await context.newPage();
    const polls = [];
    page.on('response', response => {
      if (new URL(response.url()).pathname === '/api/v1/summary') polls.push(response.status());
    });
    await page.goto(origin + '/');
    await page.waitForURL(origin + '/');
    await page.waitForSelector('.monitor-grid');
    assert.equal(await page.locator('.monitor-grid .card').count(), 15);
    tabs.push({ page, polls });
  }
  const visibility = [];
  for (let i = 0; i < 9; i++) {
    visibility.push(await Promise.all(tabs.map(({ page }) => page.evaluate(() => document.visibilityState))));
    await new Promise(resolve => setTimeout(resolve, 5000));
  }
  assert(visibility.every(pair => pair.every(value => value === 'visible')), 'a dashboard was not visible');
  assert(tabs.every(({ polls }) => polls.length >= 3 && polls.every(code => code === 200)), 'polling failed');
  result = { passed: true, browser: await browsers[0].version(), windows: 2,
    monitor_cards_per_window: 15, observed_visibility: visibility,
    summary_response_statuses: tabs.map(({ polls }) => polls), observation_seconds: 45,
    limitation: 'Two visible browser windows on Windows; service and controlled monitors on the development host; no Telegram or fault phase.' };
} catch (error) {
  failure = error;
} finally {
  for (const browser of browsers) await browser.close();
  if (tunnel) tunnel.kill();
}
const code = await remoteExit;
if (code !== 0) failure ||= new Error(`remote exercise exited ${code}: ${remoteError.slice(-500)}`);
if (failure) throw failure;
const evidence = path.resolve(process.env.MM_QA_TABS_EVIDENCE || 'validation/wp07/evidence/20261212/visible-tabs.json');
assert(evidence.startsWith(path.resolve('validation/wp07/evidence') + path.sep));
await mkdir(path.dirname(evidence), { recursive: true });
await writeFile(evidence, JSON.stringify(result, null, 2), { flag: 'wx' });
console.log(JSON.stringify(result, null, 2));

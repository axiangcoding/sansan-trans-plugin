// Manual check on a real YouTube page (element capture; no user gesture needed).
//
//   node tools/e2e/youtube.mjs --url=https://www.youtube.com/watch?v=... [--seconds=40] [--proxy=http://127.0.0.1:7890]
//
// The local service must be running. A screenshot goes to tools/e2e/shots.

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const here = path.dirname(fileURLToPath(import.meta.url));
const EXTENSION = path.resolve(here, '../../extension');
const SHOTS = path.join(here, 'shots');
const args = Object.fromEntries(
  process.argv.slice(2).map((arg) => {
    // Split on the first '=' only: URLs contain '=' themselves.
    const index = arg.indexOf('=');
    return index < 0
      ? [arg.replace(/^--/, ''), 'true']
      : [arg.slice(0, index).replace(/^--/, ''), arg.slice(index + 1)];
  })
);
const url = args.url || 'https://www.youtube.com/watch?v=jNQXAC9IVRw';
const seconds = Number(args.seconds || 40);
const proxy = args.proxy || '';
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (...parts) => console.log(new Date().toISOString().slice(11, 19), ...parts);

const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sansan-yt-'));
const browser = await puppeteer.launch({
  executablePath:
    process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  headless: true,
  userDataDir,
  protocolTimeout: 60000,
  ignoreDefaultArgs: ['--disable-extensions'],
  args: [
    '--enable-unsafe-extension-debugging',
    '--autoplay-policy=no-user-gesture-required',
    '--no-first-run',
    '--lang=en-US',
    '--window-size=1366,860',
    ...(proxy ? [`--proxy-server=${proxy}`] : []),
  ],
});

let failed = false;
try {
  fs.mkdirSync(SHOTS, { recursive: true });
  const session = await browser.target().createCDPSession();
  const { id } = await session.send('Extensions.loadUnpacked', { path: EXTENSION });
  const workerTarget = await browser.waitForTarget(
    (candidate) => candidate.type() === 'service_worker',
    { timeout: 20000 }
  );
  const worker = await workerTarget.worker();

  const page = await browser.newPage();
  await page.setViewport({ width: 1366, height: 780 });
  page.on('pageerror', (error) => log('[pageerror]', error.message));
  page.on('console', (message) => {
    if (message.type() === 'error' || message.text().includes('[sansan]')) {
      log('[page]', message.type(), message.text().slice(0, 300));
    }
  });
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  log('after goto:', page.url());
  await sleep(3000);
  log('title:', await page.title(), '| url:', page.url());

  // Cookie / consent dialogs (depends on the exit region).
  for (const selector of [
    'button[aria-label="Accept all"]',
    'button[aria-label="Accept the use of cookies and other data for the purposes described"]',
    'button.ytp-button.ytp-consent-button',
  ]) {
    const button = await page.$(selector);
    if (button) {
      log('clicking consent button', selector);
      await button.click().catch(() => {});
      await sleep(1500);
    }
  }

  await page.waitForSelector('#movie_player video.html5-main-video', { timeout: 30000 });
  await page.evaluate(() => {
    const video = document.querySelector('#movie_player video.html5-main-video');
    video.muted = false;
    video.play().catch(() => {});
  });
  // YouTube can take a while to fetch the first segments; wait for real playback.
  await page
    .waitForFunction(
      () => {
        const video = document.querySelector('#movie_player video.html5-main-video');
        return video && video.readyState >= 2 && video.currentTime > 0.3;
      },
      { timeout: 60000 }
    )
    .catch(() => log('warning: video did not start within 60 s'));
  log(
    'video:',
    await page.evaluate(() => {
      const video = document.querySelector('#movie_player video.html5-main-video');
      return `playing=${!video.paused} t=${video.currentTime.toFixed(1)} readyState=${video.readyState}`;
    })
  );
  log('player:', await page.evaluate(() => {
    const player = document.querySelector('#movie_player');
    const overlay = document.querySelector('#sansan-overlay');
    return JSON.stringify({
      player: Boolean(player),
      overlayAttached: Boolean(overlay && player.contains(overlay)),
      playerSize: player ? [player.clientWidth, player.clientHeight] : null,
    });
  }));

  const tabId = await worker.evaluate(async () => {
    const tabs = await chrome.tabs.query({});
    return tabs.find((tab) => tab.url && tab.url.startsWith('https://www.youtube.com/watch'))?.id ?? null;
  });
  const popup = await browser.newPage();
  await popup.goto(`chrome-extension://${id}/popup/popup.html`);
  await popup.waitForFunction(() => document.getElementById('toggle')?.textContent.length > 0);
  await page.bringToFront();
  const started = await popup.evaluate(
    (tab) => chrome.runtime.sendMessage({ type: 'sansan/cmd-start', tabId: tab }),
    tabId
  );
  log('start ->', JSON.stringify(started));
  if (!started?.ok) throw new Error(started?.error);

  const seen = [];
  const deadline = Date.now() + seconds * 1000;
  let shot = false;
  while (Date.now() < deadline) {
    const current = await page.evaluate(
      () => document.querySelector('.sansan-line--cur .sansan-zh')?.textContent || ''
    );
    if (current && current !== seen[seen.length - 1]) {
      seen.push(current);
      log('subtitle:', current);
      if (seen.length === 3 && !shot) {
        shot = true;
        await page.screenshot({ path: path.join(SHOTS, 'youtube.png') });
      }
    }
    await sleep(250);
  }
  const status = await popup.evaluate(() => chrome.runtime.sendMessage({ type: 'sansan/get-status' }));
  log('status ->', JSON.stringify({ mode: status.mode, connection: status.connection, error: status.error, level: status.level }));
  log(seen.length >= 2 ? 'PASS' : 'FAIL');
  if (seen.length < 2) failed = true;
  await popup.evaluate(() => chrome.runtime.sendMessage({ type: 'sansan/cmd-stop' }));
} catch (error) {
  failed = true;
  log('ERROR', error.stack || error);
} finally {
  await browser.close();
  fs.rmSync(userDataDir, { recursive: true, force: true });
}
process.exit(failed ? 1 : 0);

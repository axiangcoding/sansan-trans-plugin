// Check the extension on a real video page (YouTube or Twitch).
//
//   node tools/e2e/site.mjs --url=<page> [--seconds=40] [--quiet] [--proxy=http://127.0.0.1:7890]
//
// The local service must be running. Tab capture needs a real user gesture,
// so this run falls back to video-element capture. No screenshots are taken.
// Subtitles are printed unless --quiet is given; use it when the content of
// the stream is unknown.

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const here = path.dirname(fileURLToPath(import.meta.url));
const EXTENSION = path.resolve(here, '../../extension');
const args = Object.fromEntries(
  process.argv.slice(2).map((arg) => {
    // Split on the first '=' only: URLs contain '=' themselves.
    const index = arg.indexOf('=');
    return index < 0
      ? [arg.replace(/^--/, ''), 'true']
      : [arg.slice(0, index).replace(/^--/, ''), arg.slice(index + 1)];
  })
);

const url = args.url;
if (!url) {
  console.error('Usage: node site.mjs --url=<YouTube or Twitch page> [--seconds=40] [--quiet]');
  process.exit(2);
}
const seconds = Number(args.seconds || 40);
const proxy = args.proxy || '';
const quiet = args.quiet === 'true';
const origin = new URL(url).origin;

function chromePath() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  const candidates = [
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
  ];
  const found = candidates.find((candidate) => fs.existsSync(candidate));
  if (!found) throw new Error('Chrome not found; set CHROME_PATH');
  return found;
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (...parts) => console.log(new Date().toISOString().slice(11, 19), ...parts);

const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sansan-site-'));
const browser = await puppeteer.launch({
  executablePath: chromePath(),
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
    if (message.type() === 'error' && message.text().includes('[sansan]')) {
      log('[page]', message.text().slice(0, 300));
    }
  });
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  log('after goto:', page.url());
  await sleep(3000);
  log('title:', await page.title());

  // Cookie banners and Twitch's mature-content gate.
  for (const label of ['Accept all', 'Accept the use of cookies and other data for the purposes described', 'Start Watching']) {
    const clicked = await page.evaluate((text) => {
      const wanted = text.toLowerCase();
      const button = [...document.querySelectorAll('button')].find(
        (b) =>
          b.offsetParent !== null &&
          (b.textContent.trim().toLowerCase() === wanted || (b.getAttribute('aria-label') || '').toLowerCase() === wanted)
      );
      if (button) {
        button.click();
        return true;
      }
      return false;
    }, label);
    if (clicked) {
      log('clicked:', label);
      await sleep(1500);
    }
  }

  await page.waitForSelector('video', { timeout: 30000 });
  await page.evaluate(() => {
    const video = document.querySelector('video');
    video.muted = false;
    video.play().catch(() => {});
  });
  await page
    .waitForFunction(
      () => {
        const video = document.querySelector('video');
        return video && video.readyState >= 2 && video.currentTime > 0.3;
      },
      { timeout: 60000 }
    )
    .catch(() => log('warning: video did not start within 60 s'));
  log(
    'player:',
    await page.evaluate(() => {
      const player = document.querySelector('#movie_player, [data-a-target="video-player"]');
      const overlay = document.querySelector('#sansan-overlay');
      return JSON.stringify({
        player: Boolean(player),
        overlayAttached: Boolean(overlay && player && player.contains(overlay)),
        playerSize: player ? [player.clientWidth, player.clientHeight] : null,
      });
    })
  );

  const tabId = await worker.evaluate(async (site) => {
    const tabs = await chrome.tabs.query({});
    return tabs.find((tab) => tab.url && tab.url.startsWith(site))?.id ?? null;
  }, origin);
  if (tabId == null) throw new Error('page tab not found');

  // Commands go through the popup page: a context never receives its own
  // runtime messages, so the service worker cannot message itself.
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
  let reported = false;
  while (Date.now() < deadline) {
    const current = await page.evaluate(
      () => document.querySelector('.sansan-line--cur .sansan-zh')?.textContent || ''
    );
    if (current && current !== seen[seen.length - 1]) {
      seen.push(current);
      log('subtitle:', quiet ? `(${current.length} chars)` : current);
      if (seen.length === 2 && !reported) {
        reported = true;
        const status = await popup.evaluate(() => chrome.runtime.sendMessage({ type: 'sansan/get-status' }));
        log(
          'status ->',
          JSON.stringify({
            mode: status.mode,
            connection: status.connection,
            error: status.error,
            level: status.level,
            asr: status.server?.asr,
            mt: status.server?.mt,
          })
        );
      }
    }
    await sleep(250);
  }

  log(`distinct subtitles seen: ${seen.length}`);
  if (seen.length < 2) {
    failed = true;
    log('FAIL: expected at least two subtitles (is there English or Russian speech on this page?)');
  } else {
    log('PASS');
  }
  await popup.evaluate(() => chrome.runtime.sendMessage({ type: 'sansan/cmd-stop' }));
} catch (error) {
  failed = true;
  log('ERROR', error.stack || error);
} finally {
  await browser.close();
  fs.rmSync(userDataDir, { recursive: true, force: true });
}
process.exit(failed ? 1 : 0);

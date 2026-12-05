// End-to-end check: load the extension into Chrome, play a bundled speech
// sample on the self-test page, and wait for Chinese subtitles to appear.
//
//   node tools/e2e/run.mjs [--mode=auto|element|tab-sim] [--lang=en|ru] [--seconds=25] [--shots]
//
// Modes
//   auto      default capture mode; tab capture is refused without a real user
//             gesture, so this also exercises the fallback to element capture
//   element   video.captureStream() inside the content script
//   tab-sim   tab-capture pipeline with the two pieces that cannot be automated
//             (the gesture-gated stream id and the tab media source) replaced
//             by a looped speech sample
//
// Real tab capture needs the user to invoke the extension (toolbar icon or
// Alt+Shift+S), which no automation can do; check it by hand on the self-test
// page.
//
// Requires the local service to be running (start.bat) and puppeteer-core
// (npm install in this folder). With --shots, screenshots of the self-test
// page go to tools/e2e/shots.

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
const mode = args.mode || 'auto';
if (!['auto', 'element', 'tab-sim'].includes(mode)) {
  console.error(`Unknown mode '${mode}'. Use auto, element or tab-sim.`);
  process.exit(2);
}
const shots = args.shots === 'true';
const lang = args.lang || 'en';
const seconds = Number(args.seconds || 25);
const base = args.base || 'http://127.0.0.1:18765';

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

async function loadExtension(browser, extensionPath) {
  // Branded Chrome 137+ ignores --load-extension, so use the DevTools protocol.
  const session = await browser.target().createCDPSession();
  try {
    const { id } = await session.send('Extensions.loadUnpacked', { path: extensionPath });
    return id;
  } catch (error) {
    throw new Error(
      `Could not load the extension through DevTools (${error.message}). ` +
        'Use Chrome 126+ or set CHROME_PATH to a Chrome for Testing / Chromium binary.'
    );
  }
}

function simulatedTabExtension() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sansan-e2e-ext-'));
  fs.cpSync(EXTENSION, dir, { recursive: true });

  const backgroundFile = path.join(dir, 'background.js');
  const background = fs.readFileSync(backgroundFile, 'utf8');
  const patchedBackground = background.replace(
    'streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });',
    "streamId = 'simulated';"
  );
  if (patchedBackground === background) throw new Error('background.js patch did not apply');
  fs.writeFileSync(backgroundFile, patchedBackground);

  const offscreenFile = path.join(dir, 'offscreen', 'offscreen.js');
  const offscreen = fs.readFileSync(offscreenFile, 'utf8');
  const patchedOffscreen = offscreen.replace(
    /const stream = await navigator\.mediaDevices\.getUserMedia\(\{[\s\S]*?\n {2}\}\);/,
    'const stream = await simulatedTabStream();'
  );
  if (patchedOffscreen === offscreen) throw new Error('offscreen.js patch did not apply');
  const helper = `
async function simulatedTabStream() {
  const context = new AudioContext();
  const data = await (await fetch('${base}/dev/sample/${lang}')).arrayBuffer();
  const buffer = await context.decodeAudioData(data);
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.loop = true;
  const sink = context.createMediaStreamDestination();
  source.connect(sink);
  source.start();
  return sink.stream;
}
`;
  fs.writeFileSync(offscreenFile, patchedOffscreen + helper);
  return dir;
}

async function checkOptionsPage(browser, extensionId) {
  const options = await browser.newPage();
  const errors = [];
  options.on('pageerror', (error) => errors.push(error.message));
  await options.goto(`chrome-extension://${extensionId}/options/options.html`);
  await options.waitForSelector('#test');
  await options.click('#test');
  await options.waitForFunction(
    () => document.getElementById('testResult').classList.contains('ok'),
    { timeout: 10000 }
  );
  const result = await options.$eval('#testResult', (element) => element.textContent);
  log('options: test connection ->', result);
  await options.close();
  if (errors.length) throw new Error(`options page errors: ${errors.join('; ')}`);
}

async function main() {
  if (shots) fs.mkdirSync(SHOTS, { recursive: true });
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sansan-e2e-'));
  const extensionPath = mode === 'tab-sim' ? simulatedTabExtension() : EXTENSION;
  const browser = await puppeteer.launch({
    executablePath: chromePath(),
    headless: true,
    userDataDir,
    protocolTimeout: 30000,
    // Puppeteer disables extensions by default.
    ignoreDefaultArgs: ['--disable-extensions'],
    args: [
      '--enable-unsafe-extension-debugging',
      '--autoplay-policy=no-user-gesture-required',
      '--no-first-run',
      '--lang=zh-CN',
      '--window-size=1280,820',
    ],
  });

  let failed = false;
  try {
    const extensionId = await loadExtension(browser, extensionPath);
    log(`extension loaded: ${extensionId} (mode ${mode})`);
    const workerTarget = await browser.waitForTarget(
      (candidate) => candidate.type() === 'service_worker' && candidate.url().endsWith('/background.js'),
      { timeout: 20000 }
    );
    const worker = await workerTarget.worker();

    const page = await browser.newPage();
    await page.setViewport({ width: 1280, height: 760 });
    page.on('console', (message) => {
      if (!message.text().includes('favicon')) log('[page]', message.type(), message.text());
    });
    page.on('pageerror', (error) => log('[pageerror]', error.message));
    await page.goto(`${base}/dev/`, { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#movie_player video');
    await sleep(800);

    const tabId = await worker.evaluate(async (url) => {
      const tabs = await chrome.tabs.query({});
      return tabs.find((tab) => tab.url && tab.url.startsWith(url))?.id ?? null;
    }, base);
    if (tabId == null) throw new Error('dev page tab not found');
    await worker.evaluate(
      (value) => chrome.storage.local.set({ captureMode: value }),
      mode === 'tab-sim' ? 'tab' : mode
    );

    await page.click(`button[data-src="/dev/sample/${lang}"]`);
    await page.waitForFunction(() => {
      const video = document.querySelector('video');
      return video && !video.paused && video.currentTime > 0.2;
    });

    // Commands go through the popup page: a context never receives its own
    // runtime messages, so the service worker cannot message itself.
    const popup = await browser.newPage();
    await popup.setViewport({ width: 340, height: 520 });
    popup.on('pageerror', (error) => log('[popup error]', error.message));
    await popup.goto(`chrome-extension://${extensionId}/popup/popup.html`);
    await popup.waitForFunction(() => document.getElementById('toggle')?.textContent.length > 0);
    await page.bringToFront();
    const send = (message) => popup.evaluate((payload) => chrome.runtime.sendMessage(payload), message);

    const started = await send({ type: 'sansan/cmd-start', tabId });
    log('start ->', JSON.stringify(started));
    if (!started?.ok) throw new Error(`start failed: ${started?.error}`);

    const seen = [];
    const deadline = Date.now() + seconds * 1000;
    let captured = false;
    while (Date.now() < deadline) {
      const current = await page.evaluate(
        () => document.querySelector('.sansan-line--cur .sansan-zh')?.textContent || ''
      );
      if (current && current !== seen[seen.length - 1]) {
        seen.push(current);
        log('subtitle:', current);
      }
      if (seen.length === 2 && !captured) {
        captured = true;
        const status = await send({ type: 'sansan/get-status' });
        log('status ->', JSON.stringify(status));
        if (shots) {
          await page.screenshot({ path: path.join(SHOTS, `player-${mode}-${lang}.png`) });
          await popup.bringToFront();
          await sleep(500);
          await popup.screenshot({ path: path.join(SHOTS, `popup-${mode}-${lang}.png`) });
          await page.bringToFront();
        }
      }
      await sleep(200);
    }

    log(`distinct subtitles seen: ${seen.length}`);
    if (seen.length < 2) {
      failed = true;
      log('FAIL: expected at least two subtitles');
      if (shots) await page.screenshot({ path: path.join(SHOTS, `failure-${mode}-${lang}.png`) });
      log('status ->', JSON.stringify(await send({ type: 'sansan/get-status' })));
    } else {
      log('PASS');
    }

    const stopped = await send({ type: 'sansan/cmd-stop' });
    log('stop ->', JSON.stringify(stopped));
    await sleep(600);
    const hidden = await page.evaluate(() =>
      document.querySelector('.sansan-lines')?.classList.contains('is-hidden')
    );
    log('overlay hidden after stop:', hidden);
    if (!hidden) failed = true;

    await checkOptionsPage(browser, extensionId);
  } catch (error) {
    failed = true;
    log('ERROR', error.stack || error);
  } finally {
    await browser.close();
    fs.rmSync(userDataDir, { recursive: true, force: true });
    if (extensionPath !== EXTENSION) fs.rmSync(extensionPath, { recursive: true, force: true });
  }
  process.exit(failed ? 1 : 0);
}

main();

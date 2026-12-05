// Content script: subtitle overlay plus the video-element capture fallback.
//
// It never talks to the local service itself. Captured audio goes to the
// service worker as base64 PCM, and subtitle events come back from the
// offscreen document through the service worker.

import { MSG, onMessage } from './messages.js';
import { getSettings } from './settings.js';
import { bufferToBase64, floatToPcm16 } from './pcm.js';
import { Overlay } from './overlay.js';

const overlay = new Overlay();
const state = {
  tabId: null,
  connection: 'closed',
  error: '',
  debug: false,
};
let capture = null;
let captureWanted = false;
let lastSettings = null;

const text = (key, fallback) => chrome.i18n.getMessage(key) || fallback;
const debug = (...args) => {
  if (state.debug) console.log('[sansan]', ...args);
};

function findPlayer() {
  return (
    document.querySelector('#movie_player') || // YouTube and the self-test page
    document.querySelector('.html5-video-player') ||
    document.querySelector('[data-a-target="video-player"]') // Twitch
  );
}

function findVideo() {
  return (
    document.querySelector('#movie_player video.html5-main-video') ||
    document.querySelector('#movie_player video') ||
    document.querySelector('video')
  );
}

// YouTube swaps the player element on some navigations; re-attach when that happens.
setInterval(() => {
  const player = findPlayer();
  if (player && !overlay.attached) overlay.attach(player);
}, 1500);

function refreshOverlayStatus() {
  if (state.connection === 'ready') {
    overlay.setStatus('listening', text('statusListening', 'Sansan · 正在监听'));
  } else if (state.connection === 'error') {
    overlay.setStatus('error', state.error || text('statusError', 'Sansan · 出错了'));
  } else if (state.connection === 'closed') {
    overlay.setStatus('idle', '');
  } else {
    overlay.setStatus('connecting', text('statusConnecting', 'Sansan · 正在连接本地服务…'));
  }
}

function handleServerEvent(event) {
  switch (event.type) {
    case 'subtitle':
      overlay.showSubtitle(event);
      break;
    case 'status': // connection status of the offscreen session
      state.connection = event.connection;
      state.error = event.error || '';
      refreshOverlayStatus();
      break;
    case 'info':
      overlay.setStatus('listening', event.message);
      break;
    case 'error':
      overlay.setStatus('error', event.message || 'error');
      break;
    default:
      break;
  }
}

function sendAudio(samples) {
  chrome.runtime
    .sendMessage({ type: MSG.TAB_AUDIO, pcm: bufferToBase64(floatToPcm16(samples)) })
    .catch(() => {});
}

async function startElementCapture(settings) {
  if (capture) return { ok: true };
  captureWanted = true;
  lastSettings = settings;
  state.debug = Boolean(settings.debug);
  const video = findVideo();
  if (!video || typeof video.captureStream !== 'function') {
    return { ok: false, error: text('errNoVideo', '未找到可捕获的视频元素') };
  }
  try {
    const stream = video.captureStream();
    const track = stream.getAudioTracks()[0];
    if (!track) throw new Error(text('errNoAudioTrack', '视频元素没有可捕获的音轨'));
    // ScriptProcessorNode instead of an AudioWorklet: worklet modules cannot be
    // loaded from a content script on pages with a strict CSP. The context
    // resamples the element's audio to 16 kHz for us.
    const context = new AudioContext({ sampleRate: 16000 });
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(2048, 1, 1);
    processor.onaudioprocess = (event) => sendAudio(event.inputBuffer.getChannelData(0));
    source.connect(processor);
    processor.connect(context.destination); // required to run; output stays silent
    await context.resume();

    const onEnded = () => {
      debug('video track ended');
      teardownElementCapture();
      retryElementCapture();
    };
    track.addEventListener('ended', onEnded);
    capture = { stream, track, context, source, processor, onEnded };
    return { ok: true };
  } catch (error) {
    state.error = String(error?.message || error);
    return { ok: false, error: state.error };
  }
}

// The player may replace its video element; capture the new one automatically.
async function retryElementCapture() {
  await new Promise((resolve) => setTimeout(resolve, 1000));
  if (!captureWanted || capture) return;
  const result = await startElementCapture(lastSettings);
  if (!result.ok) overlay.setStatus('error', result.error);
}

function teardownElementCapture() {
  if (capture) {
    capture.track.removeEventListener('ended', capture.onEnded);
    capture.processor.onaudioprocess = null;
    capture.stream.getTracks().forEach((track) => track.stop());
    capture.context.close().catch(() => {});
    capture = null;
  }
}

function stopElementCapture() {
  captureWanted = false;
  teardownElementCapture();
  state.connection = 'closed';
  overlay.clear();
  overlay.setStatus('idle', '');
  return { ok: true };
}

function handleMessage(message) {
  switch (message.type) {
    case MSG.OFFSCREEN_EVENT:
      if (message.tabId == null || state.tabId == null || message.tabId === state.tabId) {
        handleServerEvent(message.event);
      }
      return undefined; // broadcast: no response
    case MSG.TAB_START:
      return startElementCapture(message.settings);
    case MSG.TAB_STOP:
      return stopElementCapture();
    case MSG.TAB_PING:
      return { ok: true };
    case MSG.TAB_PROBE:
      return { ok: true, hasPlayer: Boolean(findPlayer() && findVideo()) };
    default:
      return undefined;
  }
}

async function init() {
  onMessage(handleMessage);
  // chrome.tabs is not available to content scripts, so ask the service worker.
  try {
    const response = await chrome.runtime.sendMessage({ type: MSG.TAB_HELLO });
    state.tabId = response?.tabId ?? null;
  } catch {
    // Events from the offscreen document carry the tab id, so this is optional.
  }
  overlay.applySettings(await getSettings());
  const player = findPlayer();
  if (player) overlay.attach(player);
  chrome.storage.onChanged.addListener(async (_changes, area) => {
    if (area !== 'local') return;
    const settings = await getSettings();
    state.debug = Boolean(settings.debug);
    overlay.applySettings(settings);
  });
}

init().catch((error) => console.error('[sansan] content script init failed', error));

// Service worker: starts and stops capture, relays between the offscreen
// document and the page, and tells the popup what is going on.
//
// Two capture paths feed the same session:
//   'tab'     tabCapture inside the offscreen document (default)
//   'element' video.captureStream() in the content script; its PCM is relayed
//             through here to the offscreen document
//
// The offscreen document owns the WebSocket to the local service in both
// cases: a content script cannot open one on YouTube (Content Security
// Policy), and an offscreen document cannot message content scripts directly.

import { MSG, onMessage } from './lib/messages.js';
import { getSettings } from './lib/settings.js';

const state = { mode: null, tabId: null, status: 'idle', error: '' };

const YOUTUBE_HOSTS = new Set(['www.youtube.com', 'youtube.com', 'www.youtube-nocookie.com']);
const YOUTUBE_PATHS = ['/watch', '/live/', '/embed/'];
const TWITCH_HOSTS = new Set(['www.twitch.tv', 'twitch.tv']);

function isSupportedUrl(url) {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    if (parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost') {
      return parsed.pathname.startsWith('/dev');
    }
    if (YOUTUBE_HOSTS.has(parsed.hostname)) {
      return YOUTUBE_PATHS.some((path) => parsed.pathname.startsWith(path));
    }
    // Twitch has no fixed video path: /<channel> is a live stream and
    // /videos/<id> a recording, so the page itself reports whether a player
    // is present (see TAB_PROBE).
    return TWITCH_HOSTS.has(parsed.hostname);
  } catch {
    return false;
  }
}

async function pingTab(tabId) {
  try {
    const response = await chrome.tabs.sendMessage(tabId, { type: MSG.TAB_PING });
    return Boolean(response?.ok);
  } catch {
    return false;
  }
}

async function ensureContentScript(tabId) {
  if (await pingTab(tabId)) return;
  await chrome.scripting.insertCSS({ target: { tabId }, files: ['content/content.css'] });
  await chrome.scripting.executeScript({ target: { tabId }, files: ['content/content.js'] });
  for (let attempt = 0; attempt < 10; attempt += 1) {
    if (await pingTab(tabId)) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error('content script did not start');
}

async function hasOffscreenDocument() {
  const contexts = await chrome.runtime.getContexts({ contextTypes: ['OFFSCREEN_DOCUMENT'] });
  return contexts.length > 0;
}

async function startOffscreen({ mode, streamId, tabId, settings }) {
  try {
    if (!(await hasOffscreenDocument())) {
      await chrome.offscreen.createDocument({
        url: 'offscreen/offscreen.html',
        reasons: ['USER_MEDIA', 'AUDIO_PLAYBACK'],
        justification: 'Capture the tab audio for translation and keep it audible.',
      });
    }
    const response = await chrome.runtime.sendMessage({
      type: MSG.OFFSCREEN_START,
      mode,
      streamId,
      tabId,
      settings,
    });
    return response?.ok ? { ok: true } : { ok: false, error: response?.error || 'offscreen capture failed' };
  } catch (error) {
    return { ok: false, error: String(error?.message || error) };
  }
}

async function start(tabId) {
  if (state.status === 'running' || state.status === 'starting') await stop();
  const tab = await chrome.tabs.get(tabId);
  if (!isSupportedUrl(tab.url)) {
    Object.assign(state, { mode: null, tabId: null, status: 'error', error: 'unsupported_page' });
    return { ok: false, error: 'unsupported_page' };
  }
  Object.assign(state, { mode: null, tabId, status: 'starting', error: '' });
  try {
    await ensureContentScript(tabId);
    const page = await chrome.tabs.sendMessage(tabId, { type: MSG.TAB_PROBE });
    if (!page?.hasPlayer) throw new Error('no_video');
    const settings = await getSettings();
    const auto = settings.captureMode === 'auto';
    let mode = settings.captureMode === 'element' ? 'element' : 'tab';
    let streamId = null;
    if (mode === 'tab') {
      try {
        streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
      } catch (error) {
        if (!auto) throw error;
        console.warn('[sansan] tab capture unavailable, using video element capture instead:', error);
        mode = 'element';
      }
    }
    let started = await startOffscreen({ mode, streamId, tabId, settings });
    if (!started.ok && mode === 'tab' && auto) {
      console.warn('[sansan] tab capture failed, using video element capture instead:', started.error);
      mode = 'element';
      started = await startOffscreen({ mode, streamId: null, tabId, settings });
    }
    if (!started.ok) throw new Error(started.error);
    if (mode === 'element') {
      const response = await chrome.tabs.sendMessage(tabId, { type: MSG.TAB_START, settings });
      if (!response?.ok) {
        await chrome.runtime.sendMessage({ type: MSG.OFFSCREEN_STOP }).catch(() => {});
        throw new Error(response?.error || 'video element capture failed');
      }
    }
    Object.assign(state, { mode, status: 'running' });
    return { ok: true, mode };
  } catch (error) {
    const message = String(error?.message || error);
    await stop();
    Object.assign(state, { status: 'error', error: message });
    return { ok: false, error: message };
  }
}

async function stop() {
  const { tabId } = state;
  try {
    await chrome.runtime.sendMessage({ type: MSG.OFFSCREEN_STOP }).catch(() => {});
    if (await hasOffscreenDocument()) await chrome.offscreen.closeDocument();
    // Tell the page to clear its overlay and stop capturing.
    if (tabId != null) {
      await chrome.tabs.sendMessage(tabId, { type: MSG.TAB_STOP }).catch(() => {});
    }
  } catch (error) {
    console.warn('[sansan] stop failed:', error);
  }
  Object.assign(state, { mode: null, tabId: null, status: 'idle', error: '' });
  return { ok: true };
}

async function getStatus() {
  const base = { mode: state.mode, tabId: state.tabId, status: state.status, error: state.error };
  if (state.status !== 'running' || state.tabId == null) return base;
  try {
    const live = await chrome.runtime.sendMessage({ type: MSG.OFFSCREEN_GET_STATE });
    if (!live) throw new Error('no response');
    return { ...base, ...live };
  } catch {
    return { ...base, status: 'error', error: 'session_lost' };
  }
}

onMessage((message, sender) => {
  switch (message.type) {
    case MSG.CMD_START:
      return start(message.tabId);
    case MSG.CMD_STOP:
      return stop();
    case MSG.GET_STATUS:
      return getStatus();
    case MSG.TAB_HELLO:
      return { tabId: sender.tab?.id ?? null };
    case MSG.OFFSCREEN_EVENT:
      // An offscreen document cannot reach content scripts directly, so it
      // publishes through the service worker, which wakes up for the message.
      if (message.tabId != null) {
        chrome.tabs
          .sendMessage(message.tabId, { type: MSG.OFFSCREEN_EVENT, tabId: message.tabId, event: message.event })
          .catch(() => {});
      }
      return null;
    case MSG.TAB_AUDIO:
      chrome.runtime.sendMessage({ type: MSG.OFFSCREEN_AUDIO, pcm: message.pcm }).catch(() => {});
      return null;
    default:
      return undefined;
  }
});

chrome.commands.onCommand.addListener(async (command) => {
  if (command !== 'toggle-translation') return;
  if (state.status === 'running' || state.status === 'starting') {
    await stop();
    return;
  }
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.id != null) await start(tab.id);
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabId === state.tabId) stop();
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (tabId === state.tabId && changeInfo.url && !isSupportedUrl(changeInfo.url)) stop();
});

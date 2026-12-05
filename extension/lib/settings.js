// User settings, stored in chrome.storage.local and shared by all contexts.

export const DEFAULT_SETTINGS = Object.freeze({
  serverUrl: 'ws://127.0.0.1:18765',
  sourceLang: 'auto', // auto | en | ru
  bilingual: true, // show the original text above the translation
  fontSize: 'medium', // small | medium | large
  bottomOffset: 12, // distance from the bottom of the player, in % of its height
  captureMode: 'auto', // auto | tab | element
  asrModel: '', // '' = whatever the server was started with
  debug: false,
});

const STORAGE_KEYS = Object.keys(DEFAULT_SETTINGS);

export async function getSettings() {
  const stored = await chrome.storage.local.get(STORAGE_KEYS);
  const settings = { ...DEFAULT_SETTINGS };
  for (const key of STORAGE_KEYS) {
    if (stored[key] !== undefined) settings[key] = stored[key];
  }
  return settings;
}

export async function setSettings(patch) {
  await chrome.storage.local.set(patch);
}

export async function resetSettings() {
  await chrome.storage.local.remove(STORAGE_KEYS);
}

const LOCAL_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);

/** The service must run on this machine; audio and text never leave it. */
export function isValidServerUrl(url) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'ws:' && LOCAL_HOSTS.has(parsed.hostname);
  } catch {
    return false;
  }
}

export function serverHttpBase(wsUrl) {
  return wsUrl.trim().replace(/\/+$/, '').replace(/^ws:/, 'http:').replace(/^wss:/, 'https:');
}

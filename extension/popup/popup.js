// Popup: start/stop translation, show what the pipeline is doing, quick settings.

import { MSG } from '../lib/messages.js';
import { getSettings, setSettings, serverHttpBase } from '../lib/settings.js';

const $ = (id) => document.getElementById(id);
const t = (key) => chrome.i18n.getMessage(key) || key;

const METER_BARS = 28;
const LANG_LABEL = { en: 'EN', ru: 'RU' };
const levels = new Array(METER_BARS).fill(0);

let settings;
let status = { status: 'idle' };
let server = { state: 'unknown', info: null };
let polling = false;

function localize() {
  document.querySelectorAll('[data-i18n]').forEach((element) => {
    element.textContent = t(element.dataset.i18n);
  });
  document.documentElement.lang = chrome.i18n.getUILanguage().split('-')[0];
}

function buildMeter() {
  const meter = $('meter');
  for (let i = 0; i < METER_BARS; i += 1) meter.appendChild(document.createElement('i'));
}

function drawMeter(level) {
  levels.shift();
  levels.push(level);
  const bars = $('meter').children;
  for (let i = 0; i < bars.length; i += 1) {
    bars[i].style.setProperty('--h', `${(3 + Math.pow(levels[i], 0.6) * 31).toFixed(1)}px`);
  }
}

function bindSegment(id, current, parse, onChange) {
  const root = $(id);
  const buttons = [...root.querySelectorAll('button')];
  const select = (value) => {
    buttons.forEach((button) => {
      button.setAttribute('aria-checked', String(parse(button.dataset.value) === value));
    });
  };
  select(current);
  root.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    const value = parse(button.dataset.value);
    select(value);
    onChange(value);
  });
}

function serviceSummary() {
  const label = t('serviceLabel');
  if (server.state === 'offline') return `${label} · ${t('serviceOffline')}`;
  if (server.state === 'loading') return `${label} · ${t('serviceLoading')}`;
  if (server.state === 'error') return `${label} · ${t('serviceError')}`;
  const info = server.info || {};
  const asr = info.asr?.model || info.asr?.provider || '';
  const mt = info.mt?.provider === 'nllb' ? 'NLLB' : info.mt?.model || info.mt?.provider || '';
  return [label, asr, mt].filter(Boolean).join(' · ');
}

const NEEDS_VIDEO = new Set(['unsupported_page', 'no_video']);

function notice() {
  if (status.status === 'error') {
    if (status.error === 'unsupported_page') return t('errUnsupported');
    if (status.error === 'no_video') return t('errNoVideo');
    if (status.error === 'session_lost') return t('errSessionLost');
    return `${t('stateError')}: ${status.error}`;
  }
  const running = status.status === 'running' || status.status === 'starting';
  if (running && status.connection !== 'ready' && server.state === 'offline') return t('errServerOffline');
  if (running && status.connection === 'error') return status.error || t('errServer');
  if (!running && server.state === 'offline') return t('serviceHint');
  return '';
}

function render() {
  const running = status.status === 'running' || status.status === 'starting';
  let state = 'idle';
  let stateText = t('stateIdle');
  if (status.status === 'error') {
    state = 'error';
    stateText = t('stateError');
  } else if (running && status.connection === 'ready') {
    state = 'listening';
    stateText = t('stateListening');
  } else if (running && status.connection === 'reconnecting') {
    state = 'connecting';
    stateText = t('stateReconnecting');
  } else if (running) {
    state = 'connecting';
    stateText = t('stateConnecting');
  }

  const monitor = $('monitor');
  monitor.dataset.state = state;
  monitor.dataset.speech = String(Boolean(status.speech));
  $('stateText').textContent = stateText;

  const meta = [];
  if (state === 'listening') {
    const lang = status.lastSubtitle?.source_lang || (settings.sourceLang !== 'auto' ? settings.sourceLang : '');
    if (lang) meta.push(`${LANG_LABEL[lang] || lang} → ${t('targetZh')}`);
    if (status.rtt != null) meta.push(`${t('latency')} ${status.rtt} ms`);
  }
  $('meta').textContent = meta.join(' · ');

  const last = status.lastSubtitle;
  const line = state === 'listening' && last ? last.translation || last.text : '';
  const preview = $('preview');
  preview.textContent = line || (state === 'idle' ? t('stateIdleHint') : state === 'listening' ? t('previewWaiting') : '');
  preview.classList.toggle('is-placeholder', !line);

  const toggle = $('toggle');
  toggle.textContent = running ? t('stop') : t('start');
  toggle.dataset.running = String(running);

  const message = notice();
  $('notice').hidden = !message;
  $('noticeText').textContent = message;
  $('openDev').hidden = status.status !== 'error' || !NEEDS_VIDEO.has(status.error);

  $('service').dataset.state = server.state;
  $('serviceText').textContent = serviceSummary();
  $('service').title = server.info?.error || '';
}

async function refresh() {
  if (polling) return;
  polling = true;
  try {
    const response = await chrome.runtime.sendMessage({ type: MSG.GET_STATUS });
    if (response) status = response;
    drawMeter(status.status === 'running' ? Math.min(1, (status.level || 0) * 4) : 0);
    render();
  } catch {
    // The service worker may be restarting; the next poll will recover.
  } finally {
    polling = false;
  }
}

async function checkServer() {
  try {
    const response = await fetch(`${serverHttpBase(settings.serverUrl)}/health`, { cache: 'no-store' });
    const info = await response.json();
    server = { state: info.status === 'ok' ? 'ok' : info.status === 'loading' ? 'loading' : 'error', info };
  } catch {
    server = { state: 'offline', info: null };
  }
  render();
}

async function onToggle() {
  const running = status.status === 'running' || status.status === 'starting';
  const toggle = $('toggle');
  toggle.disabled = true;
  try {
    if (running) {
      await chrome.runtime.sendMessage({ type: MSG.CMD_STOP });
    } else {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab?.id != null) {
        await chrome.runtime.sendMessage({ type: MSG.CMD_START, tabId: tab.id });
      }
    }
  } finally {
    toggle.disabled = false;
    await refresh();
  }
}

async function init() {
  localize();
  buildMeter();
  $('version').textContent = `v${chrome.runtime.getManifest().version}`;
  settings = await getSettings();

  bindSegment('sourceLang', settings.sourceLang, String, (value) => setSettings({ sourceLang: value }));
  bindSegment('bilingual', String(settings.bilingual), (value) => value === 'true', (value) =>
    setSettings({ bilingual: value })
  );
  bindSegment('fontSize', settings.fontSize, String, (value) => setSettings({ fontSize: value }));

  $('toggle').addEventListener('click', onToggle);
  $('openOptions').addEventListener('click', () => chrome.runtime.openOptionsPage());
  $('openDev').addEventListener('click', () => {
    chrome.tabs.create({ url: `${serverHttpBase(settings.serverUrl)}/dev/` });
  });

  await refresh();
  checkServer();
  const pollTimer = setInterval(refresh, 120);
  const serverTimer = setInterval(checkServer, 3000);
  window.addEventListener('pagehide', () => {
    clearInterval(pollTimer);
    clearInterval(serverTimer);
  });
}

init().catch((error) => console.error('[sansan] popup init failed', error));

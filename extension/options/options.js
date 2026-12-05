// Options page: where the service runs and how audio is captured.

import {
  DEFAULT_SETTINGS,
  getSettings,
  isValidServerUrl,
  resetSettings,
  serverHttpBase,
  setSettings,
} from '../lib/settings.js';

const $ = (id) => document.getElementById(id);
const t = (key) => chrome.i18n.getMessage(key) || key;

function localize() {
  document.querySelectorAll('[data-i18n]').forEach((element) => {
    element.textContent = t(element.dataset.i18n);
  });
  document.documentElement.lang = chrome.i18n.getUILanguage().split('-')[0];
}

function fill(settings) {
  $('serverUrl').value = settings.serverUrl;
  $('captureMode').value = settings.captureMode;
  $('asrModel').value = settings.asrModel;
  $('bottomOffset').value = settings.bottomOffset;
  $('bottomValue').textContent = `${settings.bottomOffset}%`;
  $('debug').checked = settings.debug;
  $('serverUrl').classList.remove('invalid');
  $('urlHint').classList.remove('error');
  $('urlHint').textContent = t('serverUrlHint');
}

function readForm() {
  return {
    serverUrl: $('serverUrl').value.trim().replace(/\/+$/, ''),
    captureMode: $('captureMode').value,
    asrModel: $('asrModel').value,
    bottomOffset: Number($('bottomOffset').value),
    debug: $('debug').checked,
  };
}

function showResult(element, message, kind) {
  element.textContent = message;
  element.className = `result ${kind || ''}`;
}

async function testConnection() {
  const url = $('serverUrl').value.trim().replace(/\/+$/, '');
  if (!isValidServerUrl(url)) {
    showResult($('testResult'), t('invalidUrl'), 'error');
    return;
  }
  showResult($('testResult'), '…');
  try {
    const response = await fetch(`${serverHttpBase(url)}/health`, { cache: 'no-store' });
    const info = await response.json();
    if (info.status === 'ok') {
      const parts = [info.asr?.model || info.asr?.provider, info.mt?.provider === 'nllb' ? 'NLLB' : info.mt?.model];
      showResult($('testResult'), `${t('serviceConnected')} · ${parts.filter(Boolean).join(' · ')}`, 'ok');
    } else if (info.status === 'loading') {
      showResult($('testResult'), t('serviceLoading'), 'ok');
    } else {
      showResult($('testResult'), info.error || t('serviceError'), 'error');
    }
  } catch {
    showResult($('testResult'), t('serviceOffline'), 'error');
  }
}

async function save(event) {
  event.preventDefault();
  const patch = readForm();
  if (!isValidServerUrl(patch.serverUrl)) {
    $('serverUrl').classList.add('invalid');
    $('urlHint').classList.add('error');
    $('urlHint').textContent = t('invalidUrl');
    return;
  }
  await setSettings(patch);
  showResult($('saveResult'), t('saved'), 'ok');
  setTimeout(() => showResult($('saveResult'), ''), 2000);
}

async function reset() {
  await resetSettings();
  fill({ ...DEFAULT_SETTINGS });
  showResult($('saveResult'), t('saved'), 'ok');
}

async function init() {
  localize();
  fill(await getSettings());
  $('bottomOffset').addEventListener('input', () => {
    $('bottomValue').textContent = `${$('bottomOffset').value}%`;
  });
  $('test').addEventListener('click', testConnection);
  $('reset').addEventListener('click', reset);
  $('form').addEventListener('submit', save);
}

init().catch((error) => console.error('[sansan] options init failed', error));

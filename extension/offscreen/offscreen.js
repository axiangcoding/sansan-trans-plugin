// Offscreen document: owns the session with the local service.
//
// It receives audio either directly from tabCapture ('tab' mode) or as PCM
// chunks relayed from the content script ('element' mode), streams it to the
// service, and publishes subtitle events back to the page.
//
// tabCapture mutes the tab unless the extension plays the stream back, so in
// 'tab' mode the audio goes through two AudioContexts: one at the device rate
// for playback, and one at 16 kHz that feeds the speech pipeline.

import { MSG, onMessage } from '../lib/messages.js';
import { Bridge } from '../lib/bridge.js';
import { base64ToBuffer, floatToPcm16, rms } from '../lib/pcm.js';

const state = {
  mode: null, // 'tab' | 'element'
  tabId: null,
  status: 'idle',
  error: '',
  connection: 'closed',
  level: 0,
  speech: false,
  rtt: null,
  server: null,
  lastSubtitle: null,
  lastBroadcastError: '',
};
let resources = null;
let bridge = null;

function broadcast(event) {
  // The service worker relays these to the content script of state.tabId.
  chrome.runtime.sendMessage({ type: MSG.OFFSCREEN_EVENT, tabId: state.tabId, event }).catch((error) => {
    // "Receiving end does not exist" just means nothing is listening.
    if (!/Receiving end does not exist/.test(error?.message || '')) {
      state.lastBroadcastError = String(error?.message || error);
    }
  });
}

function pushStatus() {
  broadcast({ type: 'status', status: state.status, connection: state.connection, error: state.error });
}

function handleServerEvent(event) {
  switch (event.type) {
    case 'subtitle':
      state.lastSubtitle = {
        id: event.id,
        status: event.status,
        text: event.text,
        translation: event.translation,
        source_lang: event.source_lang,
      };
      break;
    case 'state':
      state.speech = Boolean(event.speech);
      break;
    case 'error':
      state.error = event.message || 'error';
      break;
    default:
      break;
  }
  broadcast(event);
}

function handleStatus(status) {
  state.connection = status.state;
  state.rtt = status.rtt;
  state.server = status.server;
  if (status.state === 'error') state.error = status.detail;
  pushStatus();
}

function onSamples(samples) {
  state.level = rms(samples);
  if (bridge) bridge.sendAudio(floatToPcm16(samples));
}

async function ensureRunning(context) {
  if (context.state === 'running') return;
  let timer;
  try {
    await Promise.race([
      context.resume(),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('audio context did not start')), 3000);
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
  if (context.state !== 'running') throw new Error('audio context did not start');
}

async function captureTabAudio(streamId) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { mandatory: { chromeMediaSource: 'tab', chromeMediaSourceId: streamId } },
    video: false,
  });

  const playback = new AudioContext();
  playback.createMediaStreamSource(stream).connect(playback.destination);

  const analysis = new AudioContext({ sampleRate: 16000, latencyHint: 'interactive' });
  const source = analysis.createMediaStreamSource(stream);
  await analysis.audioWorklet.addModule(chrome.runtime.getURL('offscreen/pcm-worklet.js'));
  const worklet = new AudioWorkletNode(analysis, 'sansan-pcm');
  worklet.port.onmessage = (event) => onSamples(event.data);
  source.connect(worklet);
  worklet.connect(analysis.destination); // pulls the node; the processor outputs silence

  // A suspended context would leave the tab muted and send no audio, so treat
  // it as a failure: the service worker then switches to video-element capture.
  await Promise.all([ensureRunning(playback), ensureRunning(analysis)]);

  const track = stream.getAudioTracks()[0];
  const onEnded = () => {
    state.error = 'tab_audio_ended';
    stop();
  };
  if (track) track.addEventListener('ended', onEnded);
  return { stream, track, playback, analysis, worklet, onEnded };
}

async function start({ mode, streamId, tabId, settings }) {
  await stop();
  Object.assign(state, { mode, tabId, status: 'starting', error: '' });
  try {
    if (mode === 'tab') resources = await captureTabAudio(streamId);
    bridge = new Bridge({ url: settings.serverUrl, onEvent: handleServerEvent, onStatus: handleStatus });
    bridge.start({ source_lang: settings.sourceLang, asr_model: settings.asrModel || null });
    state.status = 'running';
    pushStatus();
    return { ok: true };
  } catch (error) {
    await stop();
    state.status = 'error';
    state.error = String(error?.message || error);
    return { ok: false, error: state.error };
  }
}

async function stop() {
  if (bridge) {
    bridge.stop();
    bridge = null;
  }
  if (resources) {
    const current = resources;
    resources = null;
    if (current.track) current.track.removeEventListener('ended', current.onEnded);
    current.worklet.port.onmessage = null;
    current.stream.getTracks().forEach((track) => track.stop());
    await Promise.allSettled([current.playback.close(), current.analysis.close()]);
  }
  Object.assign(state, {
    mode: null,
    status: 'idle',
    connection: 'closed',
    level: 0,
    speech: false,
    lastSubtitle: null,
  });
  return { ok: true };
}

function snapshot() {
  return {
    mode: state.mode,
    status: state.status,
    error: state.error,
    connection: state.connection,
    level: state.level,
    speech: state.speech,
    rtt: state.rtt,
    server: state.server,
    lastSubtitle: state.lastSubtitle,
    lastBroadcastError: state.lastBroadcastError,
  };
}

onMessage((message) => {
  switch (message.type) {
    case MSG.OFFSCREEN_START:
      return start(message);
    case MSG.OFFSCREEN_STOP:
      return stop();
    case MSG.OFFSCREEN_GET_STATE:
      return snapshot();
    case MSG.OFFSCREEN_AUDIO:
      if (bridge && message.pcm) bridge.sendAudio(base64ToBuffer(message.pcm));
      return null;
    default:
      return undefined;
  }
});

// Message types shared by every extension context.
//
// Messages travel with chrome.runtime.sendMessage, which delivers to *all*
// extension contexts and content scripts. Every listener therefore routes on
// `type` and only the intended target answers.

export const MSG = Object.freeze({
  // popup / options / shortcut -> service worker
  CMD_START: 'sansan/cmd-start',
  CMD_STOP: 'sansan/cmd-stop',
  GET_STATUS: 'sansan/get-status',

  // service worker -> offscreen document
  OFFSCREEN_START: 'sansan/offscreen-start',
  OFFSCREEN_STOP: 'sansan/offscreen-stop',
  OFFSCREEN_GET_STATE: 'sansan/offscreen-get-state',
  OFFSCREEN_AUDIO: 'sansan/offscreen-audio', // PCM16 chunk (base64) for element capture
  // offscreen document -> content scripts (relayed by the service worker)
  OFFSCREEN_EVENT: 'sansan/offscreen-event',

  // service worker -> content script
  TAB_START: 'sansan/tab-start',
  TAB_STOP: 'sansan/tab-stop',
  TAB_PING: 'sansan/tab-ping',
  TAB_PROBE: 'sansan/tab-probe', // "does this page have a player with a video?"
  TAB_HELLO: 'sansan/tab-hello', // content script -> service worker: "what is my tab id?"
  TAB_AUDIO: 'sansan/tab-audio', // content script -> service worker: PCM16 chunk (base64)
});

/**
 * Register a message handler.
 *
 * Every context receives every message, so a handler must return `undefined`
 * for message types it does not own (no response is sent). Any other return
 * value - a plain value or a promise - is sent back as the response.
 */
export function onMessage(handler) {
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (!message || typeof message.type !== 'string' || !message.type.startsWith('sansan/')) {
      return false;
    }
    let result;
    try {
      result = handler(message, sender);
    } catch (error) {
      sendResponse({ ok: false, error: String(error?.message || error) });
      return false;
    }
    if (result === undefined) return false;
    Promise.resolve(result).then(sendResponse, (error) =>
      sendResponse({ ok: false, error: String(error?.message || error) })
    );
    return true;
  });
}

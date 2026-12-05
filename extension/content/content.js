// Bootstrap for the content script. The real code is an ES module because it
// shares the WebSocket client and settings with the rest of the extension.
(() => {
  if (window.__SANSAN_BOOTED__) return;
  window.__SANSAN_BOOTED__ = true;
  import(chrome.runtime.getURL('lib/content-main.js')).catch((error) => {
    console.error('[sansan] failed to load content script', error);
  });
})();

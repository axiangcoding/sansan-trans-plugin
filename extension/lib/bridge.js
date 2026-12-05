// WebSocket client for the local Sansan service (docs/protocol.md).
//
// It runs in the offscreen document, the only place that talks to the service:
// a content script cannot open a WebSocket to localhost on pages with a strict
// Content Security Policy (YouTube). It reconnects on its own and reports
// connection changes through `onStatus`.

const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000, 10000];
const PING_INTERVAL_MS = 5000;

export class Bridge {
  /**
   * @param {object} options
   * @param {string} options.url            ws://host:port of the local service
   * @param {(event: object) => void} options.onEvent   server events (subtitle, state, ...)
   * @param {(status: object) => void} options.onStatus connection state changes
   */
  constructor({ url, onEvent, onStatus }) {
    this.url = `${url.replace(/\/+$/, '')}/v1/stream`;
    this.onEvent = onEvent || (() => {});
    this.onStatus = onStatus || (() => {});
    this.socket = null;
    this.active = false;
    this.ready = false;
    this.attempt = 0;
    this.retryTimer = null;
    this.pingTimer = null;
    this.sessionConfig = {};
    this.serverInfo = null;
    this.rtt = null;
    this.state = 'closed';
  }

  /** Open the connection and start a session once the socket is up. */
  start(sessionConfig) {
    this.sessionConfig = sessionConfig || {};
    this.active = true;
    this.attempt = 0;
    this._open();
  }

  stop() {
    this.active = false;
    this.ready = false;
    clearTimeout(this.retryTimer);
    clearInterval(this.pingTimer);
    this.retryTimer = null;
    this.pingTimer = null;
    if (this.socket) {
      this.socket.onclose = null;
      this.socket.close();
      this.socket = null;
    }
    this._setStatus('closed');
  }

  /** Send PCM16LE mono 16 kHz audio. Dropped while the session is not ready. */
  sendAudio(buffer) {
    if (this.ready && this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(buffer);
    }
  }

  _open() {
    this._setStatus(this.attempt === 0 ? 'connecting' : 'reconnecting');
    let socket;
    try {
      socket = new WebSocket(this.url);
    } catch (error) {
      this._scheduleRetry(String(error?.message || error));
      return;
    }
    socket.binaryType = 'arraybuffer';
    this.socket = socket;
    socket.onopen = () => this._sendStart();
    socket.onmessage = (event) => this._onMessage(event.data);
    socket.onerror = () => {};
    socket.onclose = () => {
      if (this.socket === socket) {
        this.socket = null;
        this.ready = false;
        clearInterval(this.pingTimer);
      }
      if (this.active) this._scheduleRetry();
    };
  }

  _sendStart() {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify({ type: 'start', config: this.sessionConfig }));
    }
  }

  _onMessage(data) {
    let message;
    try {
      message = JSON.parse(data);
    } catch {
      return;
    }
    switch (message.type) {
      case 'ready':
        this.ready = true;
        this.attempt = 0;
        this.serverInfo = message.server || null;
        this._setStatus('ready');
        this._startPing();
        break;
      case 'subtitle':
      case 'state':
      case 'info':
        this.onEvent(message);
        break;
      case 'error':
        if (message.code === 'models') {
          // The service could not load its models; ask again shortly.
          this.ready = false;
          this._setStatus('error', message.message);
          this._scheduleRetry();
        } else {
          this.onEvent(message);
        }
        break;
      case 'pong':
        this.rtt = Date.now() - message.ts;
        break;
      default:
        break;
    }
  }

  _scheduleRetry(detail) {
    if (!this.active || this.retryTimer) return;
    const delay = RETRY_DELAYS_MS[Math.min(this.attempt, RETRY_DELAYS_MS.length - 1)];
    this.attempt += 1;
    this._setStatus('reconnecting', detail || '');
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      if (!this.active) return;
      if (this.socket && this.socket.readyState === WebSocket.OPEN) {
        this._sendStart();
      } else {
        this._open();
      }
    }, delay);
  }

  _startPing() {
    clearInterval(this.pingTimer);
    this.pingTimer = setInterval(() => {
      if (this.socket && this.socket.readyState === WebSocket.OPEN) {
        this.socket.send(JSON.stringify({ type: 'ping', ts: Date.now() }));
      }
    }, PING_INTERVAL_MS);
  }

  _setStatus(state, detail) {
    this.state = state;
    this.onStatus({ state, detail: detail || '', rtt: this.rtt, server: this.serverInfo });
  }
}

// Subtitle overlay rendered on top of the video player.
//
// Shows the newest subtitle as the main line and keeps the previous final
// subtitle above it until the next one arrives. All text is inserted with
// textContent, never as HTML.

const FONT_SCALE = { small: 0.042, medium: 0.052, large: 0.066 };
const LINGER_MS = 3800;
const COMPACT_AFTER_MS = 5000;

export class Overlay {
  constructor() {
    this.root = null;
    this.player = null;
    this.settings = { bilingual: true, fontSize: 'medium', bottomOffset: 12 };
    this.status = { state: 'idle', text: '' };
    this.curId = null;
    this.curFinal = false;
    this.curSrc = '';
    this.curZh = '';
    this.lingerTimer = null;
    this.compactTimer = null;
    this.resizeObserver = null;
  }

  get attached() {
    return Boolean(this.root && this.root.isConnected);
  }

  applySettings(settings) {
    this.settings = settings;
    if (!this.root) return;
    this.root.dataset.bilingual = String(Boolean(settings.bilingual));
    this.root.style.setProperty('--sansan-bottom', `${settings.bottomOffset}%`);
    this._updateSize();
  }

  attach(player) {
    // Re-create the overlay when the page dropped it (React re-renders) even
    // though the player element itself is still the same.
    if (!player || (player === this.player && this.attached)) return;
    this.detach();
    const root = document.createElement('div');
    root.id = 'sansan-overlay';
    root.className = 'sansan-overlay';
    root.innerHTML =
      '<div class="sansan-status" data-state="idle"><i></i><span></span></div>' +
      '<div class="sansan-lines is-hidden">' +
      '<div class="sansan-line sansan-line--prev is-empty"><div class="sansan-src"></div><div class="sansan-zh"></div></div>' +
      '<div class="sansan-line sansan-line--cur is-empty" aria-live="polite"><div class="sansan-src"></div><div class="sansan-zh"></div></div>' +
      '</div>';
    player.appendChild(root);
    this.root = root;
    this.player = player;
    this.applySettings(this.settings);
    this.setStatus(this.status.state, this.status.text);
    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => this._updateSize());
      this.resizeObserver.observe(player);
    }
  }

  detach() {
    if (this.resizeObserver) this.resizeObserver.disconnect();
    this.resizeObserver = null;
    clearTimeout(this.lingerTimer);
    if (this.root) this.root.remove();
    this.root = null;
    this.player = null;
    this._resetLines();
  }

  /** @param {'idle'|'connecting'|'listening'|'error'} state */
  setStatus(state, text) {
    this.status = { state, text };
    if (!this.root) return;
    const pill = this.root.querySelector('.sansan-status');
    pill.dataset.state = state;
    pill.querySelector('span').textContent = text;
    pill.classList.toggle('is-hidden', state === 'idle' || !text);
    pill.classList.remove('is-compact');
    clearTimeout(this.compactTimer);
    if (state !== 'error' && state !== 'idle') {
      this.compactTimer = setTimeout(() => pill.classList.add('is-compact'), COMPACT_AFTER_MS);
    }
  }

  /** Render a subtitle event from the service ({id, status, text, translation}). */
  showSubtitle(event) {
    if (!this.root) return;
    if (event.id !== this.curId) {
      this._shiftCurrentToPrevious();
      this.curId = event.id;
      this.curFinal = false;
      this.curSrc = '';
      this.curZh = '';
    }
    this.curSrc = event.text || '';
    if (event.translation) this.curZh = event.translation;
    this.curFinal = event.status === 'final';
    this._renderCurrent();
    clearTimeout(this.lingerTimer);
    this.lingerTimer = setTimeout(() => this._hideLines(), LINGER_MS);
  }

  clear() {
    clearTimeout(this.lingerTimer);
    this._resetLines();
    this._renderCurrent();
  }

  _resetLines() {
    this.curId = null;
    this.curFinal = false;
    this.curSrc = '';
    this.curZh = '';
    if (this.root) {
      const prev = this.root.querySelector('.sansan-line--prev');
      prev.classList.add('is-empty');
      this.root.querySelector('.sansan-lines').classList.add('is-hidden');
    }
  }

  _hideLines() {
    if (this.root) this.root.querySelector('.sansan-lines').classList.add('is-hidden');
    this.curId = null;
    this.curFinal = false;
    this.curSrc = '';
    this.curZh = '';
    this._renderCurrent();
  }

  _shiftCurrentToPrevious() {
    const prev = this.root.querySelector('.sansan-line--prev');
    const keep = this.curFinal && (this.curZh || this.curSrc);
    prev.classList.toggle('is-empty', !keep);
    if (keep) {
      prev.querySelector('.sansan-src').textContent = this.curSrc;
      prev.querySelector('.sansan-zh').textContent = this.curZh || this.curSrc;
    }
    this.root.querySelector('.sansan-lines').classList.remove('is-hidden');
  }

  _renderCurrent() {
    const line = this.root.querySelector('.sansan-line--cur');
    const hasText = Boolean(this.curSrc || this.curZh);
    line.classList.toggle('is-empty', !hasText);
    if (!hasText) return;
    // Until a translation exists, the source text takes the main line.
    line.querySelector('.sansan-src').textContent = this.curZh ? this.curSrc : '';
    line.querySelector('.sansan-zh').textContent = this.curZh || this.curSrc;
    this.root.querySelector('.sansan-lines').classList.remove('is-hidden');
  }

  _updateSize() {
    if (!this.root || !this.player) return;
    const height = this.player.clientHeight;
    if (!height) return;
    const scale = FONT_SCALE[this.settings.fontSize] || FONT_SCALE.medium;
    const size = Math.max(14, Math.min(96, height * scale));
    this.root.style.setProperty('--sansan-size', `${size.toFixed(1)}px`);
  }
}

// AudioWorklet: mixes the captured audio to mono and posts 100 ms chunks of
// 16 kHz float samples. The AudioContext is created at 16 kHz, so the browser
// has already resampled the tab audio by the time it reaches this processor.

const CHUNK_SAMPLES = 1600;

class SansanPcmProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = new Float32Array(CHUNK_SAMPLES);
    this.filled = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (input && input.length > 0 && input[0]) {
      const left = input[0];
      const right = input.length > 1 ? input[1] : null;
      for (let i = 0; i < left.length; i += 1) {
        this.buffer[this.filled] = right ? (left[i] + right[i]) * 0.5 : left[i];
        this.filled += 1;
        if (this.filled === CHUNK_SAMPLES) {
          this.port.postMessage(this.buffer, [this.buffer.buffer]);
          this.buffer = new Float32Array(CHUNK_SAMPLES);
          this.filled = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor('sansan-pcm', SansanPcmProcessor);

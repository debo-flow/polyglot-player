class PCMProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.ratio = sampleRate / this.targetRate;
    this.pos = 0;
    this.lastSample = 0;
    this.frameSize = 512; // 32ms at 16kHz = exact Silero VAD frame size
    this.outBuf = new Int16Array(this.frameSize);
    this.outIdx = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0 || !input[0] || input[0].length === 0) {
      return true;
    }

    const numChannels = input.length;
    const frameLen = input[0].length;
    const mono = new Float32Array(frameLen);

    if (numChannels === 1) {
      mono.set(input[0]);
    } else {
      for (let i = 0; i < frameLen; i++) {
        let sum = 0;
        for (let ch = 0; ch < numChannels; ch++) {
          sum += input[ch][i] || 0;
        }
        mono[i] = sum / numChannels;
      }
    }

    while (this.pos < frameLen - 1) {
      const idx = Math.floor(this.pos);
      const frac = this.pos - idx;
      const s0 = idx === -1 ? this.lastSample : mono[idx];
      const s1 = mono[idx + 1];
      const sample = s0 + (s1 - s0) * frac;

      const clamped = Math.max(-1, Math.min(1, sample));
      this.outBuf[this.outIdx++] =
        clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;

      if (this.outIdx >= this.frameSize) {
        const packet = this.outBuf.slice(0);
        this.port.postMessage(packet.buffer, [packet.buffer]);
        this.outIdx = 0;
      }

      this.pos += this.ratio;
    }

    this.lastSample = mono[frameLen - 1];
    this.pos -= frameLen;
    return true;
  }
}

registerProcessor("pcm-processor", PCMProcessor);

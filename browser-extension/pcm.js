class CallRizerPcm extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new DataView(new ArrayBuffer(3200));
    this.offset = 0;
  }

  process(inputs, outputs) {
    const input = inputs[0][0];
    for (let index = 0; index < outputs[0][0].length; index++) {
      const value = Math.max(-1, Math.min(1, input?.[index] ?? 0));
      this.frame.setInt16(this.offset, value * (value < 0 ? 32768 : 32767), true);
      this.offset += 2;
      if (this.offset === this.frame.byteLength) {
        this.port.postMessage(this.frame.buffer, [this.frame.buffer]);
        this.frame = new DataView(new ArrayBuffer(3200));
        this.offset = 0;
      }
    }
    return true;
  }
}
registerProcessor('callrizer-pcm', CallRizerPcm);

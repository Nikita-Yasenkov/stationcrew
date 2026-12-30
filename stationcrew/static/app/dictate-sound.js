// Runs beside the page, in the browser's sound thread: turns what the microphone hears into 16-bit numbers at 16 kHz.
const RATE = 16000, PART = RATE / 10;

registerProcessor("dictate", class extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / RATE;
    this.at = 0;        // where the next number is taken, counted from the start of the coming block
    this.last = 0;      // the last number of the block before
    this.part = new Int16Array(PART);
    this.filled = 0;
    this.sum = 0;
  }
  process([[sound]]) {
    if (!sound) return true;
    // The filters before this have removed what 16 kHz can't hold, so a straight line between two numbers is enough.
    for (; this.at < sound.length; this.at += this.step) {
      const right = Math.floor(this.at), rest = this.at - right, left = right ? sound[right - 1] : this.last;
      const value = Math.max(-1, Math.min(1, left + (sound[right] - left) * rest));
      this.part[this.filled++] = value * 32767;
      this.sum += value * value;
      if (this.filled === PART) {
        this.port.postMessage({ sound: this.part.buffer, level: Math.sqrt(this.sum / PART) }, [this.part.buffer]);
        this.part = new Int16Array(PART);
        this.filled = this.sum = 0;
      }
    }
    this.at -= sound.length;
    this.last = sound[sound.length - 1];
    return true;
  }
});

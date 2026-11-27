/** Test double for AudioContext. Not part of the production bundle entry; used by unit tests. */

import type { AudioContextLike } from './context';

export class FakeParam {
  value: number;
  events: Array<{ type: string; value?: number; time: number; duration?: number; curve?: Float32Array }> = [];
  constructor(value = 1) { this.value = value; }
  setValueAtTime(value: number, time: number) {
    this.value = value;
    this.events.push({ type: 'set', value, time });
    return this;
  }
  setTargetAtTime(value: number, time: number, _tau: number) {
    this.value = value;
    this.events.push({ type: 'target', value, time });
    return this;
  }
  linearRampToValueAtTime(value: number, time: number) {
    this.value = value;
    this.events.push({ type: 'ramp', value, time });
    return this;
  }
  cancelScheduledValues(time: number) {
    this.events.push({ type: 'cancel', time });
    return this;
  }
  setValueCurveAtTime(curve: Float32Array, time: number, duration: number) {
    this.value = curve[curve.length - 1] ?? this.value;
    this.events.push({ type: 'curve', time, duration, curve });
    return this;
  }
}

export class FakeNode {
  connections: FakeNode[] = [];
  connect(node: FakeNode, _ch?: number) { this.connections.push(node); return node as unknown as AudioNode; }
  disconnect() { this.connections = []; }
}

export class FakeSource extends FakeNode {
  buffer: FakeBuffer | null = null;
  started: { when: number; offset: number; duration?: number } | null = null;
  stoppedAt: number | null = null;
  onended: ((ev: Event) => void) | null = null;
  constructor(private ctx: FakeAudioContext) { super(); }
  start(when = 0, offset = 0, duration?: number) {
    this.started = { when, offset, duration };
    this.ctx.sources.push(this);
  }
  stop(when?: number) {
    this.stoppedAt = when ?? this.ctx.currentTime;
  }
}

export class FakeGain extends FakeNode {
  gain = new FakeParam(1);
}

export class FakeBiquad extends FakeNode {
  type: BiquadFilterType = 'peaking';
  frequency = new FakeParam(1000);
  Q = new FakeParam(0.707);
  gain = new FakeParam(0);
}

export class FakePanner extends FakeNode {
  pan = new FakeParam(0);
}

export class FakeAnalyser extends FakeNode {
  fftSize = 2048;
  smoothingTimeConstant = 0;
  fill = 0;
  getFloatTimeDomainData(buf: Float32Array) {
    buf.fill(this.fill);
  }
  getByteTimeDomainData(buf: Uint8Array) { buf.fill(128); }
}

export class FakeSplitter extends FakeNode {}

export class FakeBuffer {
  constructor(
    public sampleRate: number,
    public length: number,
    public numberOfChannels: number,
    private data?: Float32Array[],
  ) {}
  get duration() { return this.length / this.sampleRate; }
  getChannelData(i: number): Float32Array {
    if (this.data?.[i]) return this.data[i];
    const ch = new Float32Array(this.length);
    for (let n = 0; n < this.length; n++) ch[n] = Math.sin(2 * Math.PI * 440 * n / this.sampleRate) * 0.4;
    return ch;
  }
}

export class FakeAudioContext implements AudioContextLike {
  currentTime = 0;
  sampleRate = 24000;
  state: AudioContextState = 'running';
  destination = new FakeNode() as unknown as AudioDestinationNode;
  sources: FakeSource[] = [];
  gains: FakeGain[] = [];

  resume(): Promise<void> { this.state = 'running'; return Promise.resolve(); }
  close(): Promise<void> { this.state = 'closed'; return Promise.resolve(); }

  decodeAudioData(data: ArrayBuffer): Promise<AudioBuffer> {
    // 0.5 s of 440 Hz unless the buffer looks empty.
    const seconds = Math.max(0.5, data.byteLength > 8 ? 2 : 0.5);
    const buf = new FakeBuffer(this.sampleRate, Math.round(this.sampleRate * seconds), 1);
    return Promise.resolve(buf as unknown as AudioBuffer);
  }

  createBufferSource(): AudioBufferSourceNode {
    return new FakeSource(this) as unknown as AudioBufferSourceNode;
  }
  createGain(): GainNode {
    const g = new FakeGain();
    this.gains.push(g);
    return g as unknown as GainNode;
  }
  createBiquadFilter(): BiquadFilterNode {
    return new FakeBiquad() as unknown as BiquadFilterNode;
  }
  createStereoPanner(): StereoPannerNode {
    return new FakePanner() as unknown as StereoPannerNode;
  }
  createAnalyser(): AnalyserNode {
    return new FakeAnalyser() as unknown as AnalyserNode;
  }
  createChannelSplitter(_n?: number): ChannelSplitterNode {
    return new FakeSplitter() as unknown as ChannelSplitterNode;
  }
}

export function fakeFetchOk(): typeof fetch {
  return (async () => new Response(new Uint8Array([1, 2, 3, 4]).buffer, { status: 200, headers: { 'Content-Type': 'audio/wav' } })) as unknown as typeof fetch;
}

export function fakeFetch404(ids?: Set<string>): typeof fetch {
  return (async (input: RequestInfo | URL) => {
    const url = String(input);
    if (ids) {
      for (const id of ids) if (url.includes(id)) return new Response('no', { status: 404 });
    }
    return new Response(new Uint8Array([1, 2, 3, 4]).buffer, { status: 200 });
  }) as unknown as typeof fetch;
}

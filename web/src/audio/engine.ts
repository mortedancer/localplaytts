/**
 * Web Audio implementation of AudioEngine.
 * `createAudioEngine()` keeps the ui-base signature; an optional deps argument
 * is accepted for tests (fake AudioContext / fetch) and is backward compatible.
 */
import { clipAudioUrl } from '@/api/audio';
import type { Track, TrackClip } from '@/types/models';
import { clickFadeSeconds, resolveDeps, type AudioContextLike, type AudioEngineDeps } from './context';
import { dbToLin, fadeCurveSamples, type EffectiveFades } from './fades';
import { computePeaks } from './peaks';
import { planPlay, projectDuration, trackAudible, voiceSpans } from './schedule';
import type {
  AudioEngine,
  ClipFx,
  EngineProject,
  EngineSnapshot,
  EngineStatus,
  MeterLevels,
} from './types';

interface CachedClip {
  key: string;
  clipId: string;
  arrayBuffer: ArrayBuffer;
  buffer: AudioBuffer | null;
  /** Decoded off-line (no user gesture needed) only for waveform peaks before the first play. */
  peaksBuffer?: AudioBuffer | null;
  peaks: Map<number, Float32Array>;
}

interface LiveClipNodes {
  clipId: string;
  trackId: string;
  source: AudioBufferSourceNode;
  fadeGain: GainNode;
  volGain: GainNode;
  eqLow: BiquadFilterNode;
  eqMid: BiquadFilterNode;
  eqHigh: BiquadFilterNode;
  panner: StereoPannerNode;
}

interface LiveTrackNodes {
  gain: GainNode;
  panner: StereoPannerNode;
  duckGain: GainNode;
}

const EQ_Q = 1 / Math.SQRT2;
const TARGET_TAU = 0.02;
const DEFAULT_FX: ClipFx = {
  volume: 1,
  pan: 0,
  fade_in_ms: 0,
  fade_out_ms: 0,
  eq_low: 0,
  eq_mid: 0,
  eq_high: 0,
};

export class WebAudioEngine implements AudioEngine {
  private deps: ReturnType<typeof resolveDeps>;
  private ctx: AudioContextLike | null = null;
  private project: EngineProject | null = null;
  private cache = new Map<string, CachedClip>(); // key = clipId + '\0' + audio_path
  private byClipId = new Map<string, CachedClip>();
  private fx = new Map<string, ClipFx>();
  private tracks: Track[] = [];
  private masterVolume = 1;
  private ducking = false;
  private duckingDb = -9;
  private snap: EngineSnapshot = { status: 'idle', position: 0, duration: 0, loop: null, missing: [], error: null };
  // What React's useSyncExternalStore may read. Updated only in setSnap / the
  // animation frame — never just because getSnapshot was called. A live
  // getSnapshot() that allocates a new object whenever currentTime moves
  // causes minified React error #185 (maximum update depth exceeded).
  private published: EngineSnapshot = this.snap;
  private listeners = new Set<() => void>();
  private rafId: number | null = null;
  private origin = 0; // timeline position at the moment ctxClockOrigin was set
  private ctxClockOrigin = 0;
  private playing = false;
  private liveClips: LiveClipNodes[] = [];
  private liveTracks = new Map<string, LiveTrackNodes>();
  private masterGain: GainNode | null = null;
  private analyserL: AnalyserNode | null = null;
  private analyserR: AnalyserNode | null = null;
  private meterBufL: Float32Array | null = null;
  private meterBufR: Float32Array | null = null;
  private loadToken = 0;
  /** D3: playback rate (pitch kept: stretched copies from the server) */
  private rate = 1;

  constructor(deps?: AudioEngineDeps) {
    this.deps = resolveDeps(deps);
  }

  private emit() {
    this.listeners.forEach((l) => l());
  }

  private setSnap(patch: Partial<EngineSnapshot>) {
    this.snap = { ...this.snap, ...patch };
    this.published = this.snap;
    this.emit();
  }

  private cacheKey(clipId: string, audioPath: string | null | undefined, factor = 1): string {
    const base = `${clipId}\0${audioPath ?? ''}`;
    return Math.abs(factor - 1) < 1e-6 ? base : `${base}\0x${factor.toFixed(4)}`;
  }

  /** how much the clip's audio is stretched: its own export tempo (tempo view) × playback rate */
  private stretchOf(c: { tempo?: number | null }): number {
    const t = c.tempo && c.tempo > 0 ? c.tempo : 1;
    return t * this.rate;
  }

  private ensureContext(): AudioContextLike {
    if (this.ctx) return this.ctx;
    const ctx = this.deps.createContext();
    this.ctx = ctx;
    this.buildMasterGraph(ctx);
    return ctx;
  }

  private buildMasterGraph(ctx: AudioContextLike) {
    const master = ctx.createGain();
    master.gain.value = this.masterVolume;
    const splitter = ctx.createChannelSplitter(2);
    const analyserL = ctx.createAnalyser();
    const analyserR = ctx.createAnalyser();
    analyserL.fftSize = 2048;
    analyserR.fftSize = 2048;
    analyserL.smoothingTimeConstant = 0;
    analyserR.smoothingTimeConstant = 0;
    master.connect(splitter);
    splitter.connect(analyserL, 0);
    splitter.connect(analyserR, 1);
    master.connect(ctx.destination);
    this.masterGain = master;
    this.analyserL = analyserL;
    this.analyserR = analyserR;
    this.meterBufL = new Float32Array(analyserL.fftSize);
    this.meterBufR = new Float32Array(analyserR.fftSize);
  }

  private trackNodes(ctx: AudioContextLike, track: Track): LiveTrackNodes {
    let nodes = this.liveTracks.get(track.id);
    if (!nodes) {
      const gain = ctx.createGain();
      const panner = ctx.createStereoPanner();
      const duckGain = ctx.createGain();
      gain.gain.value = this.trackGainValue(track);
      panner.pan.value = track.pan ?? 0;
      duckGain.gain.value = 1;
      gain.connect(panner);
      panner.connect(duckGain);
      if (this.masterGain) duckGain.connect(this.masterGain);
      nodes = { gain, panner, duckGain };
      this.liveTracks.set(track.id, nodes);
    }
    return nodes;
  }

  private trackGainValue(track: Track): number {
    if (!trackAudible(track.id, this.tracks)) return 0;
    return track.volume ?? 1;
  }

  async load(project: EngineProject): Promise<void> {
    this.project = project;
    this.tracks = project.tracks.map((t) => ({ ...t, clips: t.clips ?? [] }));
    this.masterVolume = project.mix.master_volume ?? 1;
    this.ducking = Boolean(project.mix.ducking);
    this.duckingDb = project.mix.ducking_db ?? -9;
    this.setSnap({ status: 'loading', error: null, duration: projectDuration(project), missing: [] });

    for (const tr of this.tracks) {
      for (const c of tr.clips) {
        const cur = this.fx.get(c.id);
        this.fx.set(c.id, {
          volume: c.muted ? 0 : (c.volume ?? 1),
          pan: c.pan ?? 0,
          fade_in_ms: c.fade_in_ms ?? 0,
          fade_out_ms: c.fade_out_ms ?? 0,
          eq_low: cur?.eq_low ?? c.eq_low ?? 0,
          eq_mid: cur?.eq_mid ?? c.eq_mid ?? 0,
          eq_high: cur?.eq_high ?? c.eq_high ?? 0,
        });
      }
    }

    const token = ++this.loadToken;
    const missing: string[] = [];
    const wanted = new Set<string>();
    const jobs: Promise<void>[] = [];
    for (const tr of this.tracks) {
      for (const c of tr.clips) {
        if (!c.audio_path && c.meta?.cue_id) continue; // pc7: SFX placeholder — an empty labelled block
        const factor = this.stretchOf(c);
        const key = this.cacheKey(c.id, c.audio_path, factor);
        wanted.add(key);
        const existing = this.cache.get(key);
        if (existing) {
          this.byClipId.set(c.id, existing);
          continue;
        }
        let url = clipAudioUrl(project.projectId, c.id, c.audio_path ?? undefined);
        if (Math.abs(factor - 1) >= 1e-6) url += `${url.includes('?') ? '&' : '?'}tempo=${factor.toFixed(4)}`;
        jobs.push(this.fetchClip(c.id, key, url, missing));
      }
    }
    await Promise.all(jobs);
    if (token !== this.loadToken) return;
    for (const key of [...this.cache.keys()]) {
      if (!wanted.has(key)) this.cache.delete(key);
    }
    if (this.ctx && this.masterGain) this.masterGain.gain.value = this.masterVolume;
    const duration = this.computeDuration();
    const status: EngineStatus = this.playing ? 'playing' : 'ready';
    this.setSnap({ status, duration, missing: [...new Set(missing)], error: null });
    if (this.playing) this.reschedule(this.currentPosition(), true);
  }

  private clipById(clipId: string): TrackClip | undefined {
    for (const t of this.tracks) {
      const c = t.clips.find((x) => x.id === clipId);
      if (c) return c;
    }
    return undefined;
  }

  private isPlaceholder(clipId: string): boolean {
    const c = this.clipById(clipId);
    return !!c && !c.audio_path && !!c.meta?.cue_id;
  }

  private isLoop(clipId: string): boolean {
    return !!this.clipById(clipId)?.meta?.loop;
  }

  private async fetchClip(clipId: string, key: string, url: string, missing: string[]): Promise<void> {
    try {
      const res = await this.deps.fetch(url);
      if (!res.ok) {
        missing.push(clipId);
        return;
      }
      const arrayBuffer = await res.arrayBuffer();
      const entry: CachedClip = { key, clipId, arrayBuffer, buffer: null, peaks: new Map() };
      this.cache.set(key, entry);
      this.byClipId.set(clipId, entry);
      if (this.ctx) await this.decodeEntry(entry);
      else await this.decodeForPeaks(entry);
    } catch {
      missing.push(clipId);
    }
  }

  private async decodeEntry(entry: CachedClip): Promise<void> {
    if (entry.buffer || !this.ctx) return;
    try {
      // decodeAudioData may detach the buffer; keep a copy.
      const copy = entry.arrayBuffer.slice(0);
      entry.buffer = await this.ctx.decodeAudioData(copy);
    } catch (err) {
      const missing = new Set(this.snap.missing);
      missing.add(entry.clipId);
      this.setSnap({ missing: [...missing] });
    }
  }

  /** Integration: real waveform peaks right after load, before any AudioContext exists. */
  private async decodeForPeaks(entry: CachedClip): Promise<void> {
    const make = this.deps.createOfflineContext;
    if (!make || entry.buffer || entry.peaksBuffer) return;
    try {
      const off = make();
      if (!off) return;
      entry.peaksBuffer = await off.decodeAudioData(entry.arrayBuffer.slice(0));
      this.emit();
    } catch {
      /* peaks fall back to the seed waveform; playback decoding is unaffected */
    }
  }

  private async decodeAll(): Promise<void> {
    if (!this.ctx) return;
    await Promise.all([...this.cache.values()].map((e) => this.decodeEntry(e)));
  }

  private computeDuration(): number {
    let d = this.project ? projectDuration(this.project) : 0;
    for (const [clipId, entry] of this.byClipId) {
      if (!entry.buffer || !this.project) continue;
      for (const tr of this.project.tracks) {
        const c = (tr.clips ?? []).find((x) => x.id === clipId);
        if (c) d = Math.max(d, c.start_time + Math.max(c.duration, entry.buffer.duration * this.rate));
      }
    }
    return d;
  }

  private currentPosition(): number {
    if (!this.ctx || !this.playing) return this.snap.position;
    const pos = this.origin + (this.ctx.currentTime - this.ctxClockOrigin) * this.rate;
    return Math.max(0, pos);
  }

  async play(from?: number): Promise<void> {
    const ctx = this.ensureContext();
    try {
      if (ctx.state === 'suspended' && ctx.resume) await ctx.resume();
    } catch {
      /* ignore */
    }
    await this.decodeAll();
    const duration = this.computeDuration();
    let start = from ?? (this.snap.status === 'paused' ? this.snap.position : this.snap.position);
    if (from === undefined && this.snap.status === 'ready' && this.snap.position >= duration && duration > 0) {
      start = this.snap.loop ? this.snap.loop.start : 0;
    }
    if (this.snap.loop) start = Math.min(Math.max(start, this.snap.loop.start), this.snap.loop.end);
    start = Math.max(0, start);
    this.reschedule(start, false);
    this.playing = true;
    this.origin = start;
    this.ctxClockOrigin = ctx.currentTime;
    this.setSnap({ status: 'playing', position: start, duration, error: null });
    this.startRaf();
  }

  private reschedule(from: number, soft: boolean) {
    const ctx = this.ctx;
    if (!ctx || !this.project) return;
    const fade = clickFadeSeconds();
    const now = ctx.currentTime;
    if (soft) {
      for (const live of this.liveClips) {
        try {
          const g = live.volGain.gain;
          g.cancelScheduledValues(now);
          g.setValueAtTime(g.value, now);
          g.linearRampToValueAtTime(0, now + fade);
        } catch { /* node may already be gone */ }
      }
      for (const live of this.liveClips) {
        try { live.source.stop(now + fade); } catch { /* already stopped */ }
      }
    } else {
      this.stopSources(now);
    }
    this.liveClips = [];

    const until = this.snap.loop ? this.snap.loop.end : undefined;
    const planned = planPlay(this.project, from, until);
    const missing = new Set(this.snap.missing);
    for (const plan of planned) {
      if (missing.has(plan.clipId)) continue;
      if (this.isPlaceholder(plan.clipId)) continue;
      const entry = this.byClipId.get(plan.clipId);
      if (!entry?.buffer) {
        missing.add(plan.clipId);
        continue;
      }
      const track = this.tracks.find((t) => t.id === plan.trackId);
      if (!track) continue;
      const r = this.rate;
      const scaled = r === 1 ? plan : { ...plan, when: plan.when / r, offset: plan.offset / r, playDuration: plan.playDuration / r, duration: plan.duration / r };
      const fades = r === 1 ? plan.fades : { ...plan.fades, fadeIn: plan.fades.fadeIn / r, fadeOut: plan.fades.fadeOut / r };
      this.startPlanned(ctx, scaled, entry.buffer, track, now + (soft ? fade : 0), fades);
    }
    if (missing.size !== this.snap.missing.length) this.setSnap({ missing: [...missing] });
    this.scheduleDucking(ctx, from, now + (soft ? fade : 0));
    this.applyTrackParams();
    if (this.masterGain) {
      const g = this.masterGain.gain;
      g.cancelScheduledValues(now);
      g.setTargetAtTime(this.masterVolume, now, TARGET_TAU);
    }
  }

  private startPlanned(
    ctx: AudioContextLike,
    plan: ReturnType<typeof planPlay>[number],
    buffer: AudioBuffer,
    track: Track,
    graphTime: number,
    fades: EffectiveFades,
  ) {
    const when = graphTime + plan.when;
    const fx = this.fx.get(plan.clipId) ?? DEFAULT_FX;
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    const fadeGain = ctx.createGain();
    const volGain = ctx.createGain();
    const eqLow = ctx.createBiquadFilter();
    const eqMid = ctx.createBiquadFilter();
    const eqHigh = ctx.createBiquadFilter();
    const panner = ctx.createStereoPanner();
    eqLow.type = 'lowshelf';
    eqLow.frequency.value = 200;
    eqLow.Q.value = EQ_Q;
    eqLow.gain.value = fx.eq_low;
    eqMid.type = 'peaking';
    eqMid.frequency.value = 1000;
    eqMid.Q.value = EQ_Q;
    eqMid.gain.value = fx.eq_mid;
    eqHigh.type = 'highshelf';
    eqHigh.frequency.value = 5000;
    eqHigh.Q.value = EQ_Q;
    eqHigh.gain.value = fx.eq_high;
    volGain.gain.value = fx.volume;
    panner.pan.value = fx.pan;
    this.applyFadeEnvelope(fadeGain, when, plan.offset, plan.playDuration, plan.duration, fades);

    const tnodes = this.trackNodes(ctx, track);
    source.connect(fadeGain);
    fadeGain.connect(volGain);
    volGain.connect(eqLow);
    eqLow.connect(eqMid);
    eqMid.connect(eqHigh);
    eqHigh.connect(panner);
    panner.connect(tnodes.gain);

    const maxOff = Math.max(0, buffer.duration - 1e-4);
    const looping = this.isLoop(plan.clipId) && buffer.duration > 0.05;
    if (looping) { source.loop = true; source.loopStart = 0; source.loopEnd = buffer.duration; }
    const offset = looping ? plan.offset % buffer.duration : Math.min(plan.offset, maxOff);
    const dur = looping ? plan.playDuration : Math.min(plan.playDuration, Math.max(0, buffer.duration - offset));
    try {
      source.start(when, offset, dur);
    } catch {
      return;
    }
    source.onended = () => { /* position handled in rAF */ };
    this.liveClips.push({
      clipId: plan.clipId,
      trackId: plan.trackId,
      source,
      fadeGain,
      volGain,
      eqLow,
      eqMid,
      eqHigh,
      panner,
    });
  }

  private applyFadeEnvelope(
    node: GainNode,
    when: number,
    offset: number,
    playDuration: number,
    clipDuration: number,
    fades: EffectiveFades,
  ) {
    const g = node.gain;
    const end = when + playDuration;
    const fadeInStart = when - offset; // clip t=0 in context time
    const fadeInEnd = fadeInStart + fades.fadeIn;
    const fadeOutStart = fadeInStart + clipDuration - fades.fadeOut;
    g.cancelScheduledValues(when);
    // Starting gain at `offset`.
    const startGain = (() => {
      let v = 1;
      if (fades.fadeIn > 0 && offset < fades.fadeIn) {
        const x = offset / fades.fadeIn;
        v *= fades.fadeInCurve === 'equal-power' ? Math.sin(x * Math.PI / 2) : x;
      }
      if (fades.fadeOut > 0 && offset > clipDuration - fades.fadeOut) {
        const x = (clipDuration - offset) / fades.fadeOut;
        v *= fades.fadeOutCurve === 'equal-power' ? Math.sin(Math.max(0, x) * Math.PI / 2) : Math.max(0, x);
      }
      return v;
    })();
    g.setValueAtTime(startGain, when);
    if (fades.fadeIn > 0 && offset < fades.fadeIn && fadeInEnd > when) {
      const remaining = fadeInEnd - when;
      const already = offset / fades.fadeIn;
      const samples = fadeCurveSamples(32, fades.fadeInCurve, 'in');
      // start from `already` along the curve
      const sliced = samples.map((_, i, arr) => {
        const x = already + (1 - already) * (i / (arr.length - 1));
        return fades.fadeInCurve === 'equal-power' ? Math.sin(x * Math.PI / 2) : x;
      });
      try { g.setValueCurveAtTime(Float32Array.from(sliced), when, remaining); }
      catch { g.linearRampToValueAtTime(1, fadeInEnd); }
    } else if (startGain < 1 && !(fades.fadeOut > 0 && offset > clipDuration - fades.fadeOut)) {
      g.setValueAtTime(1, Math.max(when, fadeInEnd));
    }
    if (fades.fadeOut > 0 && fadeOutStart < end) {
      const startAt = Math.max(when, fadeOutStart);
      if (startAt < end) {
        const samples = fadeCurveSamples(32, fades.fadeOutCurve, 'out');
        try { g.setValueCurveAtTime(samples, startAt, end - startAt); }
        catch { g.linearRampToValueAtTime(0, end); }
      }
    }
  }

  private scheduleDucking(_ctx: AudioContextLike, from: number, graphTime: number) {
    if (!this.project) return;
    const spans = voiceSpans(this.project);
    const duckLin = this.ducking ? dbToLin(this.duckingDb) : 1;
    for (const tr of this.tracks) {
      const nodes = this.liveTracks.get(tr.id);
      if (!nodes) continue;
      const g = nodes.duckGain.gain;
      const now = graphTime;
      g.cancelScheduledValues(now);
      const isVoice = (tr.type || 'voice') === 'voice';
      if (isVoice || !this.ducking) {
        g.setValueAtTime(1, now);
        continue;
      }
      // Build automation from `from` to duration + release.
      const end = (this.snap.loop?.end ?? this.snap.duration) + 0.3;
      const step = 0.01;
      let last = -1;
      g.setValueAtTime(this.currentDuck(from, spans, duckLin), now);
      for (let t = from; t <= end; t += step) {
        const val = this.currentDuck(t, spans, duckLin);
        if (last < 0 || Math.abs(val - last) > 0.002) {
          g.linearRampToValueAtTime(val, now + (t - from) / this.rate);
          last = val;
        }
      }
    }
  }

  private currentDuck(t: number, spans: Array<{ start: number; end: number }>, duckLin: number): number {
    let inVoice = false;
    let sinceStart = Infinity;
    let sinceEnd = Infinity;
    for (const s of spans) {
      if (t >= s.start && t < s.end) {
        inVoice = true;
        sinceStart = Math.min(sinceStart, t - s.start);
      } else if (t >= s.end) {
        sinceEnd = Math.min(sinceEnd, t - s.end);
      }
    }
    const attack = 0.02;
    const release = 0.25;
    if (inVoice) {
      if (sinceStart < attack) return 1 - (1 - duckLin) * (sinceStart / attack);
      return duckLin;
    }
    if (sinceEnd < release) return duckLin + (1 - duckLin) * (sinceEnd / release);
    return 1;
  }

  private stopSources(at?: number) {
    const t = at ?? this.ctx?.currentTime ?? 0;
    for (const live of this.liveClips) {
      try { live.source.stop(t); } catch { /* already stopped */ }
      try { live.source.disconnect(); } catch { /* */ }
    }
    this.liveClips = [];
  }

  pause(): void {
    if (!this.playing) {
      this.setSnap({ status: 'paused', position: this.snap.position });
      return;
    }
    const pos = this.currentPosition();
    this.playing = false;
    this.stopRaf();
    this.stopSources();
    this.setSnap({ status: 'paused', position: pos });
  }

  stop(): void {
    this.playing = false;
    this.stopRaf();
    this.stopSources();
    this.origin = 0;
    this.setSnap({ status: 'ready', position: 0 });
  }

  seek(seconds: number): void {
    let s = Math.max(0, seconds);
    if (this.snap.duration > 0) s = Math.min(s, this.snap.duration);
    if (this.snap.loop) s = Math.min(Math.max(s, this.snap.loop.start), this.snap.loop.end);
    if (this.playing && this.ctx) {
      this.reschedule(s, true);
      this.origin = s;
      this.ctxClockOrigin = this.ctx.currentTime;
      this.setSnap({ position: s, status: 'playing' });
    } else {
      this.setSnap({ position: s });
    }
  }

  getRate(): number {
    return this.rate;
  }

  async setRate(rate: number): Promise<void> {
    const r = Math.min(4, Math.max(0.25, Number(rate) || 1));
    if (Math.abs(r - this.rate) < 1e-6) return;
    const pos = this.currentPosition();
    const wasPlaying = this.playing;
    if (wasPlaying) {
      // keep going from the same timeline point; the stretched buffers are fetched first
      this.playing = false;
      this.stopRaf();
      this.stopSources();
      this.snap = { ...this.snap, position: pos };
    }
    this.rate = r;
    if (this.project) await this.load(this.project);
    if (wasPlaying) await this.play(pos);
    this.emit();
  }

  setLoop(range: { start: number; end: number } | null): void {
    this.setSnap({ loop: range });
    if (this.playing) this.reschedule(this.currentPosition(), true);
  }

  setClipFx(clipId: string, fx: Partial<ClipFx>): void {
    const prev = this.fx.get(clipId) ?? { ...DEFAULT_FX };
    const next = { ...prev, ...fx };
    this.fx.set(clipId, next);
    const now = this.ctx?.currentTime ?? 0;
    for (const live of this.liveClips) {
      if (live.clipId !== clipId) continue;
      if (fx.volume != null) {
        live.volGain.gain.cancelScheduledValues(now);
        live.volGain.gain.setTargetAtTime(next.volume, now, TARGET_TAU);
      }
      if (fx.pan != null) {
        live.panner.pan.cancelScheduledValues(now);
        live.panner.pan.setTargetAtTime(next.pan, now, TARGET_TAU);
      }
      if (fx.eq_low != null) live.eqLow.gain.setTargetAtTime(next.eq_low, now, TARGET_TAU);
      if (fx.eq_mid != null) live.eqMid.gain.setTargetAtTime(next.eq_mid, now, TARGET_TAU);
      if (fx.eq_high != null) live.eqHigh.gain.setTargetAtTime(next.eq_high, now, TARGET_TAU);
    }
    // Fade changes apply on the next schedule; volume/pan/eq are live.
    this.emit();
  }

  setTrack(trackId: string, patch: Partial<Pick<Track, 'volume' | 'pan' | 'muted' | 'solo'>>): void {
    this.tracks = this.tracks.map((t) => (t.id === trackId ? { ...t, ...patch } : t));
    this.applyTrackParams();
    this.emit();
  }

  private applyTrackParams() {
    const now = this.ctx?.currentTime ?? 0;
    for (const tr of this.tracks) {
      const nodes = this.liveTracks.get(tr.id);
      if (!nodes) continue;
      nodes.gain.gain.cancelScheduledValues(now);
      nodes.gain.gain.setTargetAtTime(this.trackGainValue(tr), now, TARGET_TAU);
      nodes.panner.pan.cancelScheduledValues(now);
      nodes.panner.pan.setTargetAtTime(tr.pan ?? 0, now, TARGET_TAU);
    }
  }

  setMaster(volume: number): void {
    this.masterVolume = volume;
    const now = this.ctx?.currentTime ?? 0;
    if (this.masterGain) {
      this.masterGain.gain.cancelScheduledValues(now);
      this.masterGain.gain.setTargetAtTime(volume, now, TARGET_TAU);
    }
    this.emit();
  }

  async previewClip(clipId: string): Promise<void> {
    const ctx = this.ensureContext();
    try { if (ctx.state === 'suspended' && ctx.resume) await ctx.resume(); } catch { /* */ }
    await this.decodeAll();
    const entry = this.byClipId.get(clipId);
    if (!entry?.buffer || !this.project) return;
    let track = this.tracks.find((t) => (t.clips ?? []).some((c) => c.id === clipId));
    const clip = track?.clips.find((c) => c.id === clipId);
    if (!track || !clip) return;
    // Preview one clip alone: mute others via a temporary schedule of just this clip.
    const solo: EngineProject = {
      ...this.project,
      tracks: this.tracks.map((t) => ({
        ...t,
        clips: t.id === track!.id ? t.clips.filter((c) => c.id === clipId) : [],
      })),
    };
    const saved = this.project;
    this.project = solo;
    this.playing = true;
    this.origin = clip.start_time;
    this.ctxClockOrigin = ctx.currentTime;
    this.reschedule(clip.start_time, false);
    this.setSnap({ status: 'playing', position: clip.start_time, duration: this.computeDuration() });
    this.project = saved;
    this.startRaf();
  }

  getPeaks(clipId: string, buckets: number): Float32Array | null {
    const entry = this.byClipId.get(clipId);
    const buf = entry?.buffer ?? entry?.peaksBuffer ?? null;
    if (!entry || !buf || buckets <= 0) return null;
    const cached = entry.peaks.get(buckets);
    if (cached) return cached;
    const chans: Float32Array[] = [];
    for (let i = 0; i < buf.numberOfChannels; i++) chans.push(buf.getChannelData(i));
    const peaks = computePeaks(chans, buckets);
    entry.peaks.set(buckets, peaks);
    return peaks;
  }

  getMeters(): MeterLevels {
    const silent = { l: -Infinity, r: -Infinity };
    if (!this.analyserL || !this.analyserR || !this.meterBufL || !this.meterBufR) return silent;
    const peak = (node: AnalyserNode, buf: Float32Array): number => {
      try {
        node.getFloatTimeDomainData(buf as unknown as Float32Array<ArrayBuffer>);
      } catch {
        return -Infinity;
      }
      let m = 0;
      for (let i = 0; i < buf.length; i++) m = Math.max(m, Math.abs(buf[i]));
      return m > 0 ? 20 * Math.log10(m) : -Infinity;
    };
    return { l: peak(this.analyserL, this.meterBufL), r: peak(this.analyserR, this.meterBufR) };
  }

  /** Imperative / tests: may refresh the clock. Not safe as a useSyncExternalStore getSnapshot. */
  getSnapshot(): EngineSnapshot {
    this.refreshClock();
    return this.snap;
  }

  /** Referentially stable between published frames — use this from React. */
  getPublishedSnapshot(): EngineSnapshot {
    return this.published;
  }

  private refreshClock(): void {
    if (!this.playing) return;
    const pos = this.currentPosition();
    const loop = this.snap.loop;
    const end = loop ? loop.end : this.snap.duration;
    if (end > 0 && pos >= end - 1e-4) {
      if (loop) {
        const next = loop.start;
        this.origin = next;
        if (this.ctx) this.ctxClockOrigin = this.ctx.currentTime;
        this.reschedule(next, true);
        if (this.snap.position !== next || this.snap.status !== 'playing') {
          this.snap = { ...this.snap, position: next, status: 'playing' };
        }
      } else if (this.snap.status !== 'ready' || this.snap.position !== this.snap.duration) {
        this.playing = false;
        this.stopRaf();
        this.stopSources();
        this.snap = { ...this.snap, position: this.snap.duration, status: 'ready' };
      }
      return;
    }
    if (this.snap.position !== pos) this.snap = { ...this.snap, position: pos };
  }

  subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  }

  dispose(): void {
    this.playing = false;
    this.stopRaf();
    this.stopSources();
    this.listeners.clear();
    if (this.ctx) {
      try { void this.ctx.close(); } catch { /* */ }
    }
    this.ctx = null;
    this.cache.clear();
    this.byClipId.clear();
    this.liveTracks.clear();
  }

  private startRaf() {
    if (this.rafId != null) return;
    const tick = () => {
      this.rafId = null;
      if (!this.playing) return;
      this.refreshClock();
      if (this.published !== this.snap) {
        this.published = this.snap;
        this.emit();
      }
      if (this.playing) this.rafId = this.deps.raf(tick);
    };
    this.rafId = this.deps.raf(tick);
  }

  private stopRaf() {
    if (this.rafId != null) {
      this.deps.caf(this.rafId);
      this.rafId = null;
    }
  }
}

export function createAudioEngine(deps?: AudioEngineDeps): AudioEngine {
  return new WebAudioEngine(deps);
}

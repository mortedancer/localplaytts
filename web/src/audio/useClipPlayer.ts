/**
 * [ui-base contract] Single-file player hook (editor mini-player, voices,
 * character reference, queue preview). Only one instance plays at a time:
 * starting this one stops the previous.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { ClipPlayerApi } from './types';
import { applyRate, usePlaybackRate } from '@/lib/playback-rate';

interface ActiveHandle {
  stop: () => void;
}

let active: ActiveHandle | null = null;

function takeSlot(handle: ActiveHandle) {
  if (active && active !== handle) active.stop();
  active = handle;
}

function releaseSlot(handle: ActiveHandle) {
  if (active === handle) active = null;
}

export function useClipPlayer(src: string | null): ClipPlayerApi {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const handleRef = useRef<ActiveHandle | null>(null);
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(0);
  const rafRef = useRef<number | null>(null);
  const rate = usePlaybackRate();
  const rateRef = useRef(rate);
  rateRef.current = rate;
  useEffect(() => { applyRate(audioRef.current, rate); }, [rate]);

  const stopRaf = () => {
    if (rafRef.current != null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  };

  const tick = useCallback(() => {
    const el = audioRef.current;
    if (el) {
      setPosition(el.currentTime || 0);
      if (Number.isFinite(el.duration) && el.duration > 0) setDuration(el.duration);
    }
    rafRef.current = requestAnimationFrame(tick);
  }, []);

  const startRaf = useCallback(() => {
    if (rafRef.current != null) return;
    rafRef.current = requestAnimationFrame(tick);
  }, [tick]);

  const pauseInternal = useCallback(() => {
    const el = audioRef.current;
    if (el) el.pause();
    setPlaying(false);
    stopRaf();
    if (handleRef.current) releaseSlot(handleRef.current);
  }, []);

  useEffect(() => {
    const handle: ActiveHandle = { stop: () => pauseInternal() };
    handleRef.current = handle;
    return () => {
      stopRaf();
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current.src = '';
      }
      releaseSlot(handle);
    };
  }, [pauseInternal]);

  useEffect(() => {
    pauseInternal();
    setPosition(0);
    setDuration(0);
    if (!src) {
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current.removeAttribute('src');
        audioRef.current.load();
      }
      return;
    }
    const el = audioRef.current ?? new Audio();
    audioRef.current = el;
    el.preload = 'metadata';
    const onMeta = () => {
      if (Number.isFinite(el.duration) && el.duration > 0) setDuration(el.duration);
    };
    const onEnded = () => {
      setPlaying(false);
      setPosition(el.duration || 0);
      stopRaf();
      if (handleRef.current) releaseSlot(handleRef.current);
    };
    const onTime = () => setPosition(el.currentTime || 0);
    el.addEventListener('loadedmetadata', onMeta);
    el.addEventListener('ended', onEnded);
    el.addEventListener('timeupdate', onTime);
    // pc-run-fixes-3 #4: the element is reused across lines — reset its clock synchronously so
    // a running rAF tick can never show the previous line's time on the new one.
    try { el.currentTime = 0; } catch { /* not seekable before load: load() resets it anyway */ }
    el.src = src;
    el.load();
    applyRate(el, rateRef.current); // D3: listening speed, pitch kept (load() resets the rate)
    return () => {
      el.removeEventListener('loadedmetadata', onMeta);
      el.removeEventListener('ended', onEnded);
      el.removeEventListener('timeupdate', onTime);
    };
  }, [src, pauseInternal]);

  const toggle = useCallback(() => {
    const el = audioRef.current;
    if (!src || !el) return;
    if (!el.paused && playing) {
      pauseInternal();
      return;
    }
    if (handleRef.current) takeSlot(handleRef.current);
    applyRate(el, rateRef.current);
    const p = el.play();
    if (p && typeof p.then === 'function') {
      p.then(() => {
        setPlaying(true);
        startRaf();
      }).catch(() => {
        setPlaying(false);
      });
    } else {
      setPlaying(true);
      startRaf();
    }
  }, [src, playing, pauseInternal, startRaf]);

  const seek = useCallback((seconds: number) => {
    const el = audioRef.current;
    const t = Math.max(0, seconds);
    if (el) el.currentTime = t;
    setPosition(t);
  }, []);

  return { src, playing, position, duration, toggle, seek };
}

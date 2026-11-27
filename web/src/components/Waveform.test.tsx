import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render } from '@testing-library/react';
import Waveform from './Waveform';

// Simulates the Voices card: a 1fr cell whose content box is `cell` px and
// whose clientWidth includes 14px padding on both sides. The old component
// copied clientWidth into canvas.style.width -> the cell grew by 28px per
// ResizeObserver tick, forever.
let observers: Array<() => void> = [];

class FakeRO {
  cb: () => void;
  constructor(cb: () => void) {
    this.cb = cb;
    observers.push(() => this.cb());
  }
  observe() {}
  unobserve() {}
  disconnect() {}
}

const CELL = 240;

beforeEach(() => {
  observers = [];
  vi.stubGlobal('ResizeObserver', FakeRO);
  // Canvas CSS width: 100% of the container content box unless an explicit px width was set.
  vi.spyOn(HTMLCanvasElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLCanvasElement) {
    const px = parseFloat(this.style.width);
    const w = this.style.width.endsWith('px') && px > CELL ? px : CELL;
    return { width: w, height: 28, top: 0, left: 0, right: w, bottom: 28, x: 0, y: 0, toJSON() {} } as DOMRect;
  });
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, get: () => CELL + 28 });
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(
    () => ({ setTransform() {}, clearRect() {}, fillRect() {}, fillStyle: '' }) as unknown as CanvasRenderingContext2D,
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  delete (HTMLElement.prototype as unknown as Record<string, unknown>).clientWidth;
});

describe('Waveform', () => {
  it('fills the card width once and does not grow on repeated resize callbacks', () => {
    const { container, rerender } = render(
      <div style={{ padding: 14 }}>
        <Waveform seed={3} height={28} />
      </div>,
    );
    const canvas = container.querySelector('canvas') as HTMLCanvasElement;
    expect(canvas.style.width).toBe('100%');
    const first = canvas.width;
    expect(first).toBeGreaterThan(0);
    act(() => {
      for (let i = 0; i < 50; i++) observers.forEach((fire) => fire());
    });
    expect(canvas.style.width).toBe('100%');
    expect(canvas.width).toBe(first);
    // Playback progress only recolours, it must not resize.
    rerender(
      <div style={{ padding: 14 }}>
        <Waveform seed={3} height={28} progress={0.5} />
      </div>,
    );
    expect(canvas.width).toBe(first);
    expect(canvas.style.width).toBe('100%');
  });
});

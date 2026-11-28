import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ReferenceTrim, { clampWindow, moveEnd, moveStart } from './ReferenceTrim';

const INFO = { message: 'длинно', too_long: true as const, duration_sec: 31.4, suggested: { start: 8.2, end: 20.2 }, peaks: Array.from({ length: 300 }, (_, i) => (i % 7) / 7) };

describe('ReferenceTrim (do_utra #4)', () => {
  it('window stays 3–15 s inside the recording', () => {
    expect(clampWindow(-2, 40, 31.4)).toEqual({ start: 0, end: 15 });
    expect(moveStart({ start: 8, end: 20 }, 2, 31.4)).toEqual({ start: 2, end: 17 });
    expect(moveStart({ start: 8, end: 10 }, 9, 31.4)).toEqual({ start: 9, end: 12 });
    expect(moveEnd({ start: 8, end: 20 }, 30, 31.4)).toEqual({ start: 15, end: 30 });
    expect(moveEnd({ start: 8, end: 20 }, 9, 31.4)).toEqual({ start: 6, end: 9 });
  });

  it('starts at the suggested best window and uploads the chosen cut', () => {
    const onPick = vi.fn();
    render(<ReferenceTrim info={INFO} fileName="sample.mp3" onPick={onPick} onCancel={() => {}} />);
    expect(screen.getByTestId('ref-trim-len')).toHaveTextContent('8.2–20.2 s · 12.0 s');
    fireEvent.change(screen.getByTestId('ref-trim-start'), { target: { value: '1' } });
    expect(screen.getByTestId('ref-trim-len')).toHaveTextContent('1.0–16.0 s · 15.0 s');
    fireEvent.click(screen.getByTestId('ref-trim-best'));
    fireEvent.click(screen.getByTestId('ref-trim-apply'));
    expect(onPick).toHaveBeenCalledWith(8.2, 20.2);
  });
});

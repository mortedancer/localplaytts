import { describe, it, expect } from 'vitest';
import { rangeSelect, rangeSelectIds } from './rangeSelect';

const ids = ['l1', 'l2', 'l3', 'l4', 'l5', 'l6', 'l7', 'l8'];

describe('rangeSelect (Shift range like a file manager)', () => {
  it('check line 2, Shift-click line 7 → 6 checked', () => {
    let s = rangeSelect(ids, {}, null, 'l2', true, false);
    s = rangeSelect(ids, s, 'l2', 'l7', true, true);
    expect(Object.keys(s).filter((k) => s[k])).toEqual(['l2', 'l3', 'l4', 'l5', 'l6', 'l7']);
  });
  it('works upwards and unchecks a range with the clicked state', () => {
    const all = Object.fromEntries(ids.map((i) => [i, true]));
    const s = rangeSelect(ids, all, 'l6', 'l3', false, true);
    expect(ids.filter((k) => s[k])).toEqual(['l1', 'l2', 'l7', 'l8']);
  });
  it('without Shift or without an anchor toggles one row', () => {
    expect(rangeSelect(ids, {}, 'l2', 'l5', true, false)).toEqual({ l5: true });
    expect(rangeSelect(ids, {}, null, 'l5', true, true)).toEqual({ l5: true });
    expect(rangeSelect(ids, {}, 'gone', 'l5', true, true)).toEqual({ l5: true });
  });
  it('id-list flavour keeps list order and foreign ids', () => {
    expect(rangeSelectIds(ids, ['x9', 'l1'], 'l1', 'l3', true, true)).toEqual(['l1', 'l2', 'l3', 'x9']);
    expect(rangeSelectIds(ids, ['l1', 'l2', 'l3'], 'l3', 'l2', false, true)).toEqual(['l1']);
  });
});

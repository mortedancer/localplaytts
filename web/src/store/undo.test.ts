import { describe, expect, it } from 'vitest';
import { createUndoStack } from './undo';

describe('undo stack', () => {
  it('undoes and redoes in order, and a new push clears redo', async () => {
    const values = [0];
    const stack = createUndoStack();
    stack.push({
      label: 'move +1',
      undo: () => { values[0] -= 1; },
      redo: () => { values[0] += 1; },
    });
    values[0] = 1;
    stack.push({
      label: 'move +2',
      undo: () => { values[0] -= 2; },
      redo: () => { values[0] += 2; },
    });
    values[0] = 3;
    expect(stack.canUndo).toBe(true);
    expect(stack.undoLabel).toBe('move +2');
    await stack.undo();
    expect(values[0]).toBe(1);
    await stack.undo();
    expect(values[0]).toBe(0);
    expect(stack.canUndo).toBe(false);
    await stack.redo();
    expect(values[0]).toBe(1);
    // new op clears redo
    stack.push({
      label: 'move +5',
      undo: () => { values[0] -= 5; },
      redo: () => { values[0] += 5; },
    });
    values[0] = 6;
    expect(stack.canRedo).toBe(false);
    expect(stack.size()).toEqual({ undo: 2, redo: 0 });
    await stack.undo();
    expect(values[0]).toBe(1);
  });
});

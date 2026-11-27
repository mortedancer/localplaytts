/** In-memory undo/redo stack. Each command is expected to send the inverse PATCH itself. */
export interface UndoCommand {
  label: string;
  undo: () => void | Promise<void>;
  redo: () => void | Promise<void>;
}

export interface UndoStack {
  push(cmd: UndoCommand): void;
  undo(): Promise<UndoCommand | undefined>;
  redo(): Promise<UndoCommand | undefined>;
  readonly canUndo: boolean;
  readonly canRedo: boolean;
  readonly undoLabel: string | null;
  readonly redoLabel: string | null;
  clear(): void;
  size(): { undo: number; redo: number };
}

export function createUndoStack(limit = 80): UndoStack {
  const undoStack: UndoCommand[] = [];
  const redoStack: UndoCommand[] = [];
  return {
    push(cmd) {
      undoStack.push(cmd);
      if (undoStack.length > limit) undoStack.shift();
      redoStack.length = 0;
    },
    async undo() {
      const cmd = undoStack.pop();
      if (!cmd) return undefined;
      await cmd.undo();
      redoStack.push(cmd);
      return cmd;
    },
    async redo() {
      const cmd = redoStack.pop();
      if (!cmd) return undefined;
      await cmd.redo();
      undoStack.push(cmd);
      return cmd;
    },
    get canUndo() {
      return undoStack.length > 0;
    },
    get canRedo() {
      return redoStack.length > 0;
    },
    get undoLabel() {
      return undoStack.length ? undoStack[undoStack.length - 1].label : null;
    },
    get redoLabel() {
      return redoStack.length ? redoStack[redoStack.length - 1].label : null;
    },
    clear() {
      undoStack.length = 0;
      redoStack.length = 0;
    },
    size() {
      return { undo: undoStack.length, redo: redoStack.length };
    },
  };
}

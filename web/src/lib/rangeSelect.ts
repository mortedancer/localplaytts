/**
 * pc-run-fixes-8 (maintainer): Shift-click on a checkbox sets every row between the last clicked row
 * and this one to the clicked box's new state — like a file manager. Plain click toggles one row
 * and becomes the new anchor. Pure function: easy to test and reuse in every checkbox list.
 */
export function rangeSelect(
  order: string[], checked: Record<string, boolean>, anchor: string | null, clicked: string, value: boolean, shift: boolean,
): Record<string, boolean> {
  const next = { ...checked };
  const a = anchor ? order.indexOf(anchor) : -1;
  const b = order.indexOf(clicked);
  if (shift && a >= 0 && b >= 0) {
    const [lo, hi] = a < b ? [a, b] : [b, a];
    for (let i = lo; i <= hi; i++) next[order[i]] = value;
  } else {
    next[clicked] = value;
  }
  return next;
}

/** Array flavour for lists that keep the selection as an id list (timeline, voices). */
export function rangeSelectIds(order: string[], selected: string[], anchor: string | null, clicked: string, value: boolean, shift: boolean): string[] {
  const map: Record<string, boolean> = {};
  for (const id of selected) map[id] = true;
  const next = rangeSelect(order, map, anchor, clicked, value, shift);
  return order.filter((id) => next[id]).concat(selected.filter((id) => !order.includes(id) && next[id]));
}

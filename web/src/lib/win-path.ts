import { t as tu } from '@/i18n';
/** Collapse JSON-escaped backslashes in Windows paths: F:\\GitHub → F:\GitHub. */
export function displayWinPath(path: string): string {
  if (!path) return path;
  let prev = '';
  let cur = path;
  while (cur !== prev) {
    prev = cur;
    cur = cur.replace(/\\\\/g, '\\');
  }
  return cur;
}

export function defaultPathHint(dir: string): string {
  return tu('s.469631cb16') + ' ' + displayWinPath(dir);
}

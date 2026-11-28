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
  return 'По умолчанию ' + displayWinPath(dir);
}

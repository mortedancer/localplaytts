/** Remember the last opened project so AboutFlow and similar pages can link to it. */

const PROJECT_KEY = 'localplaytts.lastProjectId';
const CHAR_KEY = 'localplaytts.lastCharacterId';

function canUse(): boolean {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';
}

export function rememberProject(projectId?: string | null, characterId?: string | null): void {
  if (!canUse()) return;
  if (projectId) window.localStorage.setItem(PROJECT_KEY, projectId);
  if (characterId) window.localStorage.setItem(CHAR_KEY, characterId);
}

export function lastProjectId(): string | null {
  if (!canUse()) return null;
  return window.localStorage.getItem(PROJECT_KEY);
}

export function lastCharacterId(): string | null {
  if (!canUse()) return null;
  return window.localStorage.getItem(CHAR_KEY);
}

/** Path into the last project, or `/` when none has been opened. */
export function projectHref(suffix = '', query = ''): string {
  const id = lastProjectId();
  if (!id) return '/';
  const path = suffix
    ? `/project/${id}${suffix.startsWith('/') ? suffix : `/${suffix}`}`
    : `/project/${id}`;
  return query ? `${path}?${query}` : path;
}

export function characterHref(): string {
  const id = lastProjectId();
  if (!id) return '/';
  const ch = lastCharacterId();
  return ch ? `/project/${id}/character/${ch}` : `/project/${id}`;
}

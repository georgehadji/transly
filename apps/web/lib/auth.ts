"use client";

const STORAGE_PREFIX = "transly:project_key:";

export function getProjectKey(projectId: string): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(`${STORAGE_PREFIX}${projectId}`);
}

export function setProjectKey(projectId: string, key: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(`${STORAGE_PREFIX}${projectId}`, key);
}

export function removeProjectKey(projectId: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(`${STORAGE_PREFIX}${projectId}`);
}

/**
 * Project ids this browser holds a key for.
 *
 * The dashboard used to ask the API for every project. That endpoint now
 * requires an admin key, because combined with the public key-recovery route
 * it let anyone enumerate all projects and read their contents. Listing what
 * is stored locally gives the same view to the person who created the
 * projects, without exposing anything to anyone else.
 */
export function getKnownProjectIds(): string[] {
  if (typeof window === "undefined") return [];

  const ids: string[] = [];
  for (let i = 0; i < window.localStorage.length; i += 1) {
    const storageKey = window.localStorage.key(i);
    if (storageKey?.startsWith(STORAGE_PREFIX)) {
      ids.push(storageKey.slice(STORAGE_PREFIX.length));
    }
  }
  return ids;
}

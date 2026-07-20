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

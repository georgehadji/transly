/** Every React Query key. Queries and invalidations must share these, or a
 * mutation silently refreshes nothing. */
export const queryKeys = {
  projects: ["projects"] as const,
  project: (projectId: string) => ["project", projectId] as const,
  documents: (projectId: string) => ["documents", projectId] as const,
  segments: (documentId: string | null) => ["segments", documentId] as const,
  glossary: (projectId: string) => ["glossary", projectId] as const,
  dashboard: (projectId: string | null) => ["dashboard", projectId] as const,
};

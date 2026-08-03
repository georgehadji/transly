import {
  GlossaryEntryCreate,
  GlossaryEntryResponse,
  ProjectCreate,
  ProjectResponse,
} from "@transly/shared";
import { getKnownProjectIds, getProjectKey } from "./auth";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function fetchJson<T>(
  url: string,
  options?: RequestInit,
  authProjectId?: string
): Promise<T> {
  const headers: Record<string, string> = {
    ...(options?.body ? { "Content-Type": "application/json" } : {}),
  };

  if (authProjectId) {
    const key = getProjectKey(authProjectId);
    if (key) {
      headers["Authorization"] = `Bearer ${key}`;
    }
  }

  const response = await fetch(`${API_BASE}${url}`, {
    ...options,
    headers: {
      ...headers,
      ...options?.headers,
    },
  });
  if (!response.ok) {
    throw new Error(`API error: ${response.status} ${response.statusText}`);
  }
  return response.json() as Promise<T>;
}

export async function getProjects(): Promise<ProjectResponse[]> {
  // Built from the project keys this browser holds rather than from the API's
  // listing route, which now requires an admin key. Enumerating every project
  // was what turned the public key-recovery route into a way to read them all.
  const ids = getKnownProjectIds();
  const projects = await Promise.all(
    ids.map((id) => getProject(id).catch(() => null))
  );
  return projects.filter((p): p is ProjectResponse => p !== null);
}

export async function createProject(data: ProjectCreate): Promise<ProjectResponse> {
  return fetchJson<ProjectResponse>("/projects", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function getProject(id: string): Promise<ProjectResponse> {
  return fetchJson<ProjectResponse>(`/projects/${id}`);
}

export interface DocumentResponse {
  id: string;
  project_id: string;
  filename: string;
  status: string;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export async function listDocuments(projectId: string): Promise<DocumentResponse[]> {
  return fetchJson<DocumentResponse[]>(
    `/projects/${projectId}/documents`,
    undefined,
    projectId
  );
}

export async function getDocument(
  projectId: string,
  documentId: string
): Promise<DocumentResponse> {
  return fetchJson<DocumentResponse>(
    `/projects/${projectId}/documents/${documentId}`,
    undefined,
    projectId
  );
}

export async function uploadDocument(
  projectId: string,
  file: File
): Promise<DocumentResponse> {
  const formData = new FormData();
  formData.append("file", file);

  const headers: Record<string, string> = {};
  const key = getProjectKey(projectId);
  if (key) {
    headers["Authorization"] = `Bearer ${key}`;
  }

  const response = await fetch(
    `${API_BASE}/projects/${projectId}/documents`,
    {
      method: "POST",
      body: formData,
      headers,
    }
  );
  if (!response.ok) {
    throw new Error(`Upload error: ${response.status} ${response.statusText}`);
  }
  return response.json();
}

export async function translateDocument(
  projectId: string,
  documentId: string
): Promise<{ message: string; document_id: string }> {
  return fetchJson<{ message: string; document_id: string }>(
    `/projects/${projectId}/documents/${documentId}/translate`,
    { method: "POST" },
    projectId
  );
}

export interface QaFlag {
  agent: string;
  severity: "error" | "warning" | "info";
  message: string;
}

export interface QaFlags {
  flags: QaFlag[];
  has_errors?: boolean;
  has_warnings?: boolean;
}

export interface SegmentResponse {
  id: string;
  chapter_id: string;
  source_text: string;
  target_text: string | null;
  status: string;
  index: number;
  model_used: string | null;
  qa_flags: QaFlags | null;
}

export async function listSegments(
  projectId: string,
  documentId: string
): Promise<SegmentResponse[]> {
  return fetchJson<SegmentResponse[]>(
    `/documents/${documentId}/segments`,
    undefined,
    projectId
  );
}

export async function updateSegment(
  projectId: string,
  documentId: string,
  segmentId: string,
  data: { target_text?: string; status?: string }
): Promise<SegmentResponse> {
  return fetchJson<SegmentResponse>(
    `/documents/${documentId}/segments/${segmentId}`,
    {
      method: "PATCH",
      body: JSON.stringify(data),
    },
    projectId
  );
}

export async function exportDocument(
  projectId: string,
  documentId: string
): Promise<Blob> {
  const headers: Record<string, string> = {};
  const key = getProjectKey(projectId);
  if (key) {
    headers["Authorization"] = `Bearer ${key}`;
  }

  const response = await fetch(
    `${API_BASE}/projects/${projectId}/documents/${documentId}/export`,
    { method: "POST", headers }
  );
  if (!response.ok) {
    throw new Error(`Export error: ${response.status} ${response.statusText}`);
  }
  return response.blob();
}

export interface ProgressEvent {
  type: "connected" | "status" | "progress" | "error";
  status?: string;
  current?: number;
  total?: number;
  message?: string;
}

export function subscribeToProgress(
  projectId: string,
  documentId: string,
  onEvent: (event: ProgressEvent) => void
): () => void {
  const key = getProjectKey(projectId);
  const url = new URL(`${API_BASE}/documents/${documentId}/progress`);
  if (key) {
    url.searchParams.set("token", key);
  }

  const eventSource = new EventSource(url.toString());

  eventSource.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      onEvent(data);
    } catch {
      // ignore malformed events
    }
  };

  eventSource.onerror = () => {
    eventSource.close();
  };

  return () => {
    eventSource.close();
  };
}

export async function getDashboard(projectId: string): Promise<DashboardResponse> {
  return fetchJson<DashboardResponse>(
    `/projects/${projectId}/dashboard`,
    undefined,
    projectId
  );
}

export interface DashboardResponse {
  project_id: string;
  total_segments: number;
  segments_by_status: Record<string, number>;
  total_cost_milli_cents: number;
  total_qa_cost_milli_cents: number;
  cost_by_model: Record<string, number>;
  qa_flags_by_severity: Record<string, number>;
  qa_flags_by_agent: Record<string, number>;
  model_performance: Record<string, Record<string, number>>;
  documents: Array<{
    id: string;
    filename: string;
    status: string;
    segment_count: number;
  }>;
  terminology_variance: Array<{
    source_term: string;
    target_term: string;
    total_segments: number;
    renderings: Record<string, number>;
  }>;
}

export async function listGlossary(
  projectId: string
): Promise<GlossaryEntryResponse[]> {
  return fetchJson<GlossaryEntryResponse[]>(
    `/projects/${projectId}/glossary`,
    undefined,
    projectId
  );
}

export async function createGlossaryEntry(
  projectId: string,
  data: GlossaryEntryCreate
): Promise<GlossaryEntryResponse> {
  return fetchJson<GlossaryEntryResponse>(
    `/projects/${projectId}/glossary`,
    {
      method: "POST",
      body: JSON.stringify(data),
    },
    projectId
  );
}

export async function deleteGlossaryEntry(
  projectId: string,
  entryId: string
): Promise<void> {
  const headers: Record<string, string> = {};
  const key = getProjectKey(projectId);
  if (key) {
    headers["Authorization"] = `Bearer ${key}`;
  }

  const response = await fetch(
    `${API_BASE}/projects/${projectId}/glossary/${entryId}`,
    { method: "DELETE", headers }
  );
  if (!response.ok) {
    throw new Error(`Delete error: ${response.status} ${response.statusText}`);
  }
}

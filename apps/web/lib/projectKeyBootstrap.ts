import { ProjectResponse } from "@transly/shared";
import { getProject } from "./api";
import { getProjectKey, setProjectKey } from "./auth";

/**
 * Fetch the project and cache its derived API key if this browser doesn't
 * already have one. Both call sites run inside a React Query queryFn, not a
 * component body, so this is a plain async helper rather than a hook.
 */
export async function ensureProjectKeyCached(
  projectId: string
): Promise<ProjectResponse> {
  const project = await getProject(projectId);
  if (project.api_key && !getProjectKey(project.id)) {
    setProjectKey(project.id, project.api_key);
  }
  return project;
}

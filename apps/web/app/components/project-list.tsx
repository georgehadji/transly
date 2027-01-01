"use client";

import { useQuery } from "@tanstack/react-query";
import { getProjects } from "@/lib/api";
import { queryKeys } from "@/lib/queryKeys";
import Link from "next/link";

export function ProjectList() {
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.projects,
    queryFn: getProjects,
  });

  if (isLoading) return <p>Loading projects...</p>;
  if (error) return <p className="text-red-600">Failed to load projects.</p>;
  if (!data || data.length === 0)
    return <p className="text-gray-500">No projects yet.</p>;

  return (
    <ul className="divide-y rounded-lg border">
      {data.map((project) => (
        <li key={project.id} className="p-4 hover:bg-gray-50">
          <Link href={`/projects/view?id=${project.id}`}>
            <div className="flex items-center justify-between">
              <div>
                <h3 className="font-medium">{project.name}</h3>
                <p className="text-sm text-gray-500">
                  {project.source_language} → {project.target_language}
                </p>
              </div>
              <span className="rounded-full bg-gray-100 px-2 py-1 text-xs">
                {project.status}
              </span>
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}

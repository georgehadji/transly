"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getDashboard, getProject, getProjects } from "@/lib/api";
import { getProjectKey, setProjectKey } from "@/lib/auth";
import Link from "next/link";

export default function DashboardPage() {
  const [selectedProject, setSelectedProject] = useState<string | null>(null);

  const { data: projects } = useQuery({
    queryKey: ["projects"],
    queryFn: getProjects,
  });

  const { data: dashboard, isLoading } = useQuery({
    queryKey: ["dashboard", selectedProject],
    queryFn: async () => {
      const projectId = selectedProject!;
      if (!getProjectKey(projectId)) {
        const project = await getProject(projectId);
        if (project.api_key) {
          setProjectKey(projectId, project.api_key);
        }
      }
      return getDashboard(projectId);
    },
    enabled: !!selectedProject,
  });

  return (
    <main className="min-h-screen p-8">
      <div className="mx-auto max-w-6xl">
        <header className="mb-8">
          <h1 className="text-3xl font-bold">Dashboard</h1>
          <p className="text-gray-600">Cost and quality metrics</p>
        </header>

        <div className="mb-6">
          <label className="mb-2 block text-sm font-medium">Select Project</label>
          <select
            value={selectedProject || ""}
            onChange={(e) => setSelectedProject(e.target.value || null)}
            className="rounded-md border px-3 py-2"
          >
            <option value="">Choose a project</option>
            {projects?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>

        {isLoading && <p>Loading metrics...</p>}

        {dashboard && (
          <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
            <MetricCard
              title="Total Segments"
              value={dashboard.total_segments.toString()}
            />
            <MetricCard
              title="Total Cost"
              value={`$${(dashboard.total_cost_milli_cents / 100_000).toFixed(4)}`}
            />
            <MetricCard
              title="QA Cost"
              value={`$${(dashboard.total_qa_cost_milli_cents / 100_000).toFixed(4)}`}
            />

            <div className="rounded-lg border p-4">
              <h3 className="mb-3 font-medium">Segments by Status</h3>
              <StatusList data={dashboard.segments_by_status} />
            </div>

            <div className="rounded-lg border p-4">
              <h3 className="mb-3 font-medium">Cost by Model</h3>
              <StatusList data={dashboard.cost_by_model} />
            </div>

            <div className="rounded-lg border p-4">
              <h3 className="mb-3 font-medium">QA Flags by Severity</h3>
              <StatusList data={dashboard.qa_flags_by_severity} />
            </div>

            <div className="rounded-lg border p-4">
              <h3 className="mb-3 font-medium">QA Flags by Agent</h3>
              <StatusList data={dashboard.qa_flags_by_agent} />
            </div>

            <div className="rounded-lg border p-4">
              <h3 className="mb-3 font-medium">Model Performance</h3>
              {Object.entries(dashboard.model_performance).length === 0 ? (
                <p className="text-sm text-gray-500">No feedback yet</p>
              ) : (
                <ul className="space-y-2">
                  {Object.entries(dashboard.model_performance).map(([model, actions]) => (
                    <li key={model} className="text-sm">
                      <span className="font-medium">{model}</span>
                      <div className="mt-1 flex gap-3 text-xs text-gray-500">
                        {Object.entries(actions).map(([action, count]) => (
                          <span key={action}>
                            {action}: {count}
                          </span>
                        ))}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="md:col-span-2 lg:col-span-3 rounded-lg border p-4">
              <h3 className="mb-3 font-medium">Terminology Variance</h3>
              {dashboard.terminology_variance.length === 0 ? (
                <p className="text-sm text-gray-500">No glossary terms yet</p>
              ) : (
                <ul className="divide-y">
                  {dashboard.terminology_variance.map((term) => (
                    <li key={term.source_term} className="py-2">
                      <div className="text-sm">
                        <span className="font-medium">{term.source_term}</span>
                        <span className="text-gray-500">
                          {" "}→ expected {term.target_term} · {term.total_segments} segments
                        </span>
                      </div>
                      <ul className="mt-1 space-y-0.5 text-xs text-gray-600">
                        {Object.entries(term.renderings).map(([rendering, count]) => (
                          <li key={rendering} className="flex justify-between gap-4">
                            <span className="truncate">{rendering}</span>
                            <span className="shrink-0 font-medium">{count}</span>
                          </li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="md:col-span-2 lg:col-span-3 rounded-lg border p-4">
              <h3 className="mb-3 font-medium">Documents</h3>
              <ul className="divide-y">
                {dashboard.documents.map((doc) => (
                  <li key={doc.id} className="flex items-center justify-between py-2">
                    <Link
                      href={`/projects/view?id=${dashboard.project_id}`}
                      className="text-blue-600 hover:underline"
                    >
                      {doc.filename}
                    </Link>
                    <div className="flex items-center gap-4 text-sm text-gray-500">
                      <span>{doc.status}</span>
                      <span>{doc.segment_count} segments</span>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}

function MetricCard({ title, value }: { title: string; value: string }) {
  return (
    <div className="rounded-lg border p-4">
      <p className="text-sm text-gray-500">{title}</p>
      <p className="text-2xl font-bold">{value}</p>
    </div>
  );
}

function StatusList({ data }: { data: Record<string, number> }) {
  if (Object.keys(data).length === 0) {
    return <p className="text-sm text-gray-500">No data</p>;
  }
  return (
    <ul className="space-y-1">
      {Object.entries(data).map(([key, value]) => (
        <li key={key} className="flex items-center justify-between text-sm">
          <span>{key}</span>
          <span className="font-medium">{value}</span>
        </li>
      ))}
    </ul>
  );
}

"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ProjectDetail } from "./project-detail";

// Static-export builds (`output: "export"`) cannot prerender a filesystem
// route param for arbitrary runtime ids, so the project id travels as a query
// param (`/projects/view?id=...`) read on the client instead.
function ProjectView() {
  const searchParams = useSearchParams();
  const id = searchParams.get("id");

  if (!id) {
    return <p className="p-8">No project selected.</p>;
  }

  return <ProjectDetail projectId={id} />;
}

export default function ProjectViewPage() {
  return (
    <Suspense fallback={<p className="p-8">Loading project...</p>}>
      <ProjectView />
    </Suspense>
  );
}

"use client";

import { useQuery } from "@tanstack/react-query";
import {
  exportDocument,
  getProject,
  listDocuments,
  listSegments,
  ProgressEvent,
  subscribeToProgress,
  translateDocument,
} from "@/lib/api";
import { getProjectKey, setProjectKey } from "@/lib/auth";
import { GlossaryEditor } from "@/app/components/glossary-editor";
import { SegmentEditor } from "@/app/components/segment-editor";
import { UploadForm } from "@/app/components/upload-form";
import { Button } from "@transly/ui";
import { useEffect, useState } from "react";

interface ProjectDetailProps {
  projectId: string;
}

export function ProjectDetail({ projectId: id }: ProjectDetailProps) {
  const [selectedDocument, setSelectedDocument] = useState<string | null>(null);
  const [progress, setProgress] = useState<Record<string, ProgressEvent>>({});

  const { data: project, isLoading: projectLoading } = useQuery({
    queryKey: ["project", id],
    queryFn: async () => {
      const project = await getProject(id);
      if (project.api_key && !getProjectKey(project.id)) {
        setProjectKey(project.id, project.api_key);
      }
      return project;
    },
    enabled: !!id,
  });

  const { data: documents, isLoading: docsLoading, refetch: refetchDocs } = useQuery({
    queryKey: ["documents", id],
    queryFn: () => listDocuments(id),
    enabled: !!id,
  });

  const { data: segments, isLoading: segmentsLoading } = useQuery({
    queryKey: ["segments", selectedDocument],
    queryFn: () => listSegments(id, selectedDocument!),
    enabled: !!selectedDocument,
  });

  useEffect(() => {
    if (!selectedDocument) return;

    const unsubscribe = subscribeToProgress(id, selectedDocument, (event) => {
      setProgress((prev) => ({
        ...prev,
        [selectedDocument]: event,
      }));
      if (event.type === "status" && ["ready", "reviewing", "failed"].includes(event.status || "")) {
        refetchDocs();
      }
    });

    return unsubscribe;
  }, [id, selectedDocument, refetchDocs]);

  const handleTranslate = async (documentId: string) => {
    await translateDocument(id, documentId);
    refetchDocs();
  };

  const handleExport = async (documentId: string, filename: string) => {
    const blob = await exportDocument(id, documentId);
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `translated_${filename}`;
    a.click();
    window.URL.revokeObjectURL(url);
  };

  if (projectLoading) return <p className="p-8">Loading project...</p>;
  if (!project) return <p className="p-8">Project not found.</p>;

  return (
    <main className="min-h-screen p-8">
      <div className="mx-auto max-w-6xl">
        <header className="mb-8">
          <h1 className="text-3xl font-bold">{project.name}</h1>
          <p className="text-gray-600">
            {project.source_language} → {project.target_language} • {project.status}
          </p>
        </header>

        <div className="grid gap-8 lg:grid-cols-3">
          <div className="lg:col-span-1 space-y-6">
            <UploadForm projectId={id} />
            <GlossaryEditor projectId={id} />

            <section>
              <h2 className="mb-4 text-xl font-semibold">Documents</h2>
              {docsLoading ? (
                <p>Loading...</p>
              ) : !documents || documents.length === 0 ? (
                <p className="text-gray-500">No documents yet.</p>
              ) : (
                <ul className="divide-y rounded-lg border">
                  {documents.map((doc) => (
                    <li
                      key={doc.id}
                      className={`cursor-pointer p-4 hover:bg-gray-50 ${
                        selectedDocument === doc.id ? "bg-blue-50" : ""
                      }`}
                      onClick={() => setSelectedDocument(doc.id)}
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-medium truncate">{doc.filename}</span>
                        <span className="rounded-full bg-gray-100 px-2 py-1 text-xs">
                          {doc.status}
                        </span>
                      </div>
                      {progress[doc.id]?.type === "progress" && (
                        <div className="mt-2">
                          <div className="h-2 w-full rounded-full bg-gray-200">
                            <div
                              className="h-2 rounded-full bg-blue-600"
                              style={{
                                width: `${
                                  ((progress[doc.id].current || 0) /
                                    (progress[doc.id].total || 1)) *
                                  100
                                }%`,
                              }}
                            />
                          </div>
                          <p className="mt-1 text-xs text-gray-500">
                            {progress[doc.id].current} / {progress[doc.id].total}
                          </p>
                        </div>
                      )}
                      {(doc.status === "ready" || doc.status === "failed") && (
                        <Button
                          size="sm"
                          className="mt-2 w-full"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleTranslate(doc.id);
                          }}
                        >
                          Translate
                        </Button>
                      )}
                      {doc.status === "reviewing" && (
                        <Button
                          size="sm"
                          variant="secondary"
                          className="mt-2 w-full"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleExport(doc.id, doc.filename);
                          }}
                        >
                          Export DOCX
                        </Button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          <div className="lg:col-span-2">
            <h2 className="mb-4 text-xl font-semibold">Segments</h2>
            {!selectedDocument ? (
              <p className="text-gray-500">Select a document to view segments.</p>
            ) : segmentsLoading ? (
              <p>Loading segments...</p>
            ) : !segments || segments.length === 0 ? (
              <p className="text-gray-500">No segments found.</p>
            ) : (
              <div className="space-y-4">
                {segments.map((segment) => (
                  <SegmentEditor
                    key={segment.id}
                    projectId={id}
                    documentId={selectedDocument}
                    segment={segment}
                    sourceLanguage={project.source_language}
                    targetLanguage={project.target_language}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </main>
  );
}

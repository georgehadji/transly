"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { updateSegment, SegmentResponse } from "@/lib/api";
import { queryKeys } from "@/lib/queryKeys";
import { Button } from "@transly/ui";
import { RTL_LANGUAGES, type SupportedLanguage } from "@transly/shared";

interface SegmentEditorProps {
  projectId: string;
  documentId: string;
  segment: SegmentResponse;
  sourceLanguage?: SupportedLanguage;
  targetLanguage?: SupportedLanguage;
}

export function SegmentEditor({
  projectId,
  documentId,
  segment,
  sourceLanguage = "el",
  targetLanguage = "en",
}: SegmentEditorProps) {
  const [editText, setEditText] = useState(segment.target_text || "");
  const [isEditing, setIsEditing] = useState(false);
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: (data: { target_text?: string; status?: string }) =>
      updateSegment(projectId, documentId, segment.id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.segments(documentId) });
      setIsEditing(false);
    },
  });

  const handleSave = () => {
    mutation.mutate({ target_text: editText, status: "translated" });
  };

  const handleApprove = () => {
    mutation.mutate({ status: "approved" });
  };

  const handleReject = () => {
    mutation.mutate({ status: "rejected" });
  };

  const flags = segment.qa_flags?.flags || [];
  const sourceDir = RTL_LANGUAGES.includes(sourceLanguage) ? "rtl" : "ltr";
  const targetDir = RTL_LANGUAGES.includes(targetLanguage) ? "rtl" : "ltr";

  return (
    <div className="rounded-lg border p-4">
      <div className="mb-3">
        <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-gray-500">
          Source
        </p>
        <p className="text-gray-900" dir={sourceDir}>
          {segment.source_text}
        </p>
      </div>

      <div className="mb-3">
        <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-gray-500">
          Translation
        </p>
        {isEditing ? (
          <textarea
            value={editText}
            onChange={(e) => setEditText(e.target.value)}
            className="w-full rounded-md border p-2"
            rows={3}
            dir={targetDir}
          />
        ) : (
          <p
            className={`${
              segment.status === "approved"
                ? "text-green-700"
                : segment.status === "rejected"
                ? "text-red-700 line-through"
                : "text-gray-800"
            }`}
            dir={targetDir}
          >
            {segment.target_text || "Not translated yet"}
          </p>
        )}
        {segment.status === "failed" && (
          <span className="mt-1 inline-block rounded bg-red-100 px-2 py-1 text-xs text-red-800">
            Translation failed — will retry on next run
          </span>
        )}
      </div>

      {flags.length > 0 && (
        <div className="mb-3 space-y-1">
          {flags.map((flag, idx) => (
            <div
              key={idx}
              className={`rounded px-2 py-1 text-xs ${
                flag.severity === "error"
                  ? "bg-red-100 text-red-800"
                  : flag.severity === "warning"
                  ? "bg-yellow-100 text-yellow-800"
                  : "bg-blue-100 text-blue-800"
              }`}
            >
              <span className="font-semibold">{flag.agent}:</span> {flag.message}
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {isEditing ? (
          <>
            <Button size="sm" onClick={handleSave} disabled={mutation.isPending}>
              Save
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setEditText(segment.target_text || "");
                setIsEditing(false);
              }}
            >
              Cancel
            </Button>
          </>
        ) : (
          <Button
            size="sm"
            variant="secondary"
            onClick={() => setIsEditing(true)}
            disabled={segment.status === "approved"}
          >
            Edit
          </Button>
        )}
        <Button
          size="sm"
          onClick={handleApprove}
          disabled={segment.status === "approved" || mutation.isPending}
        >
          Approve
        </Button>
        <Button
          size="sm"
          variant="danger"
          onClick={handleReject}
          disabled={segment.status === "rejected" || mutation.isPending}
        >
          Reject
        </Button>
        {segment.model_used && (
          <span className="ml-auto text-xs text-gray-400">
            {segment.model_used}
          </span>
        )}
      </div>
    </div>
  );
}

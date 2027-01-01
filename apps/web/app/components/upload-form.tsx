"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { uploadDocument } from "@/lib/api";
import { queryKeys } from "@/lib/queryKeys";
import { Button } from "@transly/ui";

interface UploadFormProps {
  projectId: string;
}

export function UploadForm({ projectId }: UploadFormProps) {
  const [file, setFile] = useState<File | null>(null);
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: (f: File) => uploadDocument(projectId, f),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.documents(projectId) });
      setFile(null);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (file) mutation.mutate(file);
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4 rounded-lg border p-4">
      <h3 className="font-medium">Upload Document</h3>
      <input
        type="file"
        accept=".docx,.pdf"
        onChange={(e) => setFile(e.target.files?.[0] || null)}
        className="block w-full text-sm"
      />
      <Button type="submit" disabled={!file || mutation.isPending}>
        {mutation.isPending ? "Uploading..." : "Upload"}
      </Button>
      {mutation.isError && (
        <p className="text-sm text-red-600">Upload failed.</p>
      )}
      {mutation.isSuccess && (
        <p className="text-sm text-green-600">Upload started.</p>
      )}
    </form>
  );
}

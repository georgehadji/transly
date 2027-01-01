"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createGlossaryEntry,
  deleteGlossaryEntry,
  listGlossary,
} from "@/lib/api";
import { queryKeys } from "@/lib/queryKeys";
import type { GlossaryEntryCreate } from "@transly/shared";
import { Button } from "@transly/ui";

interface GlossaryEditorProps {
  projectId: string;
}

export function GlossaryEditor({ projectId }: GlossaryEditorProps) {
  const [sourceTerm, setSourceTerm] = useState("");
  const [targetTerm, setTargetTerm] = useState("");
  const [context, setContext] = useState("");
  const queryClient = useQueryClient();

  const { data: entries, isLoading } = useQuery({
    queryKey: queryKeys.glossary(projectId),
    queryFn: () => listGlossary(projectId),
    enabled: !!projectId,
  });

  const createMutation = useMutation({
    mutationFn: (data: GlossaryEntryCreate) =>
      createGlossaryEntry(projectId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.glossary(projectId) });
      setSourceTerm("");
      setTargetTerm("");
      setContext("");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (entryId: string) => deleteGlossaryEntry(projectId, entryId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.glossary(projectId) });
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!sourceTerm.trim() || !targetTerm.trim()) return;
    createMutation.mutate({
      source_term: sourceTerm,
      target_term: targetTerm,
      context: context || undefined,
    });
  };

  return (
    <div className="rounded-lg border p-4">
      <h3 className="mb-4 font-medium">Glossary</h3>

      <form onSubmit={handleSubmit} className="mb-4 space-y-3">
        <div className="grid grid-cols-2 gap-2">
          <input
            type="text"
            placeholder="Source term"
            value={sourceTerm}
            onChange={(e) => setSourceTerm(e.target.value)}
            className="rounded-md border px-3 py-2 text-sm"
          />
          <input
            type="text"
            placeholder="Target term"
            value={targetTerm}
            onChange={(e) => setTargetTerm(e.target.value)}
            className="rounded-md border px-3 py-2 text-sm"
          />
        </div>
        <input
          type="text"
          placeholder="Context (optional)"
          value={context}
          onChange={(e) => setContext(e.target.value)}
          className="w-full rounded-md border px-3 py-2 text-sm"
        />
        <Button
          type="submit"
          size="sm"
          disabled={createMutation.isPending || !sourceTerm || !targetTerm}
        >
          Add Term
        </Button>
      </form>

      {isLoading ? (
        <p className="text-sm text-gray-500">Loading...</p>
      ) : !entries || entries.length === 0 ? (
        <p className="text-sm text-gray-500">No glossary entries yet.</p>
      ) : (
        <ul className="divide-y">
          {entries.map((entry) => (
            <li key={entry.id} className="flex items-center justify-between py-2">
              <div>
                <span className="font-medium">{entry.source_term}</span>
                <span className="mx-2 text-gray-400">→</span>
                <span>{entry.target_term}</span>
                {entry.context && (
                  <p className="text-xs text-gray-500">{entry.context}</p>
                )}
              </div>
              <button
                onClick={() => deleteMutation.mutate(entry.id)}
                className="text-sm text-red-600 hover:text-red-800"
                disabled={deleteMutation.isPending}
              >
                Delete
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

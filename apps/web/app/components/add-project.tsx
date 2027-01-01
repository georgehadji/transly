"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ensureProjectKeyCached } from "@/lib/projectKeyBootstrap";
import { queryKeys } from "@/lib/queryKeys";
import { Button } from "@transly/ui";

const PROJECT_ID = /[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/i;

export function AddProject() {
  const [value, setValue] = useState("");
  const queryClient = useQueryClient();
  const projectId = value.match(PROJECT_ID)?.[0].toLowerCase();

  const mutation = useMutation({
    mutationFn: ensureProjectKeyCached,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.projects });
      setValue("");
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (projectId) mutation.mutate(projectId);
  };

  return (
    <form onSubmit={handleSubmit} className="mt-6 space-y-2">
      <label htmlFor="add-project" className="block text-sm text-gray-600">
        Projects are remembered per browser. To add one created elsewhere, paste
        its link or ID.
      </label>
      <div className="flex gap-3">
        <input
          id="add-project"
          type="text"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          className="w-full rounded-md border px-3 py-2 text-sm"
        />
        <Button type="submit" disabled={!projectId || mutation.isPending}>
          Add
        </Button>
      </div>
      {mutation.isError && (
        <p role="alert" className="text-sm text-red-600">
          Could not add this project. Check the link or ID.
        </p>
      )}
    </form>
  );
}

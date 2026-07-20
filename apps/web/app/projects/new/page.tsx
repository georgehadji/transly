"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation } from "@tanstack/react-query";
import { createProject } from "@/lib/api";
import { setProjectKey } from "@/lib/auth";
import { Button } from "@transly/ui";
import {
  LANGUAGE_LABELS,
  SUPPORTED_LANGUAGES,
  type SupportedLanguage,
} from "@transly/shared";

export default function NewProjectPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sourceLanguage, setSourceLanguage] =
    useState<SupportedLanguage>("el");
  const [targetLanguage, setTargetLanguage] =
    useState<SupportedLanguage>("en");

  const mutation = useMutation({
    mutationFn: createProject,
    onSuccess: (project) => {
      if (project.api_key) {
        setProjectKey(project.id, project.api_key);
      }
      router.push(`/projects/view?id=${project.id}`);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    mutation.mutate({
      name,
      description,
      source_language: sourceLanguage,
      target_language: targetLanguage,
    });
  };

  const languageOptions = SUPPORTED_LANGUAGES.map((code) => ({
    value: code,
    label: LANGUAGE_LABELS[code],
  }));

  return (
    <main className="min-h-screen p-8">
      <div className="mx-auto max-w-2xl">
        <h1 className="mb-6 text-2xl font-bold">New Project</h1>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="mb-1 block text-sm font-medium">Name</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full rounded-md border px-3 py-2"
              required
            />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium">
              Description
            </label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-md border px-3 py-2"
              rows={4}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-sm font-medium">
                Source language
              </label>
              <select
                value={sourceLanguage}
                onChange={(e) =>
                  setSourceLanguage(e.target.value as SupportedLanguage)
                }
                className="w-full rounded-md border px-3 py-2"
              >
                {languageOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium">
                Target language
              </label>
              <select
                value={targetLanguage}
                onChange={(e) =>
                  setTargetLanguage(e.target.value as SupportedLanguage)
                }
                className="w-full rounded-md border px-3 py-2"
              >
                {languageOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
          {sourceLanguage === targetLanguage && (
            <p className="text-sm text-red-600">
              Source and target languages must be different.
            </p>
          )}
          <Button
            type="submit"
            disabled={mutation.isPending || sourceLanguage === targetLanguage}
          >
            {mutation.isPending ? "Creating..." : "Create Project"}
          </Button>
        </form>
      </div>
    </main>
  );
}

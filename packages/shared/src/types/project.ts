import { z } from "zod";

// Keep in step with SUPPORTED_LANGUAGES in services/shared/constants.py.
// "zh" is Simplified Chinese; Traditional would be a separate code, never a
// display toggle on this one.
export const SUPPORTED_LANGUAGES = [
  "el",
  "en",
  "sv",
  "ar",
  "ko",
  "zh",
  "ro",
  "fr",
  "mi",
  "es",
  // Added from the Hy-MT2 (Tencent) 33-language coverage list, routed
  // through OpenRouter rather than DeepL - see DEEPL_SUPPORTED in
  // services/shared/constants.py.
  "ja",
  "de",
  "it",
  "pt",
  "ru",
  "tr",
  "th",
  "vi",
  "hi",
  "pl",
  "cs",
  "nl",
  "uk",
  "he",
  "fa",
  "ur",
] as const;

export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number];

export const LANGUAGE_LABELS: Record<SupportedLanguage, string> = {
  el: "Greek (Ελληνικά)",
  en: "English",
  sv: "Swedish (Svenska)",
  ar: "Arabic (العربية)",
  ko: "Korean (한국어)",
  zh: "Simplified Chinese (简体中文)",
  ro: "Romanian (Română)",
  fr: "French (Français)",
  mi: "Māori (Te Reo Māori)",
  es: "Spanish (Español)",
  ja: "Japanese (日本語)",
  de: "German (Deutsch)",
  it: "Italian (Italiano)",
  pt: "Portuguese (Português)",
  ru: "Russian (Русский)",
  tr: "Turkish (Türkçe)",
  th: "Thai (ไทย)",
  vi: "Vietnamese (Tiếng Việt)",
  hi: "Hindi (हिन्दी)",
  pl: "Polish (Polski)",
  cs: "Czech (Čeština)",
  nl: "Dutch (Nederlands)",
  uk: "Ukrainian (Українська)",
  he: "Hebrew (עברית)",
  fa: "Persian (فارسی)",
  ur: "Urdu (اردو)",
};

export const RTL_LANGUAGES: readonly string[] = ["ar", "he", "fa", "ur"];

export const projectStatusSchema = z.enum([
  "draft",
  "active",
  "completed",
  "archived",
]);

export const documentStatusSchema = z.enum([
  "pending",
  "parsing",
  "ready",
  "translating",
  "reviewing",
  "completed",
  "failed",
]);

export const segmentStatusSchema = z.enum([
  "pending",
  "translated",
  "qa_flagged",
  "approved",
  "rejected",
  "locked",
  "failed",
]);

export const glossaryEntryCreateSchema = z.object({
  source_term: z.string().min(1),
  target_term: z.string().min(1),
  context: z.string().optional(),
  domain: z.string().optional(),
});

export const glossaryEntryResponseSchema = glossaryEntryCreateSchema.extend({
  id: z.string().uuid(),
  project_id: z.string().uuid(),
  created_at: z.string().datetime(),
});

// Base object kept separate so response schemas can `.extend()` it. Calling
// `.refine()` produces a ZodEffects, which no longer exposes `.extend()`.
const projectFieldsSchema = z.object({
  name: z.string().min(1).max(255),
  description: z.string().optional(),
  source_language: z.enum(SUPPORTED_LANGUAGES).default("el"),
  target_language: z.enum(SUPPORTED_LANGUAGES).default("en"),
});

const hasDistinctLanguages = (data: {
  source_language: string;
  target_language: string;
}) => data.source_language !== data.target_language;

const distinctLanguagesError = {
  message: "Source and target languages must be different",
  path: ["target_language"],
};

export const projectCreateSchema = projectFieldsSchema.refine(
  hasDistinctLanguages,
  distinctLanguagesError
);

export const projectResponseSchema = projectFieldsSchema
  .extend({
    id: z.string().uuid(),
    status: projectStatusSchema,
    created_at: z.string().datetime(),
    updated_at: z.string().datetime(),
    api_key: z.string().optional(),
  })
  .refine(hasDistinctLanguages, distinctLanguagesError);

export type ProjectStatus = z.infer<typeof projectStatusSchema>;
export type DocumentStatus = z.infer<typeof documentStatusSchema>;
export type SegmentStatus = z.infer<typeof segmentStatusSchema>;
export type GlossaryEntryCreate = z.infer<typeof glossaryEntryCreateSchema>;
export type GlossaryEntryResponse = z.infer<typeof glossaryEntryResponseSchema>;
export type ProjectCreate = z.infer<typeof projectCreateSchema>;
export type ProjectResponse = z.infer<typeof projectResponseSchema>;

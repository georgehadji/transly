// DO NOT EDIT. Generated from services/shared/constants.py by
// python -m services.shared.generate_language_ts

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
  "ur"
] as const;

export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number];

export const LANGUAGE_LABELS: Record<SupportedLanguage, string> = {
  "el": "Greek (Ελληνικά)",
  "en": "English",
  "sv": "Swedish (Svenska)",
  "ar": "Arabic (العربية)",
  "ko": "Korean (한국어)",
  "zh": "Simplified Chinese (简体中文)",
  "ro": "Romanian (Română)",
  "fr": "French (Français)",
  "mi": "Māori (Te Reo Māori)",
  "es": "Spanish (Español)",
  "ja": "Japanese (日本語)",
  "de": "German (Deutsch)",
  "it": "Italian (Italiano)",
  "pt": "Portuguese (Português)",
  "ru": "Russian (Русский)",
  "tr": "Turkish (Türkçe)",
  "th": "Thai (ไทย)",
  "vi": "Vietnamese (Tiếng Việt)",
  "hi": "Hindi (हिन्दी)",
  "pl": "Polish (Polski)",
  "cs": "Czech (Čeština)",
  "nl": "Dutch (Nederlands)",
  "uk": "Ukrainian (Українська)",
  "he": "Hebrew (עברית)",
  "fa": "Persian (فارسی)",
  "ur": "Urdu (اردو)"
};

export const RTL_LANGUAGES: readonly SupportedLanguage[] = [
  "ar",
  "fa",
  "he",
  "ur"
];

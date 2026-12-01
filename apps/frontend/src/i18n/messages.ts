/**
 * The words the app shows, per language (decision D8: a small dictionary, English and Hindi, English as the fallback, no
 * localisation framework). A key is the English message's name, not its text, so the English can be reworded without breaking
 * the other languages. `{name}` marks a value filled in by `t(key, { name })`.
 *
 * To add a string: add the key to `en`, then to every other language in the same change (the test in tests/i18n.test.tsx fails
 * if a language lacks a key or uses other placeholders). A language missing a key at runtime falls back to English, so a late
 * translation never shows a blank. The Hindi was written for this scaffold and needs a native speaker's review before release.
 * Strings that are not here are not translated yet: the scaffold covers the sign-in screen and the language switcher; the
 * rest of the app follows module by module. The skip link of the shell lives in packages/ui-kit, which belongs to the platform
 * team, so it is not translated here.
 */
export const en = {
  "auth.footnote": "Each organisation sees only its own data.",
  "auth.signIn": "Sign in",
  "auth.signingIn": "Signing in…",
  "auth.email": "Email",
  "auth.password": "Password",
  "auth.organisation": "Organisation short name",
  "auth.organisationHint": "(only if your email is in more than one)",
  "auth.newHere": "New here?",
  "auth.register": "Register your organisation",
  "auth.pendingApproval":
    "Your organisation's academic package is waiting for platform approval. Try again once you receive the approval email.",
  "locale.label": "Language",
} as const;

export type MessageKey = keyof typeof en;

export const hi: Record<MessageKey, string> = {
  "auth.footnote": "हर संगठन केवल अपना ही डेटा देखता है।",
  "auth.signIn": "साइन इन करें",
  "auth.signingIn": "साइन इन हो रहा है…",
  "auth.email": "ईमेल",
  "auth.password": "पासवर्ड",
  "auth.organisation": "संगठन का संक्षिप्त नाम",
  "auth.organisationHint": "(केवल तब, जब आपका ईमेल एक से अधिक संगठनों में हो)",
  "auth.newHere": "नए हैं?",
  "auth.register": "अपना संगठन पंजीकृत करें",
  "auth.pendingApproval":
    "आपके संगठन का शैक्षणिक पैकेज प्लेटफ़ॉर्म की मंज़ूरी की प्रतीक्षा में है। मंज़ूरी का ईमेल मिलने पर दोबारा प्रयास करें।",
  "locale.label": "भाषा",
};

export const LOCALES = ["en", "hi"] as const;
export type Locale = (typeof LOCALES)[number];

/** Each language's name in that language, for the switcher. */
export const LOCALE_NAMES: Record<Locale, string> = { en: "English", hi: "हिन्दी" };

export const dictionaries: Record<Locale, Partial<Record<MessageKey, string>>> = { en, hi };

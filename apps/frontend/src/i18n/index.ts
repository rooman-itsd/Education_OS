import { useSyncExternalStore } from "react";
import { dictionaries, en, LOCALES, type Locale, type MessageKey } from "./messages";

export { LOCALE_NAMES, LOCALES, type Locale, type MessageKey } from "./messages";

const STORAGE_KEY = "eos.locale";
const DEFAULT: Locale = "en";

const isLocale = (value: unknown): value is Locale => typeof value === "string" && (LOCALES as readonly string[]).includes(value);

function stored(): Locale | null {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    return isLocale(value) ? value : null;
  } catch {
    return null; // storage can be blocked; the language then lasts until the page closes
  }
}

/** The language the browser asks for, when the user has not chosen one: the first of its languages the app has. */
export function preferredLocale(languages: readonly string[] = typeof navigator === "undefined" ? [] : navigator.languages ?? []): Locale {
  for (const tag of languages) {
    const base = tag.toLowerCase().split("-")[0];
    if (isLocale(base)) return base;
  }
  return DEFAULT;
}

let current: Locale = stored() ?? preferredLocale();
const listeners = new Set<() => void>();

function applyToDocument(locale: Locale) {
  if (typeof document !== "undefined") document.documentElement.lang = locale; // screen readers pick the voice from it
}
applyToDocument(current);

export function getLocale(): Locale {
  return current;
}

/** Changes the language, remembers the choice and tells every component that shows words. */
export function setLocale(locale: Locale): void {
  if (!isLocale(locale) || locale === current) return;
  current = locale;
  try {
    localStorage.setItem(STORAGE_KEY, locale);
  } catch {
    /* the choice is not remembered; it still applies now */
  }
  applyToDocument(locale);
  listeners.forEach((l) => l());
}

/** A message in `locale`, in English when that language lacks it; `{name}` is replaced from `values`, and left as written when no value is given. */
export function translate(locale: Locale, key: MessageKey, values?: Record<string, string | number>): string {
  const text = dictionaries[locale][key] ?? en[key];
  return values ? text.replace(/\{(\w+)\}/g, (whole, name: string) => (name in values ? String(values[name]) : whole)) : text;
}

/** `t(key)` in the current language; the component renders again when the language changes. */
export function useT(): (key: MessageKey, values?: Record<string, string | number>) => string {
  const locale = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getLocale,
    () => DEFAULT,
  );
  return (key, values) => translate(locale, key, values);
}

export function useLocale(): Locale {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getLocale,
    () => DEFAULT,
  );
}

/** For tests: forget the choice and go back to the browser's language. */
export function resetLocale(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* nothing to forget */
  }
  current = preferredLocale();
  applyToDocument(current);
  listeners.forEach((l) => l());
}

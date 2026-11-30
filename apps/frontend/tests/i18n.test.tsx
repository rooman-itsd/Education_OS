import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Login } from "../src/auth/Login";
import { getLocale, preferredLocale, resetLocale, setLocale, translate } from "../src/i18n";
import { LocaleSwitcher } from "../src/i18n/LocaleSwitcher";
import { dictionaries, en, hi, LOCALES, type MessageKey } from "../src/i18n/messages";

beforeEach(() => {
  localStorage.clear();
  resetLocale();
  setLocale("en");
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("the dictionaries", () => {
  it("give every language every key of English, and no key English lacks", () => {
    for (const locale of LOCALES) {
      expect(Object.keys(dictionaries[locale]).sort(), locale).toEqual(Object.keys(en).sort());
    }
  });

  it("use the same placeholders in every language and leave no message empty", () => {
    for (const key of Object.keys(en) as MessageKey[]) {
      for (const locale of LOCALES) {
        const text = dictionaries[locale][key]!;
        expect(text.trim(), `${locale}.${key}`).not.toBe("");
        expect(placeholders(text), `${locale}.${key}`).toEqual(placeholders(en[key]));
      }
    }
  });

  it("have Hindi that differs from English for every key (a copied English line is an untranslated one)", () => {
    for (const key of Object.keys(en) as MessageKey[]) expect(hi[key], key).not.toBe(en[key]);
  });
});

describe("translate", () => {
  it("returns the message in the language asked for", () => {
    expect(translate("en", "auth.signIn")).toBe("Sign in");
    expect(translate("hi", "auth.signIn")).toBe(hi["auth.signIn"]);
  });

  it("falls back to English when a language lacks the key", () => {
    const original = dictionaries.hi["auth.email"];
    delete dictionaries.hi["auth.email"];
    try {
      expect(translate("hi", "auth.email")).toBe("Email");
    } finally {
      dictionaries.hi["auth.email"] = original;
    }
  });

  it("fills {placeholders} and leaves one without a value as written", () => {
    const table = dictionaries.en as Record<string, string>;
    const original = table["auth.signIn"]!;
    table["auth.signIn"] = "Hello {name}, {count} new";
    try {
      expect(translate("en", "auth.signIn", { name: "Asha", count: 3 })).toBe("Hello Asha, 3 new");
      expect(translate("en", "auth.signIn", { name: "Asha" })).toBe("Hello Asha, {count} new");
    } finally {
      table["auth.signIn"] = original;
    }
  });
});

describe("the language in use", () => {
  it("is the first language of the browser the app has, else English", () => {
    expect(preferredLocale(["fr-FR", "hi-IN", "en"])).toBe("hi");
    expect(preferredLocale(["EN-gb"])).toBe("en");
    expect(preferredLocale(["fr", "ta"])).toBe("en");
    expect(preferredLocale([])).toBe("en");
  });

  it("is remembered, and sets the page language for screen readers", () => {
    setLocale("hi");
    expect(getLocale()).toBe("hi");
    expect(localStorage.getItem("eos.locale")).toBe("hi");
    expect(document.documentElement.lang).toBe("hi");
    setLocale("en");
    expect(document.documentElement.lang).toBe("en");
  });

  it("ignores a language the app does not have", () => {
    setLocale("fr" as never);
    expect(getLocale()).toBe("en");
  });

  it("still works when storage is blocked", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(() => setLocale("hi")).not.toThrow();
    expect(getLocale()).toBe("hi");
  });
});

describe("the sign-in screen", () => {
  it("is in English by default and keeps the labels the journeys look for", () => {
    render(<Login onDone={() => {}} />);
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
    expect(screen.getByLabelText("Email", { exact: true })).toBeTruthy();
    expect(screen.getByLabelText("Password", { exact: true })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeTruthy();
  });

  it("changes language from the labelled switcher and back", () => {
    render(<Login onDone={() => {}} />);
    const select = screen.getByLabelText("Language") as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => [o.value, o.textContent, o.lang])).toEqual([
      ["en", "English", "en"],
      ["hi", "हिन्दी", "hi"],
    ]);
    fireEvent.change(select, { target: { value: "hi" } });
    expect(screen.getByRole("heading", { name: hi["auth.signIn"] })).toBeTruthy();
    expect(screen.getByLabelText(hi["auth.email"], { exact: true })).toBeTruthy();
    expect(screen.getByLabelText(hi["locale.label"])).toBeTruthy();
    expect(document.documentElement.lang).toBe("hi");
    fireEvent.change(screen.getByLabelText(hi["locale.label"]), { target: { value: "en" } });
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
  });

  it("opens in the language the user chose before", () => {
    setLocale("hi");
    render(<Login onDone={() => {}} />);
    expect(screen.getByRole("heading", { name: hi["auth.signIn"] })).toBeTruthy();
  });
});

describe("LocaleSwitcher alone", () => {
  it("shows the current language selected", () => {
    setLocale("hi");
    render(<LocaleSwitcher />);
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe("hi");
  });
});

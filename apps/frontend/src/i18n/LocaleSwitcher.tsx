import { useId } from "react";
import { LOCALE_NAMES, LOCALES, setLocale, useLocale, useT, type Locale } from "./index";

/**
 * A labelled choice of language. A native select, so it works with the keyboard and screen readers as it is. The label is tied
 * to the select by id rather than wrapping it: a wrapping label would also read out the options as part of the name.
 */
export function LocaleSwitcher() {
  const t = useT();
  const locale = useLocale();
  const id = useId();
  return (
    <div className="eos-field eos-locale">
      <label htmlFor={id}>{t("locale.label")}</label>
      <select id={id} className="eos-input" value={locale} onChange={(e) => setLocale(e.target.value as Locale)}>
        {LOCALES.map((l) => (
          // Each name is in its own language, so it is read as that language.
          <option key={l} value={l} lang={l}>
            {LOCALE_NAMES[l]}
          </option>
        ))}
      </select>
    </div>
  );
}

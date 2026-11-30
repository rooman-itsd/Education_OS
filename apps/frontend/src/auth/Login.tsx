import { useState, type FormEvent } from "react";
import { Button } from "@eos/ui-kit";
import { ApiError } from "../api/client";
import { useT } from "../i18n";
import { LocaleSwitcher } from "../i18n/LocaleSwitcher";
import { AuthLayout } from "./AuthLayout";
import { login } from "./session";

// onSignUp is kept for callers; the registration link now opens the public site's page (/#/register).
export function Login({ slug, onDone }: { slug?: string; onDone: () => void; onSignUp?: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const t = useT();
  const [org, setOrg] = useState(slug ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password, org || undefined);
      onDone();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : String(err);
      setError(msg.includes("pending_approval") ? t("auth.pendingApproval") : msg);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout footnote={t("auth.footnote")}>
      <form className="eos-auth__card" onSubmit={submit}>
        <h1>{t("auth.signIn")}</h1>
        <label className="eos-field">
          {t("auth.email")}
          <input className="eos-input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus autoComplete="email" />
        </label>
        <label className="eos-field">
          {t("auth.password")}
          <input className="eos-input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
        </label>
        <label className="eos-field">
          {t("auth.organisation")} <span className="eos-field__hint">{t("auth.organisationHint")}</span>
          <input className="eos-input" value={org} onChange={(e) => setOrg(e.target.value)} />
        </label>
        {error && <p className="eos-form-error" role="alert">{error}</p>}
        <Button variant="primary" type="submit" disabled={busy}>{busy ? t("auth.signingIn") : t("auth.signIn")}</Button>
        <p className="eos-auth__footnote">
          {t("auth.newHere")} <a href="/#/register">{t("auth.register")}</a>
        </p>
        <LocaleSwitcher />
      </form>
    </AuthLayout>
  );
}

import { useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthProvider";

export function LoginPage() {
  const { session, signIn } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (session) return <Navigate to={(location.state as { from?: string } | null)?.from ?? "/"} replace />;
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null); setBusy(true);
    try { await signIn(email, password); navigate("/", { replace: true }); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to sign in."); }
    finally { setBusy(false); }
  }
  return (
    <main className="page-shell flex min-h-screen items-center justify-center px-4 py-10">
      <section aria-labelledby="login-title" className="panel w-full max-w-md p-6 sm:p-8">
        <div className="mb-8">
          <div className="mb-5 flex items-center gap-2" aria-label="ProofPatch">
            <span
              aria-hidden="true"
              className="grid size-10 place-items-center rounded-xl text-lg font-extrabold"
              style={{ background: "var(--emerald-soft)", color: "var(--emerald)" }}
            >
              ⌁
            </span>
            <span className="brand-name text-base">ProofPatch</span>
          </div>
          <p className="page-eyebrow">Private workspace</p>
          <h1 className="page-title" id="login-title">Sign in to ProofPatch</h1>
          <p className="page-description">Use the configured owner credentials to access investigations.</p>
        </div>
        <form className="space-y-5" onSubmit={submit}>
          <div>
            <label className="field-label block" htmlFor="email">Email address</label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              aria-invalid={error ? "true" : undefined}
              className="text-input mt-2 h-12 w-full px-4"
            />
          </div>
          <div>
            <label className="field-label block" htmlFor="password">Password</label>
            <div className="password-field mt-2">
              <input
                id="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                aria-invalid={error ? "true" : undefined}
                className="text-input h-12 w-full px-4 pr-12"
              />
              <button
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                className="password-visibility-toggle"
                onClick={() => setShowPassword((visible) => !visible)}
                type="button"
              >
                {showPassword ? (
                  <svg aria-hidden="true" fill="none" height="20" viewBox="0 0 24 24" width="20">
                    <path d="m3 3 18 18M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 4.2A10.7 10.7 0 0 1 12 4c5 0 8.5 4 9.8 8a12.8 12.8 0 0 1-3.1 4.9M6.2 6.2A12.8 12.8 0 0 0 2.2 12c1.3 4 4.8 8 9.8 8 1.2 0 2.3-.2 3.3-.6" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" />
                  </svg>
                ) : (
                  <svg aria-hidden="true" fill="none" height="20" viewBox="0 0 24 24" width="20">
                    <path d="M2.2 12S5.7 4 12 4s9.8 8 9.8 8-3.5 8-9.8 8-9.8-8-9.8-8Z" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" />
                    <circle cx="12" cy="12" r="2.5" stroke="currentColor" strokeWidth="1.8" />
                  </svg>
                )}
              </button>
            </div>
          </div>
          {error && <p role="alert" className="alert-error px-3 py-2">{error}</p>}
          <button className="primary-button h-12 w-full px-4" type="submit" disabled={busy} aria-busy={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}

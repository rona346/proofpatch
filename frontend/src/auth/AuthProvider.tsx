import { createContext, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { getSession, login, logout, unauthorizedEvent } from "../lib/auth";
import type { Session } from "../lib/auth";

type AuthContextValue = {
  session: Session | null;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
};
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const onUnauthorized = () => setSession(null);
    window.addEventListener(unauthorizedEvent, onUnauthorized);
    getSession().then(setSession).catch(() => setSession(null)).finally(() => setLoading(false));
    return () => window.removeEventListener(unauthorizedEvent, onUnauthorized);
  }, []);
  const value = useMemo<AuthContextValue>(() => ({
    session,
    loading,
    signIn: async (email, password) => setSession(await login(email, password)),
    signOut: async () => { await logout(); setSession(null); },
  }), [loading, session]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}

import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import type { ReactNode } from "react";

import { AppShell } from "./components/AppShell";
import { InvestigationDetailPage } from "./pages/InvestigationDetailPage";
import { InvestigationHistoryPage } from "./pages/InvestigationHistoryPage";
import { InvestigationIntakePage } from "./pages/InvestigationIntakePage";
import { PlaceholderPage } from "./pages/PlaceholderPage";
import { LoginPage } from "./pages/LoginPage";
import { AuthProvider, useAuth } from "./auth/AuthProvider";

function Protected({ children }: { children: ReactNode }) {
  const { session, loading } = useAuth();
  const location = useLocation();
  if (loading) return <main className="page-shell" role="status">Loading session…</main>;
  if (!session) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

export function App() {
  return <AuthProvider><Routes>
    <Route path="/login" element={<LoginPage />} />
    <Route path="*" element={<Protected><AppShell><Routes>
      <Route path="/" element={<InvestigationIntakePage />} />
      <Route path="/investigations" element={<InvestigationHistoryPage />} />
      <Route path="/investigations/:investigationId" element={<InvestigationDetailPage />} />
      <Route path="/settings" element={<PlaceholderPage title="Settings" description="Application settings will be introduced as the foundation grows." />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes></AppShell></Protected>} />
  </Routes></AuthProvider>;
}

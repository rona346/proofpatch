import { Navigate, Route, Routes } from "react-router-dom";

import { AppShell } from "./components/AppShell";
import { InvestigationDetailPage } from "./pages/InvestigationDetailPage";
import { InvestigationHistoryPage } from "./pages/InvestigationHistoryPage";
import { InvestigationIntakePage } from "./pages/InvestigationIntakePage";
import { PlaceholderPage } from "./pages/PlaceholderPage";

export function App() {
  return (
    <AppShell>
      <Routes>
        <Route path="/" element={<InvestigationIntakePage />} />
        <Route path="/investigations" element={<InvestigationHistoryPage />} />
        <Route path="/investigations/:investigationId" element={<InvestigationDetailPage />} />
        <Route
          path="/settings"
          element={<PlaceholderPage title="Settings" description="Application settings will be introduced as the foundation grows." />}
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppShell>
  );
}

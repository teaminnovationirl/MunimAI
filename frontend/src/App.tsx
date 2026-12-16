import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./app/AuthContext";
import { Layout } from "./app/Layout";
import { ApprovalsPage } from "./features/approvals/ApprovalsPage";
import { LoginPage } from "./features/auth/LoginPage";
import { ClientWorkspacePage } from "./features/clients/ClientWorkspacePage";
import { ClientsOverviewPage } from "./features/clients/ClientsOverviewPage";
import { DemoPanelPage } from "./features/demo/DemoPanelPage";
import { JudgeLandingPage } from "./features/judge/JudgeLandingPage";
import { RulesAdminPage } from "./features/rules/RulesAdminPage";
import { SimulatorPage } from "./features/simulator/SimulatorPage";

function Protected({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) {
    return <div className="p-8 text-center text-sm text-[#5B6470]">Loading workspace...</div>;
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
}

export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/" element={<JudgeLandingPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route
          path="/app"
          element={
            <Protected>
              <Layout />
            </Protected>
          }
        >
          <Route index element={<ClientsOverviewPage />} />
          <Route path="clients/:businessId/:tab" element={<ClientWorkspacePage />} />
          <Route path="approvals" element={<ApprovalsPage />} />
          <Route path="simulator" element={<SimulatorPage />} />
          <Route path="demo" element={<DemoPanelPage />} />
          <Route path="rules-admin" element={<RulesAdminPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AuthProvider>
  );
}

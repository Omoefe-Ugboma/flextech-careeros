import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";

import AppShell from "./components/layout/AppShell";
import RoleGate from "./components/layout/RoleGate";
import { PageSkeleton } from "./components/ui/primitives";
import { useAuth } from "./context/useAuth";
import { showDemoBanner, usePublicConfig } from "./lib/publicConfig";
import { loginPathFor } from "./lib/redirect";
import { canManageTeam, isEmployerUser } from "./lib/roles";
import DashboardPage from "./pages/DashboardPage";
import ForgotPasswordPage from "./pages/ForgotPasswordPage";
import PrivacyNoticePage from "./pages/PrivacyNoticePage";
import SecondFactorPage from "./pages/SecondFactorPage";
import LoginPage from "./pages/LoginPage";
import RegisterPage from "./pages/RegisterPage";
import CandidateRegisterPage from "./pages/CandidateRegisterPage";
import OrganisationRegisterPage from "./pages/OrganisationRegisterPage";
import InvitationAcceptPage from "./pages/InvitationAcceptPage";
import ResetPasswordPage from "./pages/ResetPasswordPage";
import VerifyEmailPage from "./pages/VerifyEmailPage";

// Signed-in pages other than the dashboard load when first opened.
const AnalyticsPage = lazy(() => import("./pages/AnalyticsPage"));
const ApplicationDetailPage = lazy(() => import("./pages/ApplicationDetailPage"));
const ApplicationsPage = lazy(() => import("./pages/ApplicationsPage"));
const CVPage = lazy(() => import("./pages/CVPage"));
const EmployerJobsPage = lazy(() => import("./pages/EmployerJobsPage"));
const InterviewDetailPage = lazy(() => import("./pages/InterviewDetailPage"));
const InterviewsPage = lazy(() => import("./pages/InterviewsPage"));
const JobDetailPage = lazy(() => import("./pages/JobDetailPage"));
const AssistantPage = lazy(() => import("./pages/AssistantPage"));
const JobsPage = lazy(() => import("./pages/JobsPage"));
const NotificationsPage = lazy(() => import("./pages/NotificationsPage"));
const ProfilePage = lazy(() => import("./pages/ProfilePage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));
const SkillGapPage = lazy(() => import("./pages/SkillGapPage"));
const TeamPage = lazy(() => import("./pages/TeamPage"));
const OrganisationProfilePage = lazy(() => import("./pages/OrganisationProfilePage"));
const EmployerApplicationsPage = lazy(() => import("./pages/EmployerApplicationsPage"));
const EmployerCandidatesPage = lazy(() => import("./pages/EmployerCandidatesPage"));
const SharingPage = lazy(() => import("./pages/SharingPage"));
const AdminOverviewPage = lazy(() => import("./pages/admin/AdminOverviewPage"));
const AdminOrganisationsPage = lazy(() => import("./pages/admin/AdminOrganisationsPage"));
const AdminUsersPage = lazy(() => import("./pages/admin/AdminUsersPage"));
const AdminAuditPage = lazy(() => import("./pages/admin/AdminAuditPage"));

// Signed-in pages share the application shell. Signed out: go to the
// login page and come back here afterwards.
function ProtectedLayout() {
  const { user, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="content">
        <PageSkeleton />
      </div>
    );
  }

  if (!user) {
    return <Navigate to={loginPathFor(location)} replace />;
  }

  // The server refuses the rest until these are done.
  if (user.second_factor_due) return <SecondFactorPage />;
  if (user.privacy_notice_due) return <PrivacyNoticePage />;

  return (
    <AppShell>
      <Suspense fallback={<PageSkeleton />}>
        <Outlet />
      </Suspense>
    </AppShell>
  );
}

// The synthetic-data banner (Phase 3 release controls). Shown unless the
// BACKEND reports data_mode === "live" (GET /api/v1/config): while that is
// loading, if it fails, and whenever the build sets VITE_DEMO_MODE=true.
// In live mode the owner's privacy notice is linked instead.
function DemoBanner() {
  const config = usePublicConfig();
  if (showDemoBanner(config, import.meta.env.VITE_DEMO_MODE)) {
    return (
      <div className="demo-banner" role="note">
        <strong>Free to explore.</strong> CareerOS is a demonstration with fictional people, jobs and CVs. Please don't
        enter a real CV or personal details.
      </div>
    );
  }
  // Here data_mode === "live" (showDemoBanner is false only then).
  const notice = config.status === "loaded" ? config.config.privacy_notice : null;
  return notice ? (
    <div className="privacy-banner" role="note">
      CareerOS processes the personal data you provide as described in our{" "}
      <a href={notice.url} target="_blank" rel="noreferrer">
        privacy notice
      </a>{" "}
      (version {notice.version}).
    </div>
  ) : null;
}

export default function App() {
  return (
    <BrowserRouter>
      <DemoBanner />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/register/candidate" element={<CandidateRegisterPage />} />
        <Route path="/register/organisation" element={<OrganisationRegisterPage />} />
        <Route path="/invitations/accept" element={<InvitationAcceptPage />} />
        <Route path="/verify-email" element={<VerifyEmailPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />

        <Route element={<ProtectedLayout />}>
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/cv" element={<CVPage />} />
          <Route path="/sharing" element={<SharingPage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/jobs/:jobId" element={<JobDetailPage />} />
          <Route path="/skills" element={<SkillGapPage />} />
          <Route path="/assistant" element={<RoleGate allow={(r) => r.isJobSeeker}><AssistantPage /></RoleGate>} />
          <Route path="/applications" element={<ApplicationsPage />} />
          <Route path="/applications/:applicationId" element={<ApplicationDetailPage />} />
          <Route path="/interviews" element={<InterviewsPage />} />
          <Route path="/interviews/:preparationId" element={<InterviewDetailPage />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/employer/jobs" element={<EmployerJobsPage />} />
          <Route path="/employer/applications" element={<RoleGate allow={isEmployerUser}><EmployerApplicationsPage /></RoleGate>} />
          <Route path="/employer/candidates" element={<RoleGate allow={isEmployerUser}><EmployerCandidatesPage /></RoleGate>} />
          <Route path="/organisation/team" element={<RoleGate allow={canManageTeam}><TeamPage /></RoleGate>} />
          <Route path="/organisation/profile" element={<RoleGate allow={isEmployerUser}><OrganisationProfilePage /></RoleGate>} />
          <Route element={<RoleGate allow={(r) => r.isPlatformAdmin}><Outlet /></RoleGate>}>
            <Route path="/admin" element={<AdminOverviewPage />} />
            <Route path="/admin/organisations" element={<AdminOrganisationsPage />} />
            <Route path="/admin/users" element={<AdminUsersPage />} />
            <Route path="/admin/audit" element={<AdminAuditPage />} />
          </Route>
        </Route>

        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

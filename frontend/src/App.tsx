import { BrowserRouter, Navigate, Route, Routes, Link, useLocation } from "react-router-dom";
 
import { useAuth } from "./context/useAuth";
import { loginPathFor } from "./lib/redirect";
import LoginPage from "./pages/LoginPage";
import RegisterPage from "./pages/RegisterPage";
import VerifyEmailPage from "./pages/VerifyEmailPage";
import ProfilePage from "./pages/ProfilePage";
import CVPage from "./pages/CVPage";
import JobsPage from "./pages/JobsPage";
import ApplicationsPage from "./pages/ApplicationsPage";
import ApplicationDetailPage from "./pages/ApplicationDetailPage";
import EmployerJobsPage from "./pages/EmployerJobsPage";
import { useEffect, useState } from "react";
import { getWorkspace, isEmployer, isJobSeeker, type Workspace } from "./lib/employerJobs";

function DashboardPage() {
  const { user, logout } = useAuth();
  // Which links to show. If the workspace cannot be loaded, show all:
  // every page still checks access on the server.
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [workspaceFailed, setWorkspaceFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    getWorkspace(controller.signal)
      .then(setWorkspace)
      .catch(() => {
        if (!controller.signal.aborted) setWorkspaceFailed(true);
      });
    return () => controller.abort();
  }, []);

  const showSeeker = workspaceFailed || (workspace !== null && isJobSeeker(workspace));
  const showEmployer = workspaceFailed || (workspace !== null && isEmployer(workspace));

  return (
    <main className="dashboard">
      <h1>CareerOS Dashboard</h1>

      <p className="dashboard-welcome">Welcome, {user?.email}</p>

      <nav aria-label="Dashboard navigation" className="dashboard-links">
        {workspace === null && !workspaceFailed && <p>Loading...</p>}
        {showSeeker && (
          <>
            <Link to="/profile">
              <strong>My Profile</strong>
              <span>Your details, skills and experience</span>
            </Link>
            <Link to="/cv">
              <strong>My CVs</strong>
              <span>Upload, review and approve your CV</span>
            </Link>
            <Link to="/jobs">
              <strong>Discover Jobs</strong>
              <span>See how your CV matches each job</span>
            </Link>
            <Link to="/applications">
              <strong>My Applications</strong>
              <span>Draft, edit and approve applications</span>
            </Link>
          </>
        )}
        {showEmployer && (
          <Link to="/employer/jobs">
            <strong>Post and manage jobs</strong>
            <span>Post a job, check its requirements, publish it</span>
          </Link>
        )}
      </nav>

      <button type="button" className="dashboard-signout" onClick={() => void logout()}>
        Sign out
      </button>
    </main>
  );
}


function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return <p>Loading your account...</p>;
  }

  // Signed out: go to the login page, and come back here afterwards.
  return user ? <>{children}</> : <Navigate to={loginPathFor(location)} replace />;
}

// Shown on every page of a demo build (VITE_DEMO_MODE=true, set in the
// Dockerfile): P-0 allows synthetic data only until it is signed off.
function DemoBanner() {
  if (import.meta.env.VITE_DEMO_MODE !== "true") {
    return null;
  }
  return (
    <div className="demo-banner" role="note">
      Demo: synthetic data only. Do not upload a real CV or personal information.
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <DemoBanner />
      <Routes>
        <Route path="/login" element={<LoginPage />} />

        <Route path="/register" element={<RegisterPage />} />
        <Route path="/verify-email" element={<VerifyEmailPage />} />
        <Route
          path="/dashboard"
          element={
            <ProtectedRoute>
              <DashboardPage />
            </ProtectedRoute>
          }
        />

        <Route
            path="/profile"
            element={
              <ProtectedRoute>
                <ProfilePage />
              </ProtectedRoute>
            }
          />
         

          <Route
            path="/cv"
            element={
              <ProtectedRoute>
                <CVPage />
              </ProtectedRoute>
            }
          />
            <Route
                path="/jobs"
                element={
                  <ProtectedRoute>
                    <JobsPage />
                  </ProtectedRoute>
                }
            />

        <Route
          path="/applications"
          element={
            <ProtectedRoute>
              <ApplicationsPage />
            </ProtectedRoute>
          }
        />

        <Route
          path="/applications/:applicationId"
          element={
            <ProtectedRoute>
              <ApplicationDetailPage />
            </ProtectedRoute>
          }
        />

        <Route
          path="/employer/jobs"
          element={
            <ProtectedRoute>
              <EmployerJobsPage />
            </ProtectedRoute>
          }
        />

        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

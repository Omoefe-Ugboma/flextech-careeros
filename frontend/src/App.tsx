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

function DashboardPage() {
  const { user, logout } = useAuth();

  return (
    <main>
      <h1>CareerOS Dashboard</h1>

      <p>Welcome, {user?.email}</p>

      <nav aria-label="Dashboard navigation">
        <p>
          <Link to="/profile">My Profile</Link>
        </p>

        <p>
          <Link to="/cv">My CVs</Link>
        </p>

        <p>
          <Link to="/jobs">Discover Jobs</Link>
        </p>

        <p>
          <Link to="/applications">My Applications</Link>
        </p>
      </nav>

      <button type="button" onClick={() => void logout()}>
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

export default function App() {
  return (
    <BrowserRouter>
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

        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

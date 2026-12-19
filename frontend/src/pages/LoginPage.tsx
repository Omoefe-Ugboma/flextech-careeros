import { useState, type FormEvent } from "react";
import axios from "axios";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";

import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import { useAuth } from "../context/useAuth";
import { errorMessage, resendVerification } from "../lib/careerApi";
import { safeNext } from "../lib/redirect";
import { SignInUnavailableError } from "../lib/session";

export default function LoginPage() {
  const { login, notice } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const routeNotice = (useLocation().state as { notice?: string } | null)?.notice ?? null;

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  // Set when sign-in is refused because the email is not verified.
  const [needsVerification, setNeedsVerification] = useState(false);
  const [resendState, setResendState] = useState<"idle" | "sending" | "done">("idle");
  const [resendMessage, setResendMessage] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNeedsVerification(false);
    setResendState("idle");
    setIsSubmitting(true);

    try {
      await login({ email, password });
      // Back to the page the user was on, if it is a safe same-origin path.
      navigate(safeNext(searchParams.get("next")), { replace: true });
    } catch (err) {
      // 403 means the credentials were correct but the account cannot
      // sign in yet (e.g. email not verified): show the API's reason.
      const detail = axios.isAxiosError(err) ? err.response?.data?.detail : undefined;
      const forbidden = axios.isAxiosError(err) && err.response?.status === 403 && typeof detail === "string";

      if (err instanceof SignInUnavailableError) setError(err.message);
      else if (forbidden) {
        setError(detail);
        setNeedsVerification(/verif/i.test(detail));
      } else setError("Unable to sign in. Check your email and password and try again.");
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleResend() {
    setResendState("sending");
    try {
      setResendMessage(await resendVerification(email.trim().toLowerCase()));
      setResendState("done");
    } catch (err) {
      setResendMessage(errorMessage(err, "Could not request a new verification email. Please try again later."));
      setResendState("done");
    }
  }

  return (
    <AuthLayout title="Sign in" subtitle="Welcome back. Sign in to your CareerOS workspace.">
      {notice && <Alert tone="warning">{notice}</Alert>}
      {!notice && routeNotice && <Alert tone="success">{routeNotice}</Alert>}

      <form onSubmit={handleSubmit} noValidate={false} style={{ marginTop: notice || routeNotice ? 16 : 0 }}>
        <div className="field">
          <label className="field-label" htmlFor="email">Email address</label>
          <input id="email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" placeholder="you@example.com" required />
        </div>
        <div className="field">
          <div className="row-between">
            <label className="field-label" htmlFor="password">Password</label>
            <Link to="/forgot-password" className="text-sm">Forgot password?</Link>
          </div>
          <input id="password" className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" placeholder="Your password" required />
        </div>

        {error && (
          <Alert tone="error">
            {error}
            {needsVerification && (
              <div style={{ marginTop: 8 }}>
                {resendState === "done" ? (
                  <span>{resendMessage} If no email arrives, email delivery may not be configured on this server: contact your administrator.</span>
                ) : (
                  <Button variant="secondary" size="sm" loading={resendState === "sending"} onClick={() => void handleResend()}>
                    Resend verification email
                  </Button>
                )}
              </div>
            )}
          </Alert>
        )}

        <Button type="submit" size="lg" loading={isSubmitting} className="btn-block">
          {isSubmitting ? "Signing in…" : "Sign in"}
        </Button>
      </form>

      <p className="auth-switch">
        New to CareerOS? <Link to="/register">Create an account</Link>
      </p>
    </AuthLayout>
  );
}

import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import api from "../lib/api";
import { errorMessage, resendVerification } from "../lib/careerApi";

interface RegistrationResponse {
  id: number;
  email: string;
  verification_email_sent?: boolean;
}

export default function RegisterPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [registered, setRegistered] = useState<RegistrationResponse | null>(null);
  const [isResending, setIsResending] = useState(false);
  const [resendMessage, setResendMessage] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");

    if (password !== confirmPassword) {
      setError("Your passwords do not match.");
      return;
    }
    if (password.length < 12 || password.length > 128) {
      setError("Your password must contain between 12 and 128 characters.");
      return;
    }

    setIsSubmitting(true);
    try {
      const response = await api.post<RegistrationResponse>("/api/v1/auth/register", {
        email: email.trim().toLowerCase(),
        password,
      });
      setRegistered(response.data);
    } catch (err) {
      setError(errorMessage(err, "Unable to create your account. Please try again."));
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleResend() {
    setIsResending(true);
    setError("");
    try {
      setResendMessage(await resendVerification(email.trim().toLowerCase()));
    } catch (err) {
      setError(errorMessage(err, "Unable to process your request. Please try again later."));
    } finally {
      setIsResending(false);
    }
  }

  if (registered) {
    const sent = registered.verification_email_sent === true;
    return (
      <AuthLayout title="Account created" subtitle={<>Your account for <strong>{registered.email}</strong> has been created.</>}>
        <div className="stack">
          {sent ? (
            <Alert tone="success" title="Check your inbox">
              We sent a verification link to {registered.email}. Open it to activate your account, then sign in.
            </Alert>
          ) : (
            <Alert tone="warning" title="No verification email was sent">
              Email delivery is not available on this CareerOS server right now, so the verification link could not be emailed. Ask your administrator to enable email delivery or to issue a verification link for you.
            </Alert>
          )}
          {error && <Alert tone="error">{error}</Alert>}
          {resendMessage && <Alert>{resendMessage}</Alert>}
          <Button variant="secondary" loading={isResending} onClick={() => void handleResend()}>
            Resend verification email
          </Button>
          <p className="auth-switch">
            Already verified? <Link to="/login">Sign in</Link>
          </p>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Create your account" subtitle="Start building your evidence-based career profile.">
      <form onSubmit={handleSubmit}>
        <div className="field">
          <label className="field-label" htmlFor="register-email">Email address</label>
          <input id="register-email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" placeholder="you@example.com" maxLength={254} required />
        </div>
        <div className="field">
          <label className="field-label" htmlFor="register-password">Password</label>
          <input id="register-password" className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" placeholder="At least 12 characters" minLength={12} maxLength={128} required />
          <span className="field-hint">12 to 128 characters. A passphrase of several words works well.</span>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="confirm-password">Confirm password</label>
          <input id="confirm-password" className="input" type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} autoComplete="new-password" placeholder="Enter your password again" minLength={12} maxLength={128} required />
        </div>
        {error && <Alert tone="error">{error}</Alert>}
        <Button type="submit" size="lg" loading={isSubmitting} className="btn-block">
          {isSubmitting ? "Creating account…" : "Create account"}
        </Button>
      </form>
      <p className="auth-switch">
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </AuthLayout>
  );
}

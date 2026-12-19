import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import { errorMessage, requestPasswordReset } from "../lib/careerApi";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSending(true);
    setError("");
    try {
      await requestPasswordReset(email.trim().toLowerCase());
      setDone(true);
    } catch (err) {
      setError(errorMessage(err, "Could not process your request. Please try again."));
    } finally {
      setSending(false);
    }
  }

  return (
    <AuthLayout title="Reset your password" subtitle="Enter your account email and we'll send reset instructions if the account exists.">
      {done ? (
        <div className="stack">
          <Alert tone="success">
            If an account exists for {email}, password reset instructions will be sent to it. The link expires after a short time.
          </Alert>
          <p className="text-sm text-muted">No email? Email delivery may not be configured on this server; contact your administrator.</p>
          <Link to="/login" className="btn btn-secondary">Back to sign in</Link>
        </div>
      ) : (
        <form onSubmit={handleSubmit}>
          <div className="field">
            <label className="field-label" htmlFor="forgot-email">Email address</label>
            <input id="forgot-email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required />
          </div>
          {error && <Alert tone="error">{error}</Alert>}
          <Button type="submit" size="lg" className="btn-block" loading={sending}>Send reset instructions</Button>
          <p className="auth-switch"><Link to="/login">Back to sign in</Link></p>
        </form>
      )}
    </AuthLayout>
  );
}

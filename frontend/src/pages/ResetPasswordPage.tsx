import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import { errorMessage, resetPassword } from "../lib/careerApi";

export default function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState(token ? "" : "The reset token is missing from this link.");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token) return;
    if (password !== confirm) {
      setError("Your passwords do not match.");
      return;
    }
    if (password.length < 12 || password.length > 128) {
      setError("Your password must contain between 12 and 128 characters.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      await resetPassword(token, password);
      setDone(true);
    } catch (err) {
      setError(errorMessage(err, "This reset link is invalid or has expired. Request a new one."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <AuthLayout title="Choose a new password" subtitle="Resetting your password signs you out on every device.">
      {done ? (
        <div className="stack">
          <Alert tone="success">Your password has been changed. Sign in with your new password.</Alert>
          <Link to="/login" className="btn btn-lg">Sign in</Link>
        </div>
      ) : (
        <form onSubmit={handleSubmit}>
          <div className="field">
            <label className="field-label" htmlFor="new-password">New password</label>
            <input id="new-password" className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" minLength={12} maxLength={128} required disabled={!token} />
          </div>
          <div className="field">
            <label className="field-label" htmlFor="confirm-new-password">Confirm new password</label>
            <input id="confirm-new-password" className="input" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" minLength={12} maxLength={128} required disabled={!token} />
          </div>
          {error && <Alert tone="error">{error}</Alert>}
          <Button type="submit" size="lg" className="btn-block" loading={saving} disabled={!token}>Set new password</Button>
          <p className="auth-switch"><Link to="/forgot-password">Request a new link</Link></p>
        </form>
      )}
    </AuthLayout>
  );
}

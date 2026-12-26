import { useState, type FormEvent } from "react";

import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import { useAuth } from "../context/useAuth";
import { errorMessage } from "../lib/careerApi";
import { enterSecondFactor } from "../lib/secondFactor";

/** After the password: the code. The server refuses everything else
 * until it is right. */
export default function SecondFactorPage() {
  const { reloadUser, logout } = useAuth();
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await enterSecondFactor(code);
      await reloadUser();
    } catch (err) {
      setCode("");
      setError(errorMessage(err, "Your code could not be checked. Please try again."));
      setBusy(false);
    }
  }

  return (
    <AuthLayout title="Enter your code" subtitle="Open your authenticator app and enter the 6-digit code for CareerOS.">
      <form onSubmit={submit}>
        <div className="field">
          <label className="field-label" htmlFor="second-factor-code">Code</label>
          <input id="second-factor-code" className="input" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" autoFocus minLength={6} maxLength={40} required aria-describedby="second-factor-hint" />
          <span className="field-hint" id="second-factor-hint">No phone? Enter one of your recovery codes instead. Each works once.</span>
        </div>
        {error && <Alert tone="error">{error}</Alert>}
        <Button type="submit" size="lg" loading={busy} className="btn-block">Continue</Button>
      </form>
      <p className="auth-switch"><Button variant="ghost" size="sm" onClick={() => void logout()}>Sign out</Button></p>
    </AuthLayout>
  );
}

import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import api from "../lib/api";
import { errorMessage } from "../lib/careerApi";

type VerificationStatus = "ready" | "verifying" | "success" | "error";

export default function VerifyEmailPage() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token");
  const [status, setStatus] = useState<VerificationStatus>(token ? "ready" : "error");
  const [error, setError] = useState(token ? "" : "The verification token is missing from this link.");

  // Verification runs only when the user clicks: an email scanner that
  // opens the link does not use up the token.
  async function handleVerification() {
    if (!token || status === "verifying") return;
    setStatus("verifying");
    setError("");
    try {
      await api.post("/api/v1/auth/verify-email", { token });
      setStatus("success");
    } catch (err) {
      setError(errorMessage(err, "We could not verify your email. The link may have expired or already been used."));
      setStatus("error");
    }
  }

  return (
    <AuthLayout title={status === "success" ? "Email verified" : "Verify your email"}>
      <div className="stack" style={{ marginTop: 16 }}>
        {(status === "ready" || status === "verifying") && (
          <>
            <p className="text-secondary">Confirm your email address to activate your CareerOS account.</p>
            <Button size="lg" loading={status === "verifying"} onClick={() => void handleVerification()}>
              Verify my email
            </Button>
          </>
        )}
        {status === "success" && (
          <>
            <Alert tone="success">Your email address has been verified. You can now sign in.</Alert>
            <Link className="btn btn-lg" to="/login">Continue to sign in</Link>
          </>
        )}
        {status === "error" && (
          <>
            <Alert tone="error">{error}</Alert>
            <p className="text-secondary">Return to sign in to request a new verification email if your account is still unverified.</p>
            <Link className="btn btn-secondary" to="/login">Return to sign in</Link>
          </>
        )}
      </div>
    </AuthLayout>
  );
}

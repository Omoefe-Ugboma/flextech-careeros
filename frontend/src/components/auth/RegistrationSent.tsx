import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import AuthLayout from "../layout/AuthLayout";
import { Alert, Button } from "../ui/primitives";
import { errorMessage, resendVerification } from "../../lib/careerApi";

/** What a person sees after registering. The same whether or not the
 * address already had an account (the API does not say), so the page
 * reveals nothing either: it never claims an account was created. */
export default function RegistrationSent({
  email,
  emailSent,
  nextSteps,
}: {
  email: string;
  emailSent: boolean;
  nextSteps?: ReactNode;
}) {
  const [isResending, setIsResending] = useState(false);
  const [resendMessage, setResendMessage] = useState("");
  const [error, setError] = useState("");

  async function handleResend() {
    setIsResending(true);
    setError("");
    try {
      setResendMessage(await resendVerification(email));
    } catch (err) {
      setError(errorMessage(err, "Unable to process your request. Please try again later."));
    } finally {
      setIsResending(false);
    }
  }

  return (
    <AuthLayout title="Check your email" subtitle={<>We have sent the next step to <strong>{email}</strong>.</>}>
      <div className="stack">
        {emailSent ? (
          <Alert tone="success" title="Check your inbox">
            Open the email we sent to {email} and follow its link to verify your address, then sign in. If it does not
            arrive within a few minutes, check your spam folder.
          </Alert>
        ) : (
          <Alert tone="warning" title="No email was sent">
            Email delivery is not available on this CareerOS server right now, so we could not email you. Ask your
            administrator to enable email delivery, then use the button below.
          </Alert>
        )}
        {nextSteps}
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

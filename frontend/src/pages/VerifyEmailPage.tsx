
import { useState } from "react";
import axios from "axios";
import { Link, useSearchParams } from "react-router-dom";

import api from "../lib/api";
import type { User } from "../types/auth";
import "../App.css";

type VerificationStatus = "ready" | "verifying" | "success" | "error";

export default function VerifyEmailPage() {
  const [searchParams] = useSearchParams();

  const token = searchParams.get("token");

  const [status, setStatus] = useState<VerificationStatus>(
    token ? "ready" : "error",
  );

  const [error, setError] = useState(
    token ? "" : "The verification token is missing from this link.",
  );

  async function handleVerification() {
    if (!token || status === "verifying") {
      return;
    }

    setStatus("verifying");
    setError("");

    try {
      await api.post<User>("/api/v1/auth/verify-email", {
        token,
      });

      setStatus("success");
    } catch (err) {
      let message =
        "We could not verify your email. The link may have expired or already been used.";

      if (axios.isAxiosError<{ detail?: string }>(err)) {
        const detail = err.response?.data?.detail;

        if (typeof detail === "string") {
          message = detail;
        }
      }

      setError(message);
      setStatus("error");
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-brand">
          <div className="auth-logo">F</div>

          <h1>
            {status === "success"
              ? "Email verified"
              : "Verify your email"}
          </h1>
        </div>

        {status === "ready" && (
          <>
            <p>
              Thank you for registering with FlexTech CareerOS.
              Click below to verify your email address and activate
              your account.
            </p>

            <button
              type="button"
              onClick={() => void handleVerification()}
            >
              Verify my email
            </button>
          </>
        )}

        {status === "verifying" && (
          <p role="status">
            Verifying your email address. Please wait...
          </p>
        )}

        {status === "success" && (
          <>
            <p>
              Your email address has been verified successfully.
              You can now sign in to your CareerOS account.
            </p>

            <Link className="auth-action-link" to="/login">
              Continue to sign in
            </Link>
          </>
        )}

        {status === "error" && (
          <>
            <p role="alert" className="auth-error">
              {error}
            </p>

            <p>
              You can return to the login page or request another
              verification email if your account is still unverified.
            </p>

            <Link className="auth-action-link" to="/login">
              Return to sign in
            </Link>
          </>
        )}
      </section>
    </main>
  );
}

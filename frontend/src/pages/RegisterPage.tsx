import { useState, type FormEvent } from "react";
import axios from "axios";
import { Link } from "react-router-dom";

import api from "../lib/api";
import type { ApiMessage, User } from "../types/auth";
import "../App.css";

function getErrorMessage(error: unknown, fallback: string): string {
  if (axios.isAxiosError<{ detail?: string }>(error)) {
    const detail = error.response?.data?.detail;

    if (typeof detail === "string") {
      return detail;
    }
  }

  return fallback;
}

export default function RegisterPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isRegistered, setIsRegistered] = useState(false);

  const [isResending, setIsResending] = useState(false);
  const [resendMessage, setResendMessage] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    setError("");
    setResendMessage("");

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
      await api.post<User>("/api/v1/auth/register", {
        email: email.trim().toLowerCase(),
        password,
      });

      setIsRegistered(true);
    } catch (err) {
      setError(
        getErrorMessage(
          err,
          "Unable to create your account. Please try again.",
        ),
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleResendVerification() {
    setIsResending(true);
    setError("");
    setResendMessage("");

    try {
      const response = await api.post<ApiMessage>(
        "/api/v1/auth/resend-verification",
        { email: email.trim().toLowerCase() },
      );

      setResendMessage(response.data.message);
    } catch (err) {
      setError(
        getErrorMessage(
          err,
          "Unable to process your request. Please try again later.",
        ),
      );
    } finally {
      setIsResending(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-brand">
          <div className="auth-logo">F</div>

          <h1>
            {isRegistered
              ? "Account created"
              : "Create your CareerOS account"}
          </h1>
        </div>

        {isRegistered ? (
          <div className="registration-success">
            <p>
              Your account has been created successfully.
              Please check your email for verification instructions
              before signing in.
            </p>

            <p>
              If you do not receive a verification email, you can
              request another one below.
            </p>

            {error && (
              <p role="alert" className="auth-error">
                {error}
              </p>
            )}

            {resendMessage && (
              <p role="status" className="auth-success-message">
                {resendMessage}
              </p>
            )}

            <button
              type="button"
              onClick={() => void handleResendVerification()}
              disabled={isResending}
            >
              {isResending
                ? "Sending request..."
                : "Resend verification email"}
            </button>

            <p className="auth-footer">
              Already verified? <Link to="/login">Sign in</Link>
            </p>
          </div>
        ) : (
          <>
            <p>
              Create your account to start using FlexTech CareerOS.
            </p>

            <form onSubmit={handleSubmit}>
              <label htmlFor="register-email">Email address</label>

              <input
                id="register-email"
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                autoComplete="email"
                placeholder="you@example.com"
                maxLength={254}
                required
              />

              <label htmlFor="register-password">Password</label>

              <input
                id="register-password"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="new-password"
                placeholder="At least 12 characters"
                minLength={12}
                maxLength={128}
                required
              />

              <label htmlFor="confirm-password">
                Confirm password
              </label>

              <input
                id="confirm-password"
                type="password"
                value={confirmPassword}
                onChange={(event) =>
                  setConfirmPassword(event.target.value)
                }
                autoComplete="new-password"
                placeholder="Enter your password again"
                minLength={12}
                maxLength={128}
                required
              />

              {error && (
                <p role="alert" className="auth-error">
                  {error}
                </p>
              )}

              <button type="submit" disabled={isSubmitting}>
                {isSubmitting
                  ? "Creating account..."
                  : "Create account"}
              </button>
            </form>

            <p className="auth-footer">
              Already have an account?{" "}
              <Link to="/login">Sign in</Link>
            </p>
          </>
        )}
      </section>
    </main>
  );
}

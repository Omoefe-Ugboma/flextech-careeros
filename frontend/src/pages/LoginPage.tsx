
import { useState, type FormEvent } from "react";
import axios from "axios";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { useAuth } from "../context/useAuth";
import { safeNext } from "../lib/redirect";
import { SignInUnavailableError } from "../lib/session";
import "../App.css";

export default function LoginPage() {
  const { login, notice } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setIsSubmitting(true);

    try {
      await login({ email, password });
      // Back to the page the user was on, if it is a safe same-origin path.
      navigate(safeNext(searchParams.get("next")), { replace: true });
    } catch (err) {
      // 403 means the credentials were correct but the account cannot
      // sign in yet (e.g. email not verified): show the API's reason.
      // A browser that can't coordinate sign-in across tabs gets its own
      // message. Every other failure keeps the generic message.
      const detail = axios.isAxiosError(err)
        ? err.response?.data?.detail
        : undefined;

      setError(
        err instanceof SignInUnavailableError
          ? err.message
          : axios.isAxiosError(err) &&
          err.response?.status === 403 &&
          typeof detail === "string"
          ? detail
          : "Unable to log in. Check your credentials and try again.",
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-brand">
          <div className="auth-logo">F</div>
          <h1>Welcome to CareerOS</h1>
        </div>

        <p>Sign in to access your CareerOS account.</p>

        {notice && (
          <p role="status" className="auth-notice">
            {notice}
          </p>
        )}

        <form onSubmit={handleSubmit}>
          <label htmlFor="email">Email address</label>
          <input
            id="email"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            autoComplete="email"
            placeholder="you@example.com"
            required
          />

          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="current-password"
            placeholder="Enter your password"
            required
          />

          {error && (
            <p role="alert" className="auth-error">
              {error}
            </p>
          )}

          <button type="submit" disabled={isSubmitting}>
            {isSubmitting ? "Signing in..." : "Sign in"}
          </button>
        </form>

        <p className="auth-footer">
          Don't have an account?{" "}
          <Link to="/register">Create an account</Link>
        </p>
      </section>
    </main>
  );
}

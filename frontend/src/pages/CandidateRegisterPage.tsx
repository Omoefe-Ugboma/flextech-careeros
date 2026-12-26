import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import PrivacyNoticeCheck from "../components/auth/PrivacyNoticeCheck";
import RegistrationBlocked from "../components/auth/RegistrationBlocked";
import RegistrationSent from "../components/auth/RegistrationSent";
import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import { nameProblem, passwordProblem, registerCandidate, registrationErrorMessage } from "../lib/registration";
import { useRegistrationGate } from "../lib/useRegistrationGate";

export default function CandidateRegisterPage() {
  const gate = useRegistrationGate("candidate");
  const [fullName, setFullName] = useState("");
  const [typedEmail, setEmail] = useState("");
  const email = gate.invitedEmail ?? typedEmail;
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [sent, setSent] = useState<{ email: string; emailSent: boolean } | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problem = nameProblem(fullName) ?? passwordProblem(password, confirmPassword) ?? gate.problem();
    if (problem) {
      setError(problem);
      return;
    }
    setError("");
    setIsSubmitting(true);
    try {
      const accepted = await registerCandidate({ full_name: fullName, email, password, ...gate.conditions });
      setSent({ email: email.trim().toLowerCase(), emailSent: accepted.verification_email_sent });
    } catch (err) {
      setError(registrationErrorMessage(err, "Unable to create your account. Please try again."));
    } finally {
      setIsSubmitting(false);
    }
  }

  if (sent) return <RegistrationSent email={sent.email} emailSent={sent.emailSent} />;
  if (gate.status !== "ready") return <RegistrationBlocked gate={gate} title="Create your candidate account" />;

  return (
    <AuthLayout title="Create your candidate account" subtitle="Start building your evidence-based career profile.">
      <form onSubmit={handleSubmit}>
        <div className="field">
          <label className="field-label" htmlFor="register-name">Full name</label>
          <input id="register-name" className="input" value={fullName} onChange={(e) => setFullName(e.target.value)} autoComplete="name" maxLength={120} required />
        </div>
        <div className="field">
          <label className="field-label" htmlFor="register-email">Email address</label>
          <input id="register-email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} readOnly={gate.invitedEmail !== null} autoComplete="email" placeholder="you@example.com" maxLength={254} required />
        </div>
        <div className="field">
          <label className="field-label" htmlFor="register-password">Password</label>
          <input id="register-password" className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" placeholder="At least 12 characters" minLength={12} maxLength={128} required aria-describedby="register-password-hint" />
          <span className="field-hint" id="register-password-hint">12 to 128 characters. A passphrase of several unrelated words works well; common passwords are refused.</span>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="confirm-password">Confirm password</label>
          <input id="confirm-password" className="input" type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} autoComplete="new-password" placeholder="Enter your password again" minLength={12} maxLength={128} required />
        </div>
        <PrivacyNoticeCheck notice={gate.notice} accepted={gate.accepted} onChange={gate.setAccepted} />
        {error && <Alert tone="error">{error}</Alert>}
        <Button type="submit" size="lg" loading={isSubmitting} className="btn-block">
          {isSubmitting ? "Creating account…" : "Create account"}
        </Button>
      </form>
      <p className="auth-switch">
        <Link to="/register">Other account types</Link> · Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </AuthLayout>
  );
}

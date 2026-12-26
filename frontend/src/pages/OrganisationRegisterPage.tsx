import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import PrivacyNoticeCheck from "../components/auth/PrivacyNoticeCheck";
import RegistrationBlocked from "../components/auth/RegistrationBlocked";
import RegistrationSent from "../components/auth/RegistrationSent";
import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import {
  nameProblem,
  passwordProblem,
  phoneProblem,
  registerOrganisation,
  registrationErrorMessage,
} from "../lib/registration";
import { useRegistrationGate } from "../lib/useRegistrationGate";

const EMPTY = {
  company_name: "",
  company_email: "",
  contact_phone: "",
  website: "",
  description: "",
  admin_full_name: "",
  admin_email: "",
  password: "",
};

export default function OrganisationRegisterPage() {
  const gate = useRegistrationGate("organisation");
  const [typed, setForm] = useState(EMPTY);
  const form = gate.invitedEmail ? { ...typed, admin_email: gate.invitedEmail } : typed;
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [sent, setSent] = useState<{ email: string; emailSent: boolean } | null>(null);

  const set = (field: keyof typeof EMPTY) => (event: { target: { value: string } }) =>
    setForm((current) => ({ ...current, [field]: event.target.value }));

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problem =
      (form.company_name.trim().length < 2 ? "Enter the organisation's name." : null) ??
      phoneProblem(form.contact_phone) ??
      nameProblem(form.admin_full_name, "the administrator's") ??
      passwordProblem(form.password, confirmPassword) ??
      gate.problem();
    if (problem) {
      setError(problem);
      return;
    }
    setError("");
    setIsSubmitting(true);
    try {
      const accepted = await registerOrganisation({ ...form, ...gate.conditions });
      setSent({ email: form.admin_email.trim().toLowerCase(), emailSent: accepted.verification_email_sent });
    } catch (err) {
      setError(registrationErrorMessage(err, "Unable to register your organisation. Please try again."));
    } finally {
      setIsSubmitting(false);
    }
  }

  if (sent) {
    return (
      <RegistrationSent
        email={sent.email}
        emailSent={sent.emailSent}
        nextSteps={
          <Alert title="What happens next">
            After you verify your email, a CareerOS platform administrator reviews your organisation. You can sign in
            once your email is verified; organisation features such as job management and inviting recruiters become
            available when the organisation is approved.
          </Alert>
        }
      />
    );
  }

  if (gate.status !== "ready") return <RegistrationBlocked gate={gate} title="Register your organisation" />;

  return (
    <AuthLayout title="Register your organisation" subtitle="Your organisation is reviewed before its features are enabled.">
      <form onSubmit={handleSubmit}>
        <fieldset className="form-section">
          <legend>Organisation</legend>
          <div className="field">
            <label className="field-label" htmlFor="org-name">Organisation name</label>
            <input id="org-name" className="input" value={form.company_name} onChange={set("company_name")} autoComplete="organization" minLength={2} maxLength={200} required />
          </div>
          <div className="field">
            <label className="field-label" htmlFor="org-email">Registered business email</label>
            <input id="org-email" className="input" type="email" value={form.company_email} onChange={set("company_email")} placeholder="hiring@yourcompany.com" maxLength={254} required aria-describedby="org-email-hint" />
            <span className="field-hint" id="org-email-hint">Your organisation's official address, used to identify it.</span>
          </div>
          <div className="field">
            <label className="field-label" htmlFor="org-phone">Contact telephone</label>
            <input id="org-phone" className="input" type="tel" value={form.contact_phone} onChange={set("contact_phone")} autoComplete="tel" placeholder="+44 20 7946 0000" maxLength={40} required />
          </div>
          <div className="field">
            <label className="field-label" htmlFor="org-website">Website <span className="field-hint">(optional)</span></label>
            <input id="org-website" className="input" type="url" value={form.website} onChange={set("website")} autoComplete="url" placeholder="https://yourcompany.com" maxLength={255} />
          </div>
          <div className="field">
            <label className="field-label" htmlFor="org-description">About the organisation <span className="field-hint">(optional)</span></label>
            <textarea id="org-description" className="input" value={form.description} onChange={set("description")} rows={3} maxLength={5000} />
          </div>
        </fieldset>
        <fieldset className="form-section">
          <legend>Administrator</legend>
          <div className="field">
            <label className="field-label" htmlFor="admin-name">Your full name</label>
            <input id="admin-name" className="input" value={form.admin_full_name} onChange={set("admin_full_name")} autoComplete="name" maxLength={120} required />
          </div>
          <div className="field">
            <label className="field-label" htmlFor="admin-email">Your work email</label>
            <input id="admin-email" className="input" type="email" value={form.admin_email} onChange={set("admin_email")} readOnly={gate.invitedEmail !== null} autoComplete="email" placeholder="you@yourcompany.com" maxLength={254} required aria-describedby="admin-email-hint" />
            <span className="field-hint" id="admin-email-hint">You sign in with this address. We send a verification link to it.</span>
          </div>
          <div className="field">
            <label className="field-label" htmlFor="admin-password">Password</label>
            <input id="admin-password" className="input" type="password" value={form.password} onChange={set("password")} autoComplete="new-password" placeholder="At least 12 characters" minLength={12} maxLength={128} required aria-describedby="admin-password-hint" />
            <span className="field-hint" id="admin-password-hint">12 to 128 characters. A passphrase of several unrelated words works well; common passwords are refused.</span>
          </div>
          <div className="field">
            <label className="field-label" htmlFor="admin-confirm">Confirm password</label>
            <input id="admin-confirm" className="input" type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} autoComplete="new-password" minLength={12} maxLength={128} required />
          </div>
        </fieldset>
        <PrivacyNoticeCheck notice={gate.notice} accepted={gate.accepted} onChange={gate.setAccepted} />
        {error && <Alert tone="error">{error}</Alert>}
        <Button type="submit" size="lg" loading={isSubmitting} className="btn-block">
          {isSubmitting ? "Registering…" : "Register organisation"}
        </Button>
      </form>
      <p className="auth-switch">
        <Link to="/register">Other account types</Link> · Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </AuthLayout>
  );
}

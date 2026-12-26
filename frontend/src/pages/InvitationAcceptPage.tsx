import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import PrivacyNoticeCheck from "../components/auth/PrivacyNoticeCheck";
import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button, Spinner } from "../components/ui/primitives";
import { useAuth } from "../context/useAuth";
import { formatDate } from "../lib/format";
import {
  acceptInvitation,
  acceptInvitationWithNewAccount,
  invitationErrorMessage,
  invitationView,
  lookUpInvitation,
  signInToAcceptPath,
  type InvitationSummary,
} from "../lib/invitations";
import { usePublicConfig } from "../lib/publicConfig";
import { nameProblem, passwordProblem } from "../lib/registration";
import PrivacyNoticePage from "./PrivacyNoticePage";
import SecondFactorPage from "./SecondFactorPage";

type Done = { kind: "joined-signed-in" } | { kind: "joined-new-account"; email: string };

export default function InvitationAcceptPage() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token") ?? "";
  const { user, isLoading, logout } = useAuth();

  const [summary, setSummary] = useState<InvitationSummary | null>(null);
  const [loadError, setLoadError] = useState(token ? "" : "This invitation link is incomplete. Open the link from your invitation email again.");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [done, setDone] = useState<Done | null>(null);
  const config = usePublicConfig();
  const notice = config.status === "loaded" ? config.config.privacy_notice : null;
  const [accepted, setAccepted] = useState(false);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    lookUpInvitation(token)
      .then((result) => !cancelled && setSummary(result))
      .catch((err) => !cancelled && setLoadError(invitationErrorMessage(err, "We could not open this invitation. Please try again.")));
    return () => {
      cancelled = true;
    };
  }, [token]);

  async function handleAccept() {
    setError("");
    setIsSubmitting(true);
    try {
      await acceptInvitation(token);
      setDone({ kind: "joined-signed-in" });
    } catch (err) {
      setError(invitationErrorMessage(err, "We could not accept this invitation. Please try again."));
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problem =
      nameProblem(fullName) ??
      passwordProblem(password, confirmPassword) ??
      (notice && !accepted ? "Read and accept the privacy notice to continue." : null);
    if (problem) {
      setError(problem);
      return;
    }
    setError("");
    setIsSubmitting(true);
    try {
      await acceptInvitationWithNewAccount(token, fullName, password, notice?.version);
      setDone({ kind: "joined-new-account", email: summary?.email ?? "" });
    } catch (err) {
      setError(invitationErrorMessage(err, "We could not create your account. Please try again."));
    } finally {
      setIsSubmitting(false);
    }
  }

  // As everywhere else for a signed-in user; the invitation follows.
  if (user?.second_factor_due) return <SecondFactorPage />;
  if (user?.privacy_notice_due) return <PrivacyNoticePage />;

  if (done) {
    return (
      <AuthLayout title="Welcome aboard" subtitle={summary ? <>You are now a recruiter at <strong>{summary.organization_name}</strong>.</> : undefined}>
        <div className="stack">
          {done.kind === "joined-signed-in" ? (
            <>
              <Alert tone="success" title="Invitation accepted">Your organisation's workspace is ready.</Alert>
              <Link to="/employer/jobs" className="btn btn-lg btn-block">Go to job management</Link>
            </>
          ) : (
            <>
              <Alert tone="success" title="Your account is ready">
                Sign in with {done.email} and the password you just chose.
              </Alert>
              <Link to="/login" className="btn btn-lg btn-block">Sign in</Link>
            </>
          )}
        </div>
      </AuthLayout>
    );
  }

  if (loadError) {
    return (
      <AuthLayout title="We could not open this invitation">
        <div className="stack">
          <Alert tone="error">{loadError}</Alert>
          <p className="auth-switch"><Link to="/login">Go to sign in</Link></p>
        </div>
      </AuthLayout>
    );
  }

  if (!summary || isLoading) {
    return (
      <AuthLayout title="Opening your invitation">
        <Spinner label="Checking your invitation" />
      </AuthLayout>
    );
  }

  const view = invitationView(summary, user?.email);
  const subtitle = (
    <>
      Join <strong>{summary.organization_name}</strong> as a {summary.role}. This invitation is for{" "}
      <strong>{summary.email}</strong> and expires on {formatDate(summary.expires_at)}.
    </>
  );

  return (
    <AuthLayout title="You have been invited" subtitle={subtitle}>
      {view === "accept" && (
        <div className="stack">
          {error && <Alert tone="error">{error}</Alert>}
          <Button size="lg" className="btn-block" loading={isSubmitting} onClick={() => void handleAccept()}>
            Accept invitation
          </Button>
        </div>
      )}

      {view === "wrong-account" && (
        <div className="stack">
          <Alert tone="warning" title="Signed in with a different account">
            You are signed in as {user?.email}, but this invitation is for {summary.email}. Sign out, then sign in as{" "}
            {summary.email} to accept it.
          </Alert>
          <Button variant="secondary" onClick={() => void logout()}>Sign out</Button>
        </div>
      )}

      {view === "sign-in" && (
        <div className="stack">
          <Alert title="Sign in to accept">
            {summary.email} already has a CareerOS account. Sign in with it, and you will come back here to accept.
          </Alert>
          <Link to={signInToAcceptPath(token)} className="btn btn-lg btn-block">Sign in to accept</Link>
        </div>
      )}

      {view === "create-account" && (
        <form onSubmit={handleCreate}>
          <p className="field-hint" style={{ margin: 0 }}>
            Create your account to accept. Your email address is confirmed by this invitation.
          </p>
          <div className="field">
            <label className="field-label" htmlFor="invite-name">Full name</label>
            <input id="invite-name" className="input" value={fullName} onChange={(e) => setFullName(e.target.value)} autoComplete="name" maxLength={120} required />
          </div>
          <div className="field">
            <label className="field-label" htmlFor="invite-password">Password</label>
            <input id="invite-password" className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" placeholder="At least 12 characters" minLength={12} maxLength={128} required aria-describedby="invite-password-hint" />
            <span className="field-hint" id="invite-password-hint">12 to 128 characters. A passphrase of several unrelated words works well; common passwords are refused.</span>
          </div>
          <div className="field">
            <label className="field-label" htmlFor="invite-confirm">Confirm password</label>
            <input id="invite-confirm" className="input" type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} autoComplete="new-password" minLength={12} maxLength={128} required />
          </div>
          <PrivacyNoticeCheck notice={notice} accepted={accepted} onChange={setAccepted} />
          {error && <Alert tone="error">{error}</Alert>}
          <Button type="submit" size="lg" loading={isSubmitting} className="btn-block">
            {isSubmitting ? "Creating account…" : "Create account and join"}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}

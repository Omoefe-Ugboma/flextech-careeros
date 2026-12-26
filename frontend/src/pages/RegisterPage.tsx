import { useState } from "react";
import { Link } from "react-router-dom";

import AuthLayout from "../components/layout/AuthLayout";
import Icon from "../components/ui/Icon";
import { Alert } from "../components/ui/primitives";
import { usePublicConfig } from "../lib/publicConfig";
import { INVITATION_ONLY } from "../lib/useRegistrationGate";

/** The public registration chooser. Platform administration is never a
 * choice: those accounts are provisioned by an audited process. */
export default function RegisterPage() {
  const [showRecruiter, setShowRecruiter] = useState(false);
  const config = usePublicConfig();
  const invitedOnly = config.status === "loaded" && config.config.registration === "invited";

  return (
    <AuthLayout title="Create your account" subtitle="Tell us how you will use CareerOS.">
      {invitedOnly && <div style={{ marginBottom: 16 }}><Alert title="Registration is by invitation">{INVITATION_ONLY}</Alert></div>}
      <ul className="register-choices">
        <li>
        <Link to="/register/candidate" className="register-choice">
          <Icon name="user" size={22} />
          <span>
            <strong>I am looking for a job</strong>
            Build your profile, match with roles and prepare applications.
          </span>
          <Icon name="chevronRight" size={18} />
        </Link>
        </li>
        <li>
        <Link to="/register/organisation" className="register-choice">
          <Icon name="building" size={22} />
          <span>
            <strong>I represent an organisation</strong>
            Register your organisation and become its first administrator.
          </span>
          <Icon name="chevronRight" size={18} />
        </Link>
        </li>
        <li>
        <button
          type="button"
          className="register-choice"
          aria-expanded={showRecruiter}
          aria-controls="recruiter-help"
          onClick={() => setShowRecruiter((open) => !open)}
        >
          <Icon name="briefcase" size={22} />
          <span>
            <strong>I am a recruiter</strong>
            Join your organisation through an invitation.
          </span>
          <Icon name={showRecruiter ? "chevronDown" : "chevronRight"} size={18} />
        </button>
        </li>
      </ul>
      {showRecruiter && (
        <div id="recruiter-help" style={{ marginTop: 16 }}>
          <Alert title="Recruiters join by invitation">
            Your organisation's administrator invites you by email. Open the invitation link in that email to join. If
            you already have a CareerOS account, <Link to="/login">sign in</Link> first and then open the link.
          </Alert>
        </div>
      )}
      <p className="auth-switch">
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </AuthLayout>
  );
}

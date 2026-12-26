import { Link } from "react-router-dom";

import type { RegistrationGate } from "../../lib/useRegistrationGate";
import AuthLayout from "../layout/AuthLayout";
import { Alert, Spinner } from "../ui/primitives";

/** Shown instead of a registration form that could not succeed. */
export default function RegistrationBlocked({ gate, title }: { gate: RegistrationGate; title: string }) {
  return (
    <AuthLayout title={title}>
      {gate.status === "loading" ? <Spinner label="Loading registration" /> : <Alert title="Registration is not open here">{gate.reason}</Alert>}
      <p className="auth-switch">
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </AuthLayout>
  );
}

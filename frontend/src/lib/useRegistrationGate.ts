import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { errorMessage } from "./careerApi";
import { usePublicConfig } from "./publicConfig";
import { lookUpRegistrationInvitation, type InvitationKind } from "./registrationInvitations";

export interface RegistrationGate {
  status: "loading" | "ready" | "blocked";
  // Why registration is not possible here (status "blocked").
  reason: string;
  // The only address that may register, when registration is by invitation.
  invitedEmail: string | null;
  notice: { url: string; version: string } | null;
  accepted: boolean;
  setAccepted: (accepted: boolean) => void;
  // What to send with the registration.
  conditions: { privacy_notice_version?: string; invitation_token?: string };
  problem: () => string | null;
}

export const INVITATION_ONLY =
  "CareerOS is open by invitation only at the moment. If you were invited, open the link in your invitation email.";

/** What this deployment asks of someone registering: an invitation, the
 * current privacy notice, both or neither. The server enforces both. */
export function useRegistrationGate(kind: InvitationKind): RegistrationGate {
  const [params] = useSearchParams();
  const token = params.get("invitation") ?? "";
  const config = usePublicConfig();
  const [accepted, setAccepted] = useState(false);
  const [lookup, setLookup] = useState<{ email: string } | { failed: string } | null>(null);

  const invited = config.status === "loaded" && config.config.registration === "invited";

  useEffect(() => {
    if (!invited || !token) return;
    let active = true;
    lookUpRegistrationInvitation(token)
      .then((found) => {
        if (!active) return;
        setLookup(found.kind === kind ? { email: found.email } : { failed: "This invitation is for another type of account. Open the link in your email again." });
      })
      .catch((err) => active && setLookup({ failed: errorMessage(err, "We could not check your invitation. Please try again.") }));
    return () => {
      active = false;
    };
  }, [invited, token, kind]);

  const notice = config.status === "loaded" ? config.config.privacy_notice : null;
  let status: RegistrationGate["status"] = "ready";
  let reason = "";
  if (config.status === "loading") status = "loading";
  else if (config.status === "error") {
    status = "blocked";
    reason = "Registration could not be loaded. Refresh the page to try again.";
  } else if (invited && !token) {
    status = "blocked";
    reason = INVITATION_ONLY;
  } else if (invited && lookup === null) status = "loading";
  else if (invited && lookup && "failed" in lookup) {
    status = "blocked";
    reason = lookup.failed;
  }

  return {
    status,
    reason,
    invitedEmail: invited && lookup && "email" in lookup ? lookup.email : null,
    notice,
    accepted,
    setAccepted,
    conditions: {
      ...(notice && accepted ? { privacy_notice_version: notice.version } : {}),
      ...(invited ? { invitation_token: token } : {}),
    },
    problem: () => (notice && !accepted ? "Read and accept the privacy notice to continue." : null),
  };
}

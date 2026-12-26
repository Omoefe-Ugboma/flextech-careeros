import { useState } from "react";

import DeleteAccountCard from "../components/account/DeleteAccountCard";
import PrivacyNoticeCheck from "../components/auth/PrivacyNoticeCheck";
import AuthLayout from "../components/layout/AuthLayout";
import { Alert, Button } from "../components/ui/primitives";
import { useAuth } from "../context/useAuth";
import { acceptPrivacyNotice, downloadMyData } from "../lib/accountApi";
import { errorMessage } from "../lib/careerApi";
import { usePublicConfig } from "../lib/publicConfig";

/** Asked once of a signed-in user when a new notice comes into force. */
export default function PrivacyNoticePage() {
  const { reloadUser, logout } = useAuth();
  const config = usePublicConfig();
  const notice = config.status === "loaded" ? config.config.privacy_notice : null;
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<unknown>, fallback: string) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(errorMessage(err, fallback));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout title="Our privacy notice has changed" subtitle="Please read it and accept it to go on using CareerOS.">
      <div className="stack">
        {notice ? (
          <PrivacyNoticeCheck notice={notice} accepted={accepted} onChange={setAccepted} />
        ) : (
          <Alert tone="warning">The notice could not be loaded. Refresh the page to try again.</Alert>
        )}
        {error && <Alert tone="error">{error}</Alert>}
        <Button
          size="lg"
          className="btn-block"
          disabled={!notice || !accepted}
          loading={busy}
          onClick={() =>
            void run(async () => {
              if (notice) await acceptPrivacyNotice(notice.version);
              await reloadUser();
            }, "Your answer could not be saved. Please try again.")
          }
        >
          Accept and continue
        </Button>
        <p className="text-sm text-muted">
          If you do not accept, you can still take a copy of your data or have your account deleted.
        </p>
        <div className="row-wrap">
          <Button variant="secondary" size="sm" disabled={busy} onClick={() => void run(downloadMyData, "We could not prepare your data. Please try again.")}>Download my data</Button>
          <Button variant="ghost" size="sm" onClick={() => void logout()}>Sign out</Button>
        </div>
        <DeleteAccountCard />
      </div>
    </AuthLayout>
  );
}

import { useState, type FormEvent } from "react";

import { Alert, Badge, Button, Card } from "../ui/primitives";
import { errorMessage } from "../../lib/careerApi";
import {
  beginSecondFactor,
  confirmSecondFactor,
  disableSecondFactor,
  getSecondFactor,
  renewRecoveryCodes,
  type SecondFactorSetup,
} from "../../lib/secondFactor";
import { useAsync } from "../../lib/useAsync";

type Task = "start" | "renew" | "disable";

/** Two-step sign-in, for platform administrators. Nothing is shown to
 * anyone else, or while the server is not configured for it. */
export default function SecondFactorCard() {
  const state = useAsync((signal) => getSecondFactor(signal), [], "Could not load two-step sign-in.");
  const [task, setTask] = useState<Task | null>(null);
  const [setup, setSetup] = useState<SecondFactorSetup | null>(null);
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const data = state.data;
  if (!data || (!data.available && !data.enabled)) return null;

  function open(next: Task | null) {
    setTask(next);
    setSetup(null);
    setPassword("");
    setCode("");
    setError("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (setup) {
        setRecovery(await confirmSecondFactor(code));
        open(null);
      } else if (task === "start") {
        setSetup(await beginSecondFactor(password));
        setPassword("");
      } else if (task === "renew") {
        setRecovery(await renewRecoveryCodes(code));
        open(null);
      } else if (task === "disable") {
        await disableSecondFactor(password, code);
        setRecovery(null);
        open(null);
      }
      await state.reload();
    } catch (err) {
      setError(errorMessage(err, "That did not work. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  const needsPassword = !setup && (task === "start" || task === "disable");
  const needsCode = setup !== null || task === "renew" || task === "disable";

  return (
    <Card title="Two-step sign-in" description="After your password, enter a code from an authenticator app such as Google Authenticator or Microsoft Authenticator.">
      <div className="stack">
        <div className="row-wrap">
          {data.enabled ? <Badge tone="green" dot>On</Badge> : <Badge tone={data.required ? "red" : "amber"} dot>Off</Badge>}
          {data.enabled && <span className="text-sm text-muted">{data.recovery_codes_left} recovery codes left</span>}
        </div>
        {!data.enabled && data.required && (
          <Alert tone="warning">Platform administration stays closed to you until this is on.</Alert>
        )}

        {recovery && (
          <Alert tone="success" title="Save these recovery codes now" action={<Button size="sm" variant="secondary" onClick={() => setRecovery(null)}>I have saved them</Button>}>
            Each works once if you lose your phone. They will not be shown again. Keep them in a password manager.
            <ul aria-label="Recovery codes" style={{ fontFamily: "monospace", margin: "8px 0", paddingLeft: 18 }}>
              {recovery.map((each) => <li key={each}>{each}</li>)}
            </ul>
          </Alert>
        )}

        {task === null ? (
          <div className="row-wrap">
            {!data.enabled && <Button onClick={() => open("start")}>Set up two-step sign-in</Button>}
            {data.enabled && <Button variant="secondary" onClick={() => open("renew")}>New recovery codes</Button>}
            {data.enabled && !data.required && <Button variant="danger" onClick={() => open("disable")}>Turn off</Button>}
          </div>
        ) : (
          <form className="stack" onSubmit={submit}>
            {setup && (
              <div className="stack-sm text-sm">
                <p style={{ margin: 0 }}>In your authenticator app, add an account, choose to enter a setup key, and type this key. Choose "time-based" if asked.</p>
                <code aria-label="Setup key" style={{ overflowWrap: "anywhere", fontSize: "1rem" }}>{setup.key.match(/.{1,4}/g)?.join(" ")}</code>
                <p style={{ margin: 0 }}>On this phone? <a href={setup.uri}>Open your authenticator app</a>.</p>
              </div>
            )}
            {needsPassword && (
              <div className="field">
                <label className="field-label" htmlFor="factor-password">Your password</label>
                <input id="factor-password" className="input" type="password" autoComplete="current-password" required maxLength={128} value={password} onChange={(e) => setPassword(e.target.value)} />
              </div>
            )}
            {needsCode && (
              <div className="field">
                <label className="field-label" htmlFor="factor-code">Code from your app</label>
                <input id="factor-code" className="input" autoComplete="one-time-code" required minLength={6} maxLength={40} value={code} onChange={(e) => setCode(e.target.value)} />
              </div>
            )}
            {error && <Alert tone="error">{error}</Alert>}
            <div className="row-wrap">
              <Button type="submit" variant={task === "disable" ? "danger" : undefined} loading={busy}>
                {setup ? "Turn on" : task === "disable" ? "Turn off" : task === "renew" ? "Replace my codes" : "Continue"}
              </Button>
              <Button type="button" variant="secondary" disabled={busy} onClick={() => open(null)}>Cancel</Button>
            </div>
          </form>
        )}
      </div>
    </Card>
  );
}

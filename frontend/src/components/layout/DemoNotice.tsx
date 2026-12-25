import { useEffect, useState } from "react";

import { VIEW_ONLY_EVENT } from "../../lib/api";

const REFUSED_MS = 8_000;

// Shown on every page while exploring as a demo person. It changes for a
// moment when the server refuses something, whichever page asked.
export default function DemoNotice({ name, onLeave }: { name: string; onLeave: () => void }) {
  const [refused, setRefused] = useState(false);

  useEffect(() => {
    let timer: number | undefined;
    function onRefused() {
      setRefused(true);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setRefused(false), REFUSED_MS);
    }
    window.addEventListener(VIEW_ONLY_EVENT, onRefused);
    return () => {
      window.removeEventListener(VIEW_ONLY_EVENT, onRefused);
      window.clearTimeout(timer);
    };
  }, []);

  return (
    <div className={`demo-notice${refused ? " refused" : ""}`} role="status">
      <span>
        {refused
          ? "This demo account is view-only, so nothing was changed. Create your own account to try it."
          : `You are exploring the demo as ${name}, a fictional person. View-only.`}
      </span>
      <button type="button" className="btn btn-secondary btn-sm" onClick={onLeave}>
        Leave the demo
      </button>
    </div>
  );
}

import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import Icon from "../ui/Icon";

const POINTS = [
  { title: "CV intelligence", text: "AI extracts your experience and skills; you review and approve every field." },
  { title: "Explainable matching", text: "See which skills, experience and qualifications match a job, and which are missing." },
  { title: "You stay in control", text: "Applications are prepared for your review. Nothing is sent to an employer unless you choose to send it." },
];

export default function AuthLayout({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <div className="auth-layout">
      <aside className="auth-aside">
        <Link to="/login" className="sidebar-brand" style={{ padding: 0 }}>
          <span className="brand-mark">F</span>
          <span className="brand-name">
            CareerOS
            <small>by FlexTech</small>
          </span>
        </Link>
        <div>
          <h2>Your career, organised and evidence-based.</h2>
          <p>Manage your professional profile, understand how you match each role, and prepare applications grounded in your real experience.</p>
          <ul className="auth-points">
            {POINTS.map((point) => (
              <li key={point.title}>
                <Icon name="checkCircle" size={18} />
                <span>
                  <strong>{point.title}</strong>
                  {point.text}
                </span>
              </li>
            ))}
          </ul>
        </div>
        <div className="auth-aside-foot">© FlexTech. CareerOS never fabricates qualifications or experience.</div>
      </aside>
      <main className="auth-main">
        <div className="auth-panel">
          <div className="row" style={{ marginBottom: 24 }}>
            <span className="brand-mark">F</span>
            <span className="text-strong">FlexTech CareerOS</span>
          </div>
          <h1>{title}</h1>
          {subtitle && <p>{subtitle}</p>}
          {children}
        </div>
      </main>
    </div>
  );
}

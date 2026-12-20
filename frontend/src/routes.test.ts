// The route table in App.tsx: registration and invitation pages are
// public, everything else needs a session, and the team and platform
// pages are wrapped in their role gate. Read from the source because the
// tests run without a DOM.
import { describe, expect, it } from "vitest";

import app from "./App.tsx?raw";

import { navigationFor } from "./lib/navigation";

const protectedStart = app.indexOf("<Route element={<ProtectedLayout />}>");
const adminGate = app.indexOf("<Route element={<RoleGate allow={(r) => r.isPlatformAdmin}><Outlet /></RoleGate>}>");

function routeIndex(path: string): number {
  const index = app.indexOf(`path="${path}"`);
  expect(index, `route ${path} is declared`).toBeGreaterThan(-1);
  return index;
}

describe("route table", () => {
  it.each(["/login", "/register", "/register/candidate", "/register/organisation", "/invitations/accept",
    "/verify-email", "/forgot-password", "/reset-password"])("%s is public", (path) => {
    expect(protectedStart).toBeGreaterThan(-1);
    expect(routeIndex(path)).toBeLessThan(protectedStart);
  });

  it.each(["/dashboard", "/profile", "/cv", "/jobs", "/applications", "/employer/jobs", "/employer/candidates", "/sharing", "/assistant", "/organisation/team", "/settings"])(
    "%s needs a session",
    (path) => expect(routeIndex(path)).toBeGreaterThan(protectedStart),
  );

  it("the document assistant is for candidates", () => {
    expect(app).toContain('path="/assistant" element={<RoleGate allow={(r) => r.isJobSeeker}><AssistantPage /></RoleGate>}');
  });

  it("the candidates page is for employer users", () => {
    expect(app).toContain('path="/employer/candidates" element={<RoleGate allow={isEmployerUser}><EmployerCandidatesPage /></RoleGate>}');
  });

  it("the team page is for organisation administrators", () => {
    expect(app).toContain('path="/organisation/team" element={<RoleGate allow={canManageTeam}><TeamPage /></RoleGate>}');
  });

  it.each(["/admin", "/admin/organisations", "/admin/users", "/admin/audit"])("%s is behind the platform-admin gate", (path) => {
    expect(adminGate).toBeGreaterThan(protectedStart);
    const index = routeIndex(path);
    expect(index).toBeGreaterThan(adminGate);
    expect(index).toBeLessThan(app.indexOf("</Route>", adminGate));
  });

  it("every sidebar link has a route", () => {
    const all = [
      navigationFor({ roles: ["job_seeker", "platform_admin"], organizations: [{ id: 1, name: "A", role: "company_admin", membership_status: "active", is_active: true, is_verified: true, can_manage_jobs: true }] }, false),
    ].flatMap((n) => n.sections.flatMap((s) => s.items.map((i) => i.to)));
    expect(all.length).toBeGreaterThan(10);
    for (const to of all) routeIndex(to);
  });

  it("unknown paths go to the dashboard (which needs a session)", () => {
    expect(app).toContain('<Route path="*" element={<Navigate to="/dashboard" replace />} />');
  });
});

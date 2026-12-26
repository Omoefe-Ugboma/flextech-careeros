// @vitest-environment jsdom
// Protected routes and role gates, rendered through the real App routes.
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import App from "../App";
import { AuthContext, type AuthContextType } from "../context/auth-context";
import type { Workspace } from "../lib/employerJobs";
import { mockApi, SYNTHETIC_USER, workspaces } from "../test/render";

const NOT_AVAILABLE = "This page is not available to your account";

function openApp(path: string, user = SYNTHETIC_USER as AuthContextType["user"], workspace?: Workspace) {
  window.history.pushState({}, "", path);
  mockApi({
    "GET /api/v1/me/workspace": workspace ? { status: 200, data: workspace } : { status: 500 },
    "GET /api/v1/me/notifications": { status: 200, data: { items: [], unread_count: 0 } },
  });
  const auth: AuthContextType = {
    user, isAuthenticated: Boolean(user), isLoading: false, notice: null,
    login: async () => undefined, logout: async () => undefined, reloadUser: async () => undefined,
  };
  return render(<AuthContext.Provider value={auth}><App /></AuthContext.Provider>);
}

describe("protected routes", () => {
  it.each(["/dashboard", "/cv", "/employer/jobs", "/admin", "/organisation/team"])(
    "sends a signed-out visitor from %s to sign in, keeping the page to return to",
    async (path) => {
      openApp(path, null);
      expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
      expect(window.location.pathname).toBe("/login");
      expect(new URLSearchParams(window.location.search).get("next")).toBe(path);
    },
  );

  it("shows a loading state while the session is being resolved", () => {
    window.history.pushState({}, "", "/dashboard");
    const auth: AuthContextType = {
      user: null, isAuthenticated: false, isLoading: true, notice: null,
      login: async () => undefined, logout: async () => undefined, reloadUser: async () => undefined,
    };
    const { container } = render(<AuthContext.Provider value={auth}><App /></AuthContext.Provider>);
    expect(screen.queryByRole("heading", { name: "Sign in" })).not.toBeInTheDocument();
    expect(container.querySelector(".content")).not.toBeNull();
  });
});

describe("role gates", () => {
  it.each([
    ["candidate", "/admin", workspaces.candidate()],
    ["candidate", "/organisation/team", workspaces.candidate()],
    ["candidate", "/employer/candidates", workspaces.candidate()],
    ["recruiter", "/organisation/team", workspaces.recruiter()],
    ["recruiter", "/admin/users", workspaces.recruiter()],
    ["company admin", "/admin/audit", workspaces.companyAdmin()],
    ["company admin", "/assistant", workspaces.companyAdmin()],
    ["platform admin", "/organisation/team", workspaces.platformAdmin()],
  ])("a %s cannot open %s", async (_role, path, workspace) => {
    openApp(path, SYNTHETIC_USER, workspace);
    expect(await screen.findByText(NOT_AVAILABLE)).toBeInTheDocument();
  });

  it.each([
    ["company admin", "/organisation/team", workspaces.companyAdmin()],
    ["recruiter", "/employer/candidates", workspaces.recruiter()],
    ["candidate", "/assistant", workspaces.candidate()],
  ])("a %s can open %s", async (_role, path, workspace) => {
    openApp(path, SYNTHETIC_USER, workspace);
    // The page itself loads (lazily); the gate never shows its refusal.
    await screen.findAllByRole("heading");
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText(NOT_AVAILABLE)).not.toBeInTheDocument();
  });

  it("a platform admin can open /admin (the page asks the server for metrics)", async () => {
    openApp("/admin", SYNTHETIC_USER, workspaces.platformAdmin());
    // Metrics are not faked here, so the page shows its own error state.
    expect(await screen.findByText("Overview unavailable")).toBeInTheDocument();
    expect(screen.queryByText(NOT_AVAILABLE)).not.toBeInTheDocument();
  });

  it("shows the page when the workspace cannot be loaded (the server decides)", async () => {
    openApp("/admin", SYNTHETIC_USER, undefined);
    expect(await screen.findByText("Overview unavailable")).toBeInTheDocument();
    expect(screen.queryByText(NOT_AVAILABLE)).not.toBeInTheDocument();
  });
});

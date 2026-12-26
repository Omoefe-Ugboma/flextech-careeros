// Component-test helpers: render a page with the app's providers and a
// fake API server. Use in files marked `// @vitest-environment jsdom`.
//
//   const server = mockApi({ "GET /api/v1/me/workspace": { status: 200, data: ws } });
//   renderPage(<TeamPage />, { roles: adminRoles(7) });
//   expect(server.calls("POST /api/v1/...")).toHaveLength(1);

import { cleanup, render, type RenderResult } from "@testing-library/react";
import { AxiosError, AxiosHeaders, type InternalAxiosRequestConfig } from "axios";
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach } from "vitest";

import ToastProvider from "../components/ui/ToastProvider";
import { AuthContext, type AuthContextType } from "../context/auth-context";
import { WorkspaceContext, type WorkspaceState } from "../context/workspace-context";
import api from "../lib/api";
import type { Workspace, WorkspaceOrganization } from "../lib/employerJobs";
import { summariseRoles } from "../lib/roles";
import type { User } from "../types/auth";
import { fakeServer, type Call, type Reply } from "./fakes";

afterEach(() => cleanup());

export const SYNTHETIC_USER: User = {
  id: 1,
  email: "casey.candidate@example.com",
  full_name: "Casey Candidate",
  is_active: true,
  is_verified: true,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

export function org(id: number, role: "company_admin" | "recruiter", overrides: Partial<WorkspaceOrganization> = {}): WorkspaceOrganization {
  return {
    id,
    name: `Northwind Synthetic ${id}`,
    role,
    membership_status: "active",
    is_verified: true,
    is_active: true,
    can_manage_jobs: true,
    ...overrides,
  };
}

export const workspaces = {
  candidate: (): Workspace => ({ roles: ["job_seeker"], organizations: [] }),
  companyAdmin: (orgId = 7): Workspace => ({ roles: [], organizations: [org(orgId, "company_admin")] }),
  recruiter: (orgId = 7): Workspace => ({ roles: [], organizations: [org(orgId, "recruiter")] }),
  platformAdmin: (): Workspace => ({ roles: ["platform_admin"], organizations: [] }),
};

type Handler = Reply | ((call: Call) => Reply);

// Routes are "METHOD /path" with the query string ignored; ":param"
// segments match anything. Unmatched requests answer 404 and are listed
// in `unmatched` so a test can assert none happened.
export function mockApi(routes: Record<string, Handler>) {
  const compiled = Object.entries(routes).map(([key, handler]) => {
    const [method, path] = key.split(" ");
    const pattern = new RegExp("^" + path.replace(/:[a-zA-Z_]+/g, "[^/]+") + "$");
    return { method: method.toUpperCase(), pattern, handler };
  });
  const unmatched: string[] = [];
  const server = fakeServer((call) => {
    const method = (call.config.method ?? "get").toUpperCase();
    const path = call.url.split("?")[0];
    const route = compiled.find((r) => r.method === method && r.pattern.test(path));
    if (!route) {
      unmatched.push(`${method} ${path}`);
      return { status: 404, data: { detail: "Not found (no fake route)." } };
    }
    return typeof route.handler === "function" ? route.handler(call) : route.handler;
  });
  api.defaults.adapter = server.adapter;
  return {
    unmatched,
    all: server.calls,
    calls(key: string): Call[] {
      const [method, path] = key.split(" ");
      const pattern = new RegExp("^" + path.replace(/:[a-zA-Z_]+/g, "[^/]+") + "$");
      return server.calls.filter(
        (c) => (c.config.method ?? "get").toUpperCase() === method && pattern.test(c.url.split("?")[0]),
      );
    },
    body(call: Call): unknown {
      const data = call.config.data;
      return typeof data === "string" ? JSON.parse(data) : data;
    },
  };
}

interface RenderOptions {
  user?: User | null;
  workspace?: Workspace;
  workspaceFailed?: boolean;
  // The URL to open, and the route pattern the element is mounted at.
  route?: string;
  path?: string;
  auth?: Partial<AuthContextType>;
  extraRoutes?: ReactNode;
}

export function renderPage(ui: ReactElement, options: RenderOptions = {}): RenderResult {
  const user = options.user === undefined ? SYNTHETIC_USER : options.user;
  const workspace = options.workspace ?? workspaces.candidate();
  const roles = options.workspaceFailed ? null : summariseRoles(workspace);
  const auth: AuthContextType = {
    user,
    isAuthenticated: Boolean(user),
    isLoading: false,
    notice: null,
    login: async () => undefined,
    logout: async () => undefined,
    reloadUser: async () => undefined,
    ...options.auth,
  };
  const ws: WorkspaceState = {
    workspace: options.workspaceFailed ? null : workspace,
    roles,
    workspaceFailed: Boolean(options.workspaceFailed),
    showSeeker: roles ? roles.isJobSeeker : true,
    showEmployer: roles ? roles.adminOrganizations.length + roles.recruiterOrganizations.length > 0 : true,
    unreadCount: 0,
    refreshNotifications: () => undefined,
  };
  const route = options.route ?? "/";
  const path = options.path ?? "*";
  return render(
    <AuthContext.Provider value={auth}>
      <WorkspaceContext.Provider value={ws}>
        <ToastProvider>
          <MemoryRouter initialEntries={[route]}>
            <Routes>
              <Route path={path} element={ui} />
              <Route path="/login" element={<p>Login page</p>} />
              {options.extraRoutes}
            </Routes>
          </MemoryRouter>
        </ToastProvider>
      </WorkspaceContext.Provider>
    </AuthContext.Provider>,
  );
}

// An axios error as the API returns it (for mocked context functions).
export function httpError(status: number, detail: unknown = "Request failed."): Error {
  const config = { headers: new AxiosHeaders() } as InternalAxiosRequestConfig;
  return new AxiosError("Request failed", String(status), config, {}, {
    status,
    statusText: "",
    data: { detail },
    headers: {},
    config,
  });
}

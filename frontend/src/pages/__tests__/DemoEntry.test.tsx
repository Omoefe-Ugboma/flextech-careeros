// @vitest-environment jsdom
// Exploring the demo: the choice on the sign-in page and the view-only notice.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import DemoNotice from "../../components/layout/DemoNotice";
import { AuthContext, type AuthContextType } from "../../context/auth-context";
import api from "../../lib/api";
import { resetPublicConfigForTests } from "../../lib/publicConfig";
import { mockApi } from "../../test/render";
import LoginPage from "../LoginPage";

const PERSONAS = [
  { id: "candidate", name: "Amara Vossbury", title: "Experienced candidate", description: "Matches." },
  { id: "recruiter", name: "Idris Fenmoor", title: "Recruiter", description: "Job adverts." },
];

function config(extra: object) {
  return { status: 200, data: { data_mode: "demo", cv_upload_acknowledgement: "synthetic_data", privacy_notice: null, ...extra } };
}

function open(extra: object, login: AuthContextType["login"] = async () => undefined) {
  mockApi({ "GET /api/v1/config": config(extra) });
  const auth: AuthContextType = { user: null, isAuthenticated: false, isLoading: false, notice: null, login, logout: async () => undefined, reloadUser: async () => undefined };
  render(
    <AuthContext.Provider value={auth}>
      <MemoryRouter initialEntries={["/login?next=%2Fsettings"]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="*" element={<p>signed in</p>} />
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

afterEach(() => resetPublicConfigForTests());

describe("explore the demo", () => {
  it("is not offered while the server has it switched off", async () => {
    for (const extra of [{}, { demo_personas: [] }]) {
      open(extra);
      await waitFor(() => expect(screen.getAllByLabelText("Password").length).toBeGreaterThan(0));
      expect(screen.queryByText("Explore the demo")).toBeNull();
      resetPublicConfigForTests();
    }
  });

  it("opens the chosen person without a password", async () => {
    const login = vi.fn(async () => undefined);
    open({ demo_personas: PERSONAS }, login);
    await userEvent.click(await screen.findByRole("button", { name: /Recruiter/ }));
    expect(login).toHaveBeenCalledExactlyOnceWith({ persona: "recruiter" });
    expect(await screen.findByText("signed in")).toBeInTheDocument();
  });

  it("says so when it cannot be opened, and lets the visitor try again", async () => {
    open({ demo_personas: PERSONAS }, async () => {
      throw new Error("no");
    });
    const choice = await screen.findByRole("button", { name: /Experienced candidate/ });
    await userEvent.click(choice);
    expect(await screen.findByText(/demo is not available right now/)).toBeInTheDocument();
    expect(choice).toBeEnabled();
  });
});

describe("the view-only notice", () => {
  it("names the fictional person and explains a refused change", async () => {
    mockApi({
      "POST /api/v1/anything": { status: 403, data: { detail: "View-only.", code: "demo_view_only" } },
      "POST /api/v1/other": { status: 403, data: { detail: "No.", code: "forbidden" } },
    });
    const leave = vi.fn();
    render(<DemoNotice name="Amara Vossbury" onLeave={leave} />);
    expect(screen.getByRole("status")).toHaveTextContent("exploring the demo as Amara Vossbury, a fictional person");
    await expect(api.post("/api/v1/other")).rejects.toThrow();
    expect(screen.getByRole("status")).toHaveTextContent("exploring the demo");
    await expect(api.post("/api/v1/anything")).rejects.toThrow();
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("nothing was changed"));
    await userEvent.click(screen.getByRole("button", { name: "Leave the demo" }));
    expect(leave).toHaveBeenCalledOnce();
  });
});

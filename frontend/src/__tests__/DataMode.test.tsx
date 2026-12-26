// @vitest-environment jsdom
// Release controls in the browser: the demo banner and the CV upload
// acknowledgement follow the BACKEND's data mode (GET /api/v1/config).
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { AuthContext, type AuthContextType } from "../context/auth-context";
import { resetPublicConfigForTests, showDemoBanner } from "../lib/publicConfig";
import CVPage from "../pages/CVPage";
import { mockApi, renderPage } from "../test/render";

const BANNER = "Free to explore. CareerOS is a demonstration with fictional people, jobs and CVs. Please don't enter a real CV or personal details.";
// The first words are in bold, so the text spans two elements.
const isBanner = (_: string, element: Element | null) => element?.getAttribute("role") === "note" && element.textContent === BANNER;
const DEMO = { status: 200, data: { data_mode: "demo", cv_upload_acknowledgement: "synthetic_data", privacy_notice: null } };
const LIVE = {
  status: 200,
  data: {
    data_mode: "live",
    cv_upload_acknowledgement: "privacy_notice:2027-01",
    privacy_notice: { url: "https://example.com/privacy", version: "2027-01" },
  },
};

afterEach(() => {
  resetPublicConfigForTests();
  vi.unstubAllEnvs();
});

function openSignIn(config: unknown) {
  window.history.pushState({}, "", "/login");
  mockApi({ "GET /api/v1/config": config as never });
  const auth: AuthContextType = {
    user: null, isAuthenticated: false, isLoading: false, notice: null,
    login: async () => undefined, logout: async () => undefined, reloadUser: async () => undefined,
  };
  return render(<AuthContext.Provider value={auth}><App /></AuthContext.Provider>);
}

describe("demo banner", () => {
  it("is shown when the backend reports demo mode", async () => {
    openSignIn(DEMO);
    expect(await screen.findByText(isBanner)).toBeInTheDocument();
  });

  it("is replaced by the privacy notice only when the backend reports live mode", async () => {
    vi.stubEnv("VITE_DEMO_MODE", "false");
    openSignIn(LIVE);
    const link = await screen.findByRole("link", { name: "privacy notice" });
    expect(link).toHaveAttribute("href", "https://example.com/privacy");
    expect(screen.queryByText(isBanner)).toBeNull();
  });

  it("stays when the configuration cannot be loaded (fails safe)", async () => {
    openSignIn({ status: 500 });
    expect(await screen.findByText(isBanner)).toBeInTheDocument();
  });

  it("stays in live mode when the build asks for it: a build flag can add the banner, never remove it", async () => {
    vi.stubEnv("VITE_DEMO_MODE", "true");
    openSignIn(LIVE);
    await waitFor(() => expect(screen.getByText(isBanner)).toBeInTheDocument());
  });

  it("decision table", () => {
    const loaded = (mode: "demo" | "live") => ({ status: "loaded" as const, config: { ...DEMO.data, data_mode: mode } });
    expect(showDemoBanner({ status: "loading" }, undefined)).toBe(true);
    expect(showDemoBanner({ status: "error" }, "false")).toBe(true);
    expect(showDemoBanner(loaded("demo"), "false")).toBe(true);
    expect(showDemoBanner(loaded("live"), "true")).toBe(true);
    expect(showDemoBanner(loaded("live"), undefined)).toBe(false);
  });
});

const candidate = { id: 7, user_id: 1, full_name: "Casey Candidate", email: "casey.candidate@example.com" };
const processed = {
  id: 12, candidate_id: 7, original_filename: "synthetic.pdf", stored_filename: "x.pdf", file_type: "pdf",
  file_size: 100, processing_status: "processed", processing_failure_reason: null, extracted_data: {},
  approved_data: null, review_status: "pending_review", reviewed_at: null, created_at: "2026-12-21T10:00:00Z",
  is_active: false,
};

function openUpload(config: unknown) {
  const server = mockApi({
    "GET /api/v1/config": config as never,
    "GET /api/v1/candidates/me": { status: 200, data: candidate },
    "GET /api/v1/candidates/me/cvs": { status: 200, data: [] },
    "POST /api/v1/candidates/:id/cv": { status: 201, data: processed },
  });
  renderPage(<CVPage />);
  return server;
}

async function chooseFile() {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  await userEvent.setup().upload(input, new File(["%PDF-1.4 synthetic"], "synthetic.pdf", { type: "application/pdf" }));
}

describe("CV upload acknowledgement", () => {
  it("demo: uploading needs the synthetic-data confirmation, which is sent to the API", async () => {
    const server = openUpload(DEMO);
    const box = await screen.findByRole("checkbox", { name: /synthetic test data only/ });
    expect(screen.getByRole("button", { name: "Upload CV" })).toBeDisabled();

    await userEvent.setup().click(box);
    expect(screen.getByRole("button", { name: "Upload CV" })).toBeEnabled();
    await chooseFile();

    await waitFor(() => expect(server.calls("POST /api/v1/candidates/:id/cv")).toHaveLength(1));
    const form = server.calls("POST /api/v1/candidates/:id/cv")[0].config.data as FormData;
    expect(form.get("data_acknowledgement")).toBe("synthetic_data");
  });

  it("live: the confirmation links the current privacy notice and sends its version", async () => {
    const server = openUpload(LIVE);
    const box = await screen.findByRole("checkbox", { name: /privacy notice.*version 2027-01/ });
    expect(screen.getAllByRole("link", { name: "privacy notice" })[0]).toHaveAttribute("href", "https://example.com/privacy");

    await userEvent.setup().click(box);
    await chooseFile();

    await waitFor(() => expect(server.calls("POST /api/v1/candidates/:id/cv")).toHaveLength(1));
    const form = server.calls("POST /api/v1/candidates/:id/cv")[0].config.data as FormData;
    expect(form.get("data_acknowledgement")).toBe("privacy_notice:2027-01");
  });

  it("pauses uploads when the configuration cannot be loaded", async () => {
    const server = openUpload({ status: 500 });
    expect(await screen.findByText(/uploads are paused/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload CV" })).toBeDisabled();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(server.calls("POST /api/v1/candidates/:id/cv")).toHaveLength(0);
  });
});

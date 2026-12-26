// @vitest-environment jsdom
// Registration conditions, two-step sign-in, the changed notice and CVs
// that are read after the upload. The server enforces all of them.
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../../App";
import SecondFactorCard from "../../components/account/SecondFactorCard";
import { AuthContext, type AuthContextType } from "../../context/auth-context";
import { resetPublicConfigForTests } from "../../lib/publicConfig";
import { mockApi, renderPage, SYNTHETIC_USER } from "../../test/render";
import CVPage from "../CVPage";
import CandidateRegisterPage from "../CandidateRegisterPage";
import InvitationAcceptPage from "../InvitationAcceptPage";
import OrganisationRegisterPage from "../OrganisationRegisterPage";
import RegistrationInvitationsCard from "../admin/RegistrationInvitationsCard";

const NOTICE = { url: "https://example.com/privacy", version: "2027-01" };
const PASSWORD = "Blue-kettle-orbit-71";
const LOOKUP = "POST /api/v1/auth/registration-invitation/lookup";

function config(extra: object = {}) {
  return { status: 200, data: { data_mode: "demo", cv_upload_acknowledgement: "synthetic_data", privacy_notice: null, registration: "open", ...extra } };
}

afterEach(() => {
  resetPublicConfigForTests();
  vi.useRealTimers();
});

async function fillCandidate(user: ReturnType<typeof userEvent.setup>, email?: string) {
  await user.type(await screen.findByLabelText(/full name/i), "Synthetic Guest");
  if (email) await user.type(screen.getByLabelText(/email/i), email);
  await user.type(screen.getByLabelText(/^password/i), PASSWORD);
  await user.type(screen.getByLabelText(/confirm/i), PASSWORD);
}

describe("registering", () => {
  const REGISTER = "POST /api/v1/auth/register";
  const accepted = { status: 202, data: { message: "ok", email_sent: true } };

  it("is unchanged on an open deployment without a notice", async () => {
    const server = mockApi({ "GET /api/v1/config": config(), [REGISTER]: accepted });
    renderPage(<CandidateRegisterPage />, { user: null });
    const user = userEvent.setup();
    await fillCandidate(user, "guest@example.com");
    expect(screen.queryByRole("checkbox")).toBeNull();
    await user.click(screen.getByRole("button", { name: /create/i }));
    await screen.findByText("Check your email");
    expect(server.body(server.calls(REGISTER)[0])).toEqual({ full_name: "Synthetic Guest", email: "guest@example.com", password: PASSWORD });
  });

  it("asks for the notice and sends the version that was accepted", async () => {
    const server = mockApi({ "GET /api/v1/config": config({ privacy_notice: NOTICE }), [REGISTER]: accepted });
    renderPage(<CandidateRegisterPage />, { user: null });
    const user = userEvent.setup();
    await fillCandidate(user, "guest@example.com");
    await user.click(screen.getByRole("button", { name: /create/i }));
    expect(await screen.findByText("Read and accept the privacy notice to continue.")).toBeInTheDocument();
    expect(server.calls(REGISTER)).toHaveLength(0);
    expect(screen.getByRole("link", { name: "privacy notice" })).toHaveAttribute("href", NOTICE.url);
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /create/i }));
    await screen.findByText("Check your email");
    expect(server.body(server.calls(REGISTER)[0])).toMatchObject({ privacy_notice_version: "2027-01" });
  });

  it("shows no form without an invitation when registration is by invitation", async () => {
    mockApi({ "GET /api/v1/config": config({ registration: "invited" }) });
    renderPage(<CandidateRegisterPage />, { user: null });
    expect(await screen.findByText(/open by invitation only/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/^password/i)).toBeNull();
  });

  it("fixes the invited address and sends the invitation", async () => {
    const server = mockApi({
      "GET /api/v1/config": config({ registration: "invited" }),
      [LOOKUP]: { status: 200, data: { email: "guest@example.com", kind: "candidate" } },
      [REGISTER]: accepted,
    });
    renderPage(<CandidateRegisterPage />, { user: null, route: "/register/candidate?invitation=TOKEN-1" });
    const user = userEvent.setup();
    const email = await screen.findByLabelText(/email/i);
    expect(email).toHaveValue("guest@example.com");
    expect(email).toHaveAttribute("readonly");
    await fillCandidate(user);
    await user.click(screen.getByRole("button", { name: /create/i }));
    await screen.findByText("Check your email");
    expect(server.body(server.calls(LOOKUP)[0])).toEqual({ token: "TOKEN-1" });
    expect(server.body(server.calls(REGISTER)[0])).toMatchObject({ email: "guest@example.com", invitation_token: "TOKEN-1" });
  });

  it("explains an unusable invitation and one for the other kind of account", async () => {
    mockApi({
      "GET /api/v1/config": config({ registration: "invited" }),
      [LOOKUP]: { status: 403, data: { detail: "Registration is by invitation. Ask for a new one.", code: "registration_invitation_required" } },
    });
    const first = renderPage(<CandidateRegisterPage />, { user: null, route: "/?invitation=OLD" });
    expect(await screen.findByText(/Ask for a new one/)).toBeInTheDocument();
    first.unmount();
    mockApi({
      "GET /api/v1/config": config({ registration: "invited" }),
      [LOOKUP]: { status: 200, data: { email: "guest@example.com", kind: "candidate" } },
    });
    renderPage(<OrganisationRegisterPage />, { user: null, route: "/?invitation=TOKEN-1" });
    expect(await screen.findByText(/for another type of account/)).toBeInTheDocument();
  });

  it("asks an invited recruiter for the notice too", async () => {
    const server = mockApi({
      "GET /api/v1/config": config({ privacy_notice: NOTICE }),
      "POST /api/v1/invitations/lookup": { status: 200, data: { organization_name: "Acme", email: "rita@example.com", role: "recruiter", expires_at: "2027-01-01T00:00:00Z", account_exists: false } },
      "POST /api/v1/invitations/accept-new": { status: 201, data: { message: "Welcome", organization_id: 1, role: "recruiter" } },
    });
    renderPage(<InvitationAcceptPage />, { user: null, route: "/invitations/accept?token=TEAM" });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/full name/i), "Rita Recruiter");
    await user.type(screen.getByLabelText(/^password/i), PASSWORD);
    await user.type(screen.getByLabelText(/confirm/i), PASSWORD);
    const submit = screen.getAllByRole("button").find((b) => b.getAttribute("type") === "submit")!;
    await user.click(submit);
    expect(await screen.findByText("Read and accept the privacy notice to continue.")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox"));
    await user.click(submit);
    await waitFor(() => expect(server.calls("POST /api/v1/invitations/accept-new")).toHaveLength(1));
    expect(server.body(server.calls("POST /api/v1/invitations/accept-new")[0])).toMatchObject({ privacy_notice_version: "2027-01" });
  });
});

describe("after signing in", () => {
  it("asks for a changed notice on the team invitation page too", async () => {
    mockApi({
      "GET /api/v1/config": config({ privacy_notice: NOTICE }),
      "POST /api/v1/invitations/lookup": { status: 200, data: { organization_name: "Acme", email: SYNTHETIC_USER.email, role: "recruiter", expires_at: "2027-01-01T00:00:00Z", account_exists: true } },
    });
    renderPage(<InvitationAcceptPage />, { user: { ...SYNTHETIC_USER, privacy_notice_due: true }, route: "/invitations/accept?token=TEAM" });
    expect(await screen.findByRole("button", { name: "Accept and continue" })).toBeInTheDocument();
  });

  function openApp(due: object, reloadUser = vi.fn(async () => undefined), routes = {}) {
    window.history.pushState({}, "", "/dashboard");
    const server = mockApi({ "GET /api/v1/config": config({ privacy_notice: NOTICE }), ...routes });
    const auth: AuthContextType = {
      user: { ...SYNTHETIC_USER, ...due }, isAuthenticated: true, isLoading: false, notice: null,
      login: async () => undefined, logout: async () => undefined, reloadUser,
    };
    render(<AuthContext.Provider value={auth}><App /></AuthContext.Provider>);
    return { server, reloadUser };
  }

  it("asks for the code before anything else, and again if it is wrong", async () => {
    let right = false;
    const { server, reloadUser } = openApp({ second_factor_due: true, privacy_notice_due: true }, undefined, {
      "POST /api/v1/auth/second-factor/verify": () => (right ? { status: 204, data: "" } : { status: 400, data: { detail: "That code is not correct, or was already used." } }),
    });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Code"), "111111");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText(/That code is not correct/)).toBeInTheDocument();
    expect(reloadUser).not.toHaveBeenCalled();
    right = true;
    await user.type(screen.getByLabelText("Code"), "222222");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(reloadUser).toHaveBeenCalledOnce());
    // Nothing behind the code was even requested.
    expect(server.all.map((c) => c.url).filter((u) => !/second-factor|config/.test(u))).toEqual([]);
  });

  it("asks for a changed notice, and still offers the person's data and deletion", async () => {
    const { server, reloadUser } = openApp({ privacy_notice_due: true }, undefined, {
      "POST /api/v1/account/privacy-notice": { status: 204, data: "" },
      "GET /api/v1/account/deletion": { status: 200, data: { status: "none", requested_at: null, scheduled_for: null, grace_days: 30, can_request: true, blocked_reason: null } },
    });
    const user = userEvent.setup();
    const accept = await screen.findByRole("button", { name: "Accept and continue" });
    expect(accept).toBeDisabled();
    expect(screen.getByRole("button", { name: "Download my data" })).toBeEnabled();
    expect(await screen.findByRole("button", { name: "Delete my account" })).toBeEnabled();
    await user.click(await screen.findByRole("checkbox"));
    await user.click(accept);
    await waitFor(() => expect(reloadUser).toHaveBeenCalledOnce());
    expect(server.body(server.calls("POST /api/v1/account/privacy-notice")[0])).toEqual({ version: "2027-01" });
  });
});

describe("two-step sign-in in Settings", () => {
  const URL = "/api/v1/auth/second-factor";

  it("is not shown to people it is not for", async () => {
    const server = mockApi({ [`GET ${URL}`]: { status: 200, data: { enabled: false, available: false, required: false, recovery_codes_left: 0 } } });
    renderPage(<SecondFactorCard />);
    await waitFor(() => expect(server.calls(`GET ${URL}`)).toHaveLength(1));
    expect(screen.queryByText("Two-step sign-in")).toBeNull();
  });

  it("is set up with the password, the key and a first code", async () => {
    let enabled = false;
    mockApi({
      [`GET ${URL}`]: () => ({ status: 200, data: { enabled, available: true, required: true, recovery_codes_left: enabled ? 10 : 0 } }),
      [`POST ${URL}/setup`]: { status: 200, data: { key: "ABCDEFGHIJKLMNOP", uri: "otpauth://totp/x?secret=ABCDEFGHIJKLMNOP" } },
      [`POST ${URL}/confirm`]: () => {
        enabled = true;
        return { status: 200, data: { recovery_codes: ["AAAA-1111", "BBBB-2222"] } };
      },
    });
    renderPage(<SecondFactorCard />);
    const user = userEvent.setup();
    expect(await screen.findByText(/stays closed to you/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Set up two-step sign-in" }));
    await user.type(screen.getByLabelText("Your password"), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByLabelText("Setup key")).toHaveTextContent("ABCD EFGH IJKL MNOP");
    await user.type(screen.getByLabelText("Code from your app"), "123456");
    await user.click(screen.getByRole("button", { name: "Turn on" }));
    const codes = await screen.findByRole("list", { name: "Recovery codes" });
    expect(within(codes).getAllByRole("listitem")).toHaveLength(2);
    expect(await screen.findByText("10 recovery codes left")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull(); // required here
    await user.click(screen.getByRole("button", { name: "I have saved them" }));
    expect(screen.queryByText("AAAA-1111")).toBeNull();
  });
});

describe("registration invitations", () => {
  const URL = "/api/v1/admin/registration-invitations";

  it("are sent, listed and withdrawn", async () => {
    const row = { id: 4, email: "guest@example.com", kind: "candidate", status: "pending", created_at: "2026-12-26T10:00:00Z", expires_at: "2027-01-02T10:00:00Z" };
    let rows: object[] = [];
    const server = mockApi({
      "GET /api/v1/config": config({ registration: "invited" }),
      [`GET ${URL}`]: () => ({ status: 200, data: rows }),
      [`POST ${URL}`]: () => {
        rows = [row];
        return { status: 201, data: { ...row, email_sent: false } };
      },
      [`DELETE ${URL}/4`]: () => {
        rows = [{ ...row, status: "revoked" }];
        return { status: 200, data: rows[0] };
      },
    });
    renderPage(<RegistrationInvitationsCard />);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email address"), "Guest@example.com");
    await user.click(screen.getByRole("button", { name: "Send invitation" }));
    expect(await screen.findByText(/could not be sent/)).toBeInTheDocument(); // never claims a failed email went out
    expect(server.body(server.calls(`POST ${URL}`)[0])).toEqual({ email: "guest@example.com", kind: "candidate" });
    await user.click(await screen.findByRole("button", { name: /Withdraw/ }));
    expect(await screen.findByText("Withdrawn")).toBeInTheDocument();
  });

  it("are not offered while registration is open", async () => {
    const server = mockApi({ "GET /api/v1/config": config() });
    renderPage(<RegistrationInvitationsCard />);
    await waitFor(() => expect(server.calls("GET /api/v1/config")).toHaveLength(1));
    expect(screen.queryByText("Registration invitations")).toBeNull();
  });
});

describe("a CV that is read after the upload", () => {
  it("is followed until it is finished", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const document = {
      id: 12, candidate_id: 7, original_filename: "synthetic.pdf", stored_filename: "x.pdf", file_type: "pdf", file_size: 100,
      processing_status: "uploaded", processing_failure_reason: null, extracted_data: null, approved_data: null,
      review_status: "pending_review", reviewed_at: null, created_at: "2026-12-26T10:00:00Z", is_active: false,
    };
    let status = "uploaded";
    const server = mockApi({
      "GET /api/v1/config": config(),
      "GET /api/v1/candidates/me": { status: 200, data: { id: 7, user_id: 1, full_name: "Casey Candidate", email: "casey.candidate@example.com" } },
      "GET /api/v1/candidates/me/cvs": () => ({ status: 200, data: [{ ...document, processing_status: status, extracted_data: status === "processed" ? {} : null }] }),
    });
    renderPage(<CVPage />);
    expect((await screen.findAllByText("Waiting to be read")).length).toBeGreaterThan(0);
    const first = server.calls("GET /api/v1/candidates/me/cvs").length;
    await act(() => vi.advanceTimersByTimeAsync(4100));
    expect(server.calls("GET /api/v1/candidates/me/cvs").length).toBe(first + 1);
    status = "processed";
    await act(() => vi.advanceTimersByTimeAsync(4100));
    expect(await screen.findByText(/Your CV has been read/)).toBeInTheDocument();
    const settled = server.calls("GET /api/v1/candidates/me/cvs").length;
    await act(() => vi.advanceTimersByTimeAsync(12000));
    expect(server.calls("GET /api/v1/candidates/me/cvs").length).toBe(settled); // stops asking
  });
});

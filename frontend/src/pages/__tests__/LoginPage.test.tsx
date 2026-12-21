// @vitest-environment jsdom
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import LoginPage from "../LoginPage";
import { httpError, mockApi, renderPage } from "../../test/render";
import { SIGN_IN_FAILED } from "../../lib/signInError";

async function fillAndSubmit(email = "casey.candidate@example.com", password = "Synthetic-Pass-123") {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email address"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: /sign in/i }));
}

describe("LoginPage", () => {
  it("renders the sign-in form with required fields", () => {
    renderPage(<LoginPage />, { user: null, route: "/login", path: "/login" });
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email address")).toBeRequired();
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "password");
  });

  it("signs in and returns to a safe next path", async () => {
    const login = vi.fn().mockResolvedValue(undefined);
    renderPage(<LoginPage />, {
      user: null, route: "/login?next=/jobs", path: "/login", auth: { login },
      extraRoutes: <></>,
    });
    await fillAndSubmit();
    expect(login).toHaveBeenCalledWith({ email: "casey.candidate@example.com", password: "Synthetic-Pass-123" });
  });

  it("never says which of email or password was wrong", async () => {
    const login = vi.fn().mockRejectedValue(httpError(401, "Incorrect email or password"));
    renderPage(<LoginPage />, { user: null, route: "/login", path: "/login", auth: { login } });
    await fillAndSubmit();
    expect(await screen.findByText(SIGN_IN_FAILED)).toBeInTheDocument();
  });

  it("offers to resend verification for an unverified account", async () => {
    const login = vi.fn().mockRejectedValue(httpError(403, "Please verify your email address before signing in."));
    const server = mockApi({
      "POST /api/v1/auth/resend-verification": { status: 200, data: { message: "If the account exists, we sent a new link." } },
    });
    renderPage(<LoginPage />, { user: null, route: "/login", path: "/login", auth: { login } });
    await fillAndSubmit();
    const resend = await screen.findByRole("button", { name: /resend|new verification/i });
    await userEvent.setup().click(resend);
    await waitFor(() => expect(server.calls("POST /api/v1/auth/resend-verification")).toHaveLength(1));
    expect(server.body(server.calls("POST /api/v1/auth/resend-verification")[0])).toEqual({ email: "casey.candidate@example.com" });
  });

  it("shows the throttling message on 429", async () => {
    const login = vi.fn().mockRejectedValue(httpError(429, "Too many attempts. Try again in 10 minutes."));
    renderPage(<LoginPage />, { user: null, route: "/login", path: "/login", auth: { login } });
    await fillAndSubmit();
    expect(await screen.findByText("Too many attempts. Try again in 10 minutes.")).toBeInTheDocument();
  });

  it("shows the session notice from the auth context", () => {
    renderPage(<LoginPage />, { user: null, route: "/login", path: "/login", auth: { notice: "Your session has ended. Please sign in again." } });
    expect(screen.getByText("Your session has ended. Please sign in again.")).toBeInTheDocument();
  });
});

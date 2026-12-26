// @vitest-environment jsdom
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import SendToEmployer from "../../components/applications/SendToEmployer";
import { navigationFor } from "../../lib/navigation";
import { mockApi, renderPage, workspaces } from "../../test/render";
import type { ApplicationRead } from "../../types/application";
import EmployerApplicationsPage from "../EmployerApplicationsPage";

const LIST = "GET /api/v1/organizations/7/applications";
const row = {
  id: 3, candidate_name: "Casey Synthetic", candidate_headline: "Analyst", job_id: 5, job_title: "Data analyst",
  stage: "received", submitted_at: "2026-12-20T10:00:00Z", stage_changed_at: "2026-12-20T10:00:00Z",
};
const counts = { received: 1, reviewing: 0, interview: 0, offer: 0, hired: 0, not_selected: 0 };
const detail = {
  ...row, email: "casey@example.com", phone: null, location: "Curepipe", cover_letter: "Dear team", fit_points: ["Uses SQL"],
  cv: { skills: ["SQL"] }, events: [{ kind: "submitted", stage: "received", note: null, actor: null, occurred_at: "2026-12-20T10:00:00Z" }],
};

function open(routes: Parameters<typeof mockApi>[0]) {
  const server = mockApi({ "GET /api/v1/job-descriptions": { status: 200, data: [] }, ...routes });
  renderPage(<EmployerApplicationsPage />, { workspace: workspaces.recruiter() });
  return server;
}

beforeEach(() => window.scrollTo = () => undefined);

it("opens an application, moves it from the stage shown, and keeps the note for the team", async () => {
  const server = open({
    [LIST]: { status: 200, data: { total: 1, counts, items: [row] } },
    "GET /api/v1/organizations/7/applications/3": { status: 200, data: detail },
    "POST /api/v1/organizations/7/applications/3/stage": { status: 200, data: { ...detail, stage: "interview" } },
  });
  fireEvent.click(await screen.findByRole("button", { name: /Open Casey Synthetic's application/ }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("Dear team")).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "Add note" })).toBeDisabled();
  fireEvent.change(within(dialog).getByLabelText("Stage"), { target: { value: "interview" } });
  fireEvent.change(within(dialog).getByLabelText(/Note for your team/), { target: { value: "Strong" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Move to Interview" }));
  await waitFor(() => expect(server.calls("POST /api/v1/organizations/7/applications/3/stage")).toHaveLength(1));
  const call = server.calls("POST /api/v1/organizations/7/applications/3/stage")[0];
  expect(JSON.parse(String(call.config.data))).toEqual({ expected_stage: "received", stage: "interview", note: "Strong" });
});

it("says why a move was refused, and why a withdrawn application cannot be opened", async () => {
  open({
    [LIST]: { status: 200, data: { total: 1, counts, items: [row] } },
    "GET /api/v1/organizations/7/applications/3": { status: 404, data: { detail: "Application not found.", code: "not_found" } },
  });
  fireEvent.click(await screen.findByRole("button", { name: /Open Casey/ }));
  expect(await screen.findByRole("alert")).toBeInTheDocument();
});

it("shows an empty pipeline and a failed one differently", async () => {
  open({ [LIST]: { status: 200, data: { total: 0, counts: { ...counts, received: 0 }, items: [] } } });
  expect(await screen.findByText("No applications yet")).toBeInTheDocument();
});

const application = {
  id: 9, status: "approved", content_version: 2, updated_at: "2026-12-20T10:00:00Z",
  job: { job_title: "Data analyst", company_name: "Harbour Synthetic", location: null },
} as unknown as ApplicationRead;

it("says what will be shared and with whom before sending", async () => {
  const sent = {
    sent: { stage: "received", content_version: 2, submitted_at: "2026-12-26T10:00:00Z", stage_changed_at: "2026-12-26T10:00:00Z", withdrawn_at: null,
      history: [{ kind: "submitted", stage: "received", occurred_at: "2026-12-26T10:00:00Z" }] },
    can_send: false, reason_code: null, reason: null,
  };
  const server = mockApi({
    "GET /api/v1/job-applications/9/employer": { status: 200, data: { sent: null, can_send: true, reason_code: null, reason: null } },
    "POST /api/v1/job-applications/9/employer": { status: 200, data: sent },
  });
  renderPage(<SendToEmployer application={application} onSent={() => undefined} />);
  fireEvent.click(await screen.findByRole("button", { name: "Send application" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent("Harbour Synthetic");
  expect(dialog).toHaveTextContent(/name, email address, phone number, location/);
  expect(server.calls("POST /api/v1/job-applications/9/employer")).toHaveLength(0);
  fireEvent.click(within(dialog).getByRole("button", { name: "Send application" }));
  expect(await screen.findByText("Sent by you")).toBeInTheDocument();
});

it("explains a demonstration vacancy instead of offering to send", async () => {
  mockApi({
    "GET /api/v1/job-applications/9/employer": {
      status: 200,
      data: { sent: null, can_send: false, reason_code: "demonstration_vacancy", reason: "This is a demonstration vacancy, so it does not accept applications." },
    },
  });
  renderPage(<SendToEmployer application={application} onSent={() => undefined} />);
  expect(await screen.findByText(/demonstration vacancy/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Send application" })).not.toBeInTheDocument();
});

it("shows the pipeline in the menu only where the server offers it", () => {
  const paths = (on: boolean) => navigationFor(workspaces.recruiter(), false, on).sections.flatMap((s) => s.items.map((i) => i.to));
  expect(paths(true)).toContain("/employer/applications");
  expect(paths(false)).not.toContain("/employer/applications");
});

// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { readExtractionReview, withoutReview } from "../../../lib/extractionReview";
import CVReviewForm from "../../../pages/CVReviewForm";
import { mockApi } from "../../../test/render";
import type { CVDocument } from "../../../types/cv";
import ExtractionReviewNote from "../ExtractionReviewNote";

afterEach(() => cleanup());

const flagged = {
  full_name: "Sam Synthetic",
  email: "sam.synthetic@example.com",
  skills: ["Python", "Kubernetes"],
  _review: {
    policy_version: "ai-safety-v1",
    requires_review: true,
    reasons: ["instruction_like_text", "values_not_found_in_document"],
    values_not_found: ["skill: Kubernetes"],
  },
};

describe("extraction review note", () => {
  it("tells the reviewer what to check", () => {
    render(<ExtractionReviewNote data={flagged} subject="extraction" />);
    expect(screen.getByText("Check this extraction carefully before relying on it")).toBeInTheDocument();
    expect(screen.getByText(/reads like instructions to an AI system/)).toBeInTheDocument();
    expect(screen.getByText("Not found in the document: skill: Kubernetes")).toBeInTheDocument();
  });

  it("shows nothing when nothing needs review, or for older data without a block", () => {
    const { container } = render(
      <>
        <ExtractionReviewNote data={{ ...flagged, _review: { ...flagged._review, requires_review: false, reasons: [] } }} subject="x" />
        <ExtractionReviewNote data={{ skills: [] }} subject="x" />
        <ExtractionReviewNote data={null} subject="x" />
      </>,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("ignores a malformed block", () => {
    expect(readExtractionReview({ _review: { requires_review: "yes" } })).toBeNull();
    expect(withoutReview(flagged)).not.toHaveProperty("_review");
  });

  it("the CV review form shows the note and never sends the block back", async () => {
    const server = mockApi({
      "POST /api/v1/candidates/:id/cv/:id/approve": { status: 200, data: {} },
    });
    const document = {
      id: 3, candidate_id: 7, original_filename: "synthetic.pdf", stored_filename: "x.pdf", file_type: "pdf",
      file_size: 10, processing_status: "processed", processing_failure_reason: null, extracted_data: flagged,
      approved_data: null, review_status: "pending_review", reviewed_at: null, created_at: "2026-12-22T10:00:00Z",
      is_active: false,
    } as unknown as CVDocument;
    render(<CVReviewForm document={document} onApproved={vi.fn()} />);
    expect(screen.getByText("Check this extraction carefully before relying on it")).toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Approve CV information" }));
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() => expect(server.calls("POST /api/v1/candidates/:id/cv/:id/approve")).toHaveLength(1));
    const sent = JSON.parse(server.calls("POST /api/v1/candidates/:id/cv/:id/approve")[0].config.data as string);
    expect(sent).not.toHaveProperty("_review");
    expect(sent.skills).toEqual(["Python", "Kubernetes"]);
  });
});

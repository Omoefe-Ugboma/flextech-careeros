// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { CandidateJobMatchResponse, MatchScoring } from "../../../types/job";
import JobMatchResults from "../JobMatchResults";

function match(scoring: unknown, score: number | null): CandidateJobMatchResponse {
  return {
    id: 1,
    candidate_id: 2,
    cv_document_id: 3,
    job_description_id: 4,
    match_score: score,
    // Deliberately loose: the component must cope with any saved shape.
    match_results: { scoring: scoring as MatchScoring, skills: {}, qualifications: {}, experience: {} },
    created_at: "2026-12-21T10:00:00Z",
  };
}

const V2 = {
  model_version: "v2",
  overall_score: 80,
  assessment_completeness: 100,
  status: "complete",
  fit: "partial",
  requires_review: false,
  criteria: {
    skills: { weight: 50, outcome: "verified_match", status: "assessed", assessment: 100, weighted_score: 50, reason: "All 4 required skills are shown on the CV." },
    qualifications: { weight: 20, outcome: "missing_evidence", status: "not_met", assessment: 0, weighted_score: 0, reason: "The CV lists no education." },
    experience: { weight: 30, outcome: "verified_match", status: "met", assessment: 100, weighted_score: 30, reason: "6 years of relevant experience meet the 3 required." },
  },
  mandatory_gaps: [{ criterion: "qualifications", outcome: "missing_evidence", reason: "The CV lists no education." }],
  explanations: [],
};

afterEach(() => cleanup());

describe("JobMatchResults", () => {
  it("shows the v2 fit band, each outcome with its reason, and the mandatory gaps", () => {
    render(<JobMatchResults match={match(V2, 80)} usesActiveCV />);
    expect(screen.getByText("Partial fit")).toBeTruthy();
    const gaps = screen.getByRole("heading", { name: "Gaps in mandatory requirements" }).parentElement!;
    expect(within(gaps).getByText(/Missing evidence\. The CV lists no education\./)).toBeTruthy();
    const table = screen.getByRole("table");
    expect(within(table).getAllByText("Verified match")).toHaveLength(2);
    expect(within(table).getByText("Missing evidence")).toBeTruthy();
    expect(within(table).getByText("6 years of relevant experience meet the 3 required.")).toBeTruthy();
    expect(screen.getByText(/it counts as zero, never as a match/)).toBeTruthy();
  });

  it("flags assessments that need a person's judgement", () => {
    render(<JobMatchResults match={match({ ...V2, requires_review: true }, 80)} usesActiveCV />);
    expect(screen.getByRole("note", { name: "" }).textContent).toMatch(/needs a person/);
  });

  it("still renders an older v1 assessment with its statuses and no fit band", () => {
    const v1 = {
      overall_score: 100,
      assessment_completeness: 70,
      status: "incomplete",
      criteria: {
        skills: { weight: 50, status: "assessed", assessment: 100, weighted_score: 50 },
        qualifications: { weight: 20, status: "met", assessment: 100, weighted_score: 20 },
        experience: { weight: 30, status: "unknown", assessment: null, weighted_score: null },
      },
    };
    render(<JobMatchResults match={match(v1, 100)} usesActiveCV />);
    expect(screen.queryByText(/^(Strong|Partial|Weak) fit$/)).toBeNull();
    expect(screen.queryByText("Gaps in mandatory requirements")).toBeNull();
    expect(within(screen.getByRole("table")).getByText("Unknown")).toBeTruthy();
    expect(screen.getByText(/calculated only from the criteria that could be/)).toBeTruthy();
  });

  it("ignores unknown outcome values instead of showing them", () => {
    const odd = { ...V2, fit: "superb", criteria: { ...V2.criteria, skills: { ...V2.criteria.skills, outcome: "hacked" } } };
    render(<JobMatchResults match={match(odd, 80)} usesActiveCV />);
    expect(screen.queryByText("superb")).toBeNull();
    expect(screen.queryByText("hacked")).toBeNull();
    expect(within(screen.getByRole("table")).getByText("Assessed")).toBeTruthy();
  });
});

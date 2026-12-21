
export interface JobExtraction {
  responsibilities: string[];
  required_skills: string[];
  preferred_skills: string[];
  qualifications: string[];
  experience_requirement: string | null;
  employment_type: string | null;
}

export interface Job {
  id: number;
  job_title: string;
  company_name: string | null;
  location: string | null;
  original_description: string;
  extracted_data: JobExtraction | null;
  processing_status: string;
  processing_failure_reason?: string | null;
  visibility_status: string;
  created_at: string;
}

export interface CandidateJobMatchRequest {
  candidate_id: number;
  cv_document_id: number;
  job_description_id: number;
}

// Mirrors backend/app/services/matching/score_calculator.py.
export type MatchCriterionName = "skills" | "qualifications" | "experience";

// "assessed" is used for skills; the other values for qualifications
// and experience. Only "assessed", "met" and "not_met" count towards
// the score; "unknown" and "not_required" are excluded.
export type MatchCriterionStatus =
  | "assessed"
  | "met"
  | "not_met"
  | "unknown"
  | "not_required";

export interface MatchCriterionScore {
  weight: number;
  assessment: number | null;
  weighted_score: number | null;
  status: MatchCriterionStatus;
}

export interface MatchScoring {
  // Percentage of the assessed weight only; null when nothing could be
  // assessed.
  overall_score: number | null;
  // Percentage of the total weight that could be assessed.
  assessment_completeness: number;
  status: "complete" | "incomplete" | "unassessed";
  criteria: Partial<Record<MatchCriterionName, MatchCriterionScore>>;
}

export interface CandidateJobMatchResults {
  // Present on assessments saved by the scoring engine. Treated as
  // optional so that older or incomplete records are handled safely.
  scoring?: MatchScoring;
  [key: string]: unknown;
}

export interface CandidateJobMatchResponse {
  id: number;
  candidate_id: number;
  cv_document_id: number;
  job_description_id: number;
  match_score: number | null;
  match_results: CandidateJobMatchResults;
  created_at: string;
}

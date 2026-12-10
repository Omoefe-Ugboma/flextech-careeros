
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
  visibility_status: string;
  created_at: string;
}

export interface CandidateJobMatchRequest {
  candidate_id: number;
  cv_document_id: number;
  job_description_id: number;
}

export interface CandidateJobMatchResponse {
  id: number;
  candidate_id: number;
  cv_document_id: number;
  job_description_id: number;
  match_score: number | null;
  match_results: Record<string, unknown>;
  created_at: string;
}

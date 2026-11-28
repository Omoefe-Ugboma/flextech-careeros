
export interface Candidate {
  id: number;
  full_name: string;
  email: string;
  phone: string | null;
  location: string | null;
  professional_headline: string | null;
  professional_summary: string | null;
  created_at: string;
  updated_at: string;
}

export interface CandidateCreate {
  full_name: string;
  email: string;
  phone?: string | null;
  location?: string | null;
  professional_headline?: string | null;
  professional_summary?: string | null;
}

export type CandidateUpdate = Partial<CandidateCreate>;

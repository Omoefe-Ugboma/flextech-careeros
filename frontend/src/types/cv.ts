
export interface EducationEntry {
  institution: string | null;
  qualification: string | null;
  field_of_study: string | null;
  start_date: string | null;
  end_date: string | null;
}

export interface WorkExperienceEntry {
  job_title: string | null;
  company: string | null;
  location: string | null;
  start_date: string | null;
  end_date: string | null;
  responsibilities: string[];
}

export interface ProjectEntry {
  name: string | null;
  description: string | null;
  technologies: string[];
}

export interface CertificationEntry {
  name: string | null;
  issuing_organization: string | null;
  date_obtained: string | null;
}

export interface CVExtraction {
  full_name: string | null;
  email: string | null;
  phone: string | null;
  location: string | null;

  professional_headline: string | null;
  professional_summary: string | null;

  skills: string[];

  education: EducationEntry[];

  work_experience: WorkExperienceEntry[];

  projects: ProjectEntry[];

  certifications: CertificationEntry[];
}

export interface CVDocument {
  id: number;
  candidate_id: number;
  original_filename: string;
  stored_filename: string;
  file_type: string;
  file_size: number;

  processing_status: string;
  processing_failure_reason?: string | null;

  extracted_data: CVExtraction | null;
  approved_data: CVExtraction | null;

  review_status: string;
  reviewed_at: string | null;

  created_at: string;

  is_active: boolean;
}

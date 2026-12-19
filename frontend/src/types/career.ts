// Mirrors backend/app/schemas/{career,profile_details,application_tracking,
// interview_preparation}.py and the job search response.

import type { Job } from "./job";

export interface CountByKey {
  key: string;
  count: number;
}

export interface NextAction {
  key: string;
  title: string;
  description: string;
  href: string;
}

export interface Dashboard {
  has_profile: boolean;
  full_name: string | null;
  profile_completeness: number;
  cvs: { total: number; approved: number; awaiting_review: number; processing: number; failed: number; has_active: boolean };
  jobs: { available: number; saved: number; matched: number; average_match: number | null; best_match: number | null };
  applications: { total: number; by_status: CountByKey[]; awaiting_review: number; by_stage: CountByKey[] };
  interview_preparations: number;
  recent_documents: { id: number; original_filename: string; processing_status: string; review_status: string; created_at: string }[];
  top_matches: { job_description_id: number; job_title: string; company_name: string | null; score: number | null; matched_skills: number; missing_skills: number }[];
  next_actions: NextAction[];
  top_missing_skills: CountByKey[];
}

export interface ActivityItem {
  id: string;
  kind: string;
  title: string;
  detail: string | null;
  href: string | null;
  occurred_at: string;
}

export interface NotificationItem extends ActivityItem {
  unread: boolean;
  level: "info" | "success" | "warning" | "error";
}

export interface NotificationList {
  unread_count: number;
  items: NotificationItem[];
}

export interface NotificationPreferences {
  processing_updates: boolean;
  application_updates: boolean;
  follow_up_reminders: boolean;
}

export interface SeriesPoint {
  period: string;
  count: number;
}

export interface Analytics {
  days: number;
  cv_uploads: SeriesPoint[];
  matches_run: SeriesPoint[];
  applications_created: SeriesPoint[];
  application_status: CountByKey[];
  application_stages: CountByKey[];
  match_score_bands: CountByKey[];
  interview_readiness: CountByKey[];
  totals: Record<string, number>;
}

export interface SkillGapItem {
  skill: string;
  jobs_requiring: number;
  jobs_preferring: number;
  job_titles: string[];
}

export interface SkillGapJob {
  job_description_id: number;
  job_title: string;
  company_name: string | null;
  score: number | null;
  required_coverage: number | null;
  matched_skills: string[];
  missing_required: string[];
  missing_preferred: string[];
  saved: boolean;
}

export interface SkillGap {
  candidate_skills: string[];
  target_roles: string[];
  jobs_analysed: number;
  missing_skills: SkillGapItem[];
  strengths: CountByKey[];
  jobs: SkillGapJob[];
  recommendations: string[];
}

// ---------------------------------------------------------------- profile

export interface EducationItem { institution: string; qualification?: string | null; field_of_study?: string | null; start_date?: string | null; end_date?: string | null }
export interface ExperienceItem { job_title: string; company: string; location?: string | null; start_date?: string | null; end_date?: string | null; description?: string | null }
export interface CertificationItem { name: string; issuer?: string | null; year?: string | null }
export type Proficiency = "basic" | "conversational" | "professional" | "fluent" | "native";
export interface LanguageItem { language: string; proficiency: Proficiency }
export interface ProjectItem { name: string; description?: string | null; url?: string | null }
export interface LinkItem { label: string; url: string }
export type WorkArrangement = "onsite" | "hybrid" | "remote";
export type EmploymentType = "full_time" | "part_time" | "contract" | "temporary" | "internship";
export type Seniority = "entry" | "junior" | "mid" | "senior" | "lead" | "principal";

export interface CareerPreferences {
  target_roles: string[];
  preferred_locations: string[];
  work_arrangements: WorkArrangement[];
  employment_types: EmploymentType[];
  seniority: Seniority | null;
  notice_period: string | null;
  salary_expectation: string | null;
  open_to_relocation: boolean;
}

export interface ProfileDetails {
  skills: string[];
  education: EducationItem[];
  experience: ExperienceItem[];
  certifications: CertificationItem[];
  languages: LanguageItem[];
  projects: ProjectItem[];
  links: LinkItem[];
  preferences: CareerPreferences;
}

export interface Completeness {
  percent: number;
  items: { key: string; label: string; complete: boolean; weight: number }[];
}

export interface ProfileDetailsRead {
  details: ProfileDetails;
  completeness: Completeness;
}

// ------------------------------------------------------------------ jobs

export interface JobListing extends Job {
  source: string;
  seniority: string | null;
  employment_type: string | null;
  is_saved: boolean;
  match_score: number | null;
  has_application: boolean;
}

export interface JobSearchResult {
  total: number;
  items: JobListing[];
  locations: string[];
  employment_types: string[];
  seniorities: string[];
  sources: string[];
}

export interface JobSearchParams {
  q?: string;
  location?: string;
  employment_type?: string;
  seniority?: string;
  skill?: string;
  source?: string;
  saved_only?: boolean;
  sort?: "newest" | "oldest" | "title" | "match";
}

// -------------------------------------------------------------- tracking

export type TrackingStage = "submitted" | "interview" | "offer" | "rejected" | "note";

export interface TrackingEvent {
  id: number;
  application_id: number;
  stage: TrackingStage;
  occurred_on: string;
  note: string | null;
  follow_up_on: string | null;
  follow_up_done: boolean;
  created_at: string;
}

export interface TrackingSummary {
  current_stage: Exclude<TrackingStage, "note"> | null;
  events: TrackingEvent[];
}

// ------------------------------------------------------------- interview

export type QuestionCategory = "technical" | "behavioural" | "system_design" | "coding" | "role_specific";

export interface PreparedQuestion {
  id: string;
  category: QuestionCategory;
  question: string;
  rationale: string;
  answer_structure: string[];
  evidence: { id: string; text: string }[];
}

export type PracticeStatus = "not_started" | "practising" | "ready";

export interface PracticeAnswer {
  answer: string;
  status: PracticeStatus;
}

export interface InterviewSummary {
  id: number;
  job_description_id: number;
  job_title: string;
  company_name: string | null;
  question_count: number;
  ready_count: number;
  created_at: string;
  updated_at: string;
}

export interface InterviewPreparation extends InterviewSummary {
  questions: PreparedQuestion[];
  answers: Record<string, PracticeAnswer>;
  notes: string | null;
}

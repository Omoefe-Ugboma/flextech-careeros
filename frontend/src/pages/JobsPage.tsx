
import { useCallback, useEffect, useState } from "react";
import axios from "axios";

import api from "../lib/api";
import type { Candidate } from "../types/candidate";
import type { CVDocument } from "../types/cv";
import type {
  Job,
  CandidateJobMatchRequest,
  CandidateJobMatchResponse,
} from "../types/job";

import JobMatchResults from "../components/jobs/JobMatchResults";
import "./JobsPage.css";

export default function JobsPage() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [activeCV, setActiveCV] = useState<CVDocument | null>(null);
  const [matches, setMatches] = useState<
    Record<number, CandidateJobMatchResponse>
  >({});

  const [isLoading, setIsLoading] = useState(true);
  const [matchingJobId, setMatchingJobId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const loadJobsAndCandidate = useCallback(async () => {
    const [
      jobsResponse,
      candidateResponse,
      cvsResponse,
      matchesResponse,
    ] = await Promise.all([
      api.get<Job[]>("/api/v1/jobs"),
      api.get<Candidate>("/api/v1/candidates/me"),
      api.get<CVDocument[]>("/api/v1/candidates/me/cvs"),
      api.get<CandidateJobMatchResponse[]>(
        "/api/v1/candidate-job-matches",
      ),
    ]);

    setJobs(jobsResponse.data);
    setCandidate(candidateResponse.data);

    const selectedCV =
      cvsResponse.data.find(
        (document) =>
          document.is_active &&
          document.review_status === "approved",
      ) ?? null;

    setActiveCV(selectedCV);

    const savedMatches: Record<number, CandidateJobMatchResponse> = {};

    for (const match of matchesResponse.data) {
      // Keep the most recent assessment for each job.
      if (!savedMatches[match.job_description_id]) {
        savedMatches[match.job_description_id] = match;
      }
    }

    setMatches(savedMatches);
  }, []);

  useEffect(() => {
    let active = true;

    async function initialize() {
      try {
        await loadJobsAndCandidate();
      } catch {
        if (active) {
          setError(
            "Could not load jobs, your candidate profile, or saved assessments. Please try again.",
          );
        }
      } finally {
        if (active) {
          setIsLoading(false);
        }
      }
    }

    void initialize();

    return () => {
      active = false;
    };
  }, [loadJobsAndCandidate]);

  async function handleMatch(job: Job) {
    if (!candidate) {
      setError("Your candidate profile could not be found.");
      return;
    }

    if (!activeCV) {
      setError(
        "You need an active, approved CV before you can match with jobs. Visit My CVs to approve and activate a CV.",
      );
      return;
    }

    setError("");
    setSuccess("");
    setMatchingJobId(job.id);

    const payload: CandidateJobMatchRequest = {
      candidate_id: candidate.id,
      cv_document_id: activeCV.id,
      job_description_id: job.id,
    };

    try {
      const response = await api.post<CandidateJobMatchResponse>(
        "/api/v1/candidate-job-matches",
        payload,
      );

      setMatches((previous) => ({
        ...previous,
        [job.id]: response.data,
      }));

      setSuccess(
        `Your match assessment for ${job.job_title} is ready.`,
      );
    } catch (err) {
      if (axios.isAxiosError(err)) {
        const detail = err.response?.data?.detail;

        setError(
          typeof detail === "string"
            ? detail
            : "Could not assess your match for this job. Please try again.",
        );
      } else {
        setError("An unexpected error occurred during matching.");
      }
    } finally {
      setMatchingJobId(null);
    }
  }

  if (isLoading) {
    return (
      <main className="jobs-container">
        <p>Loading jobs and your candidate profile...</p>
      </main>
    );
  }

  return (
    <main className="jobs-container">
      <header className="jobs-heading">
        <div>
          <h1>Discover Jobs</h1>
          <p>
            Explore published opportunities and assess how your approved CV
            matches each position.
          </p>
        </div>
      </header>

      <section className="jobs-cv-status">
        <div>
          <h2>Your matching CV</h2>

          {activeCV ? (
            <>
              <p>
                <strong>{activeCV.original_filename}</strong>
              </p>
              <span className="jobs-cv-ready">
                Active and approved
              </span>
            </>
          ) : (
            <>
              <p>
                You do not currently have an active, approved CV.
              </p>
              <a href="/cv">Go to My CVs</a>
            </>
          )}
        </div>
      </section>

      {error && (
        <p className="jobs-message jobs-error" role="alert">
          {error}
        </p>
      )}

      {success && (
        <p className="jobs-message jobs-success" role="status">
          {success}
        </p>
      )}

      <section className="jobs-list-section">
        <div className="jobs-list-heading">
          <h2>Available opportunities</h2>
          <span>{jobs.length} jobs</span>
        </div>

        {jobs.length === 0 ? (
          <div className="jobs-empty-state">
            <h3>No published jobs available</h3>
            <p>
              There are currently no published opportunities to display.
              Please check again later.
            </p>
          </div>
        ) : (
          <div className="jobs-list">
            {jobs.map((job) => {
              const match = matches[job.id];

              // A saved assessment may come from a CV that is no longer
              // the active, approved CV; it is shown, but labelled.
              const matchUsesActiveCV =
                match !== undefined &&
                activeCV !== null &&
                match.cv_document_id === activeCV.id;

              return (
                <article className="job-card" key={job.id}>
                  <div className="job-card-heading">
                    <div>
                      <h3>{job.job_title}</h3>

                      <p className="job-company">
                        {job.company_name || "Company not specified"}
                      </p>
                    </div>

                    {job.extracted_data?.employment_type && (
                      <span className="job-employment-type">
                        {job.extracted_data.employment_type}
                      </span>
                    )}
                  </div>

                  <p className="job-location">
                    {job.location || "Location not specified"}
                  </p>

                  <p className="job-description">
                    {job.original_description}
                  </p>

                  {job.extracted_data && (
                    <div className="job-requirements">
                      <div>
                        <h4>Required skills</h4>
                        <div className="job-tags">
                          {job.extracted_data.required_skills.length > 0 ? (
                            job.extracted_data.required_skills.map(
                              (skill) => (
                                <span key={skill}>{skill}</span>
                              ),
                            )
                          ) : (
                            <span>No required skills listed</span>
                          )}
                        </div>
                      </div>

                      {job.extracted_data.preferred_skills.length > 0 && (
                        <div>
                          <h4>Preferred skills</h4>
                          <div className="job-tags">
                            {job.extracted_data.preferred_skills.map(
                              (skill) => (
                                <span key={skill}>{skill}</span>
                              ),
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  <div className="job-card-footer">
                    <span className="job-date">
                      Posted{" "}
                      {new Date(job.created_at).toLocaleDateString()}
                    </span>

                    <button
                      type="button"
                      onClick={() => void handleMatch(job)}
                      disabled={
                        !activeCV ||
                        matchingJobId !== null
                      }
                    >
                      {matchingJobId === job.id
                        ? "Assessing match..."
                        : !match
                          ? "Match my CV"
                          : matchUsesActiveCV
                            ? "Run match again"
                            : "Match my current CV"}
                    </button>
                  </div>

                  {match && (
                    <JobMatchResults
                      match={match}
                      usesActiveCV={matchUsesActiveCV}
                    />
                  )}
                </article>
              );
            })}
          </div>
        )}
      </section>
    </main>
  );
}


import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import axios from "axios";

import api from "../lib/api";
import {
  createApplication,
  listApplications,
  messageFor,
  toApiError,
} from "../lib/applicationsApi";
import type { ApplicationSummary } from "../types/application";
import type { Candidate } from "../types/candidate";
import type { CVDocument } from "../types/cv";
import type {
  Job,
  CandidateJobMatchRequest,
  CandidateJobMatchResponse,
} from "../types/job";

import JobMatchResults from "../components/jobs/JobMatchResults";
import "./JobsPage.css";

// At most one application per job is not withdrawn (enforced by the
// backend); that is the one to open.
function activeApplicationsByJob(
  applications: ApplicationSummary[],
): Record<number, ApplicationSummary> {
  const byJob: Record<number, ApplicationSummary> = {};

  for (const application of applications) {
    if (application.status !== "withdrawn") {
      byJob[application.job_description_id] = application;
    }
  }

  return byJob;
}

// A 404 for the candidate profile or its CVs means the user hasn't
// created a profile yet: a normal state for a new account, not a failure.
async function dataOrIfNotFound<T>(
  request: Promise<{ data: T }>,
  notFound: T,
): Promise<T> {
  try {
    return (await request).data;
  } catch (err) {
    if (axios.isAxiosError(err) && err.response?.status === 404) {
      return notFound;
    }
    throw err;
  }
}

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

  // The candidate's application for each job that has not been
  // withdrawn. null: the list could not be loaded (the page still works;
  // preparing then finds an existing application through the 409).
  const [activeApplications, setActiveApplications] = useState<Record<
    number,
    ApplicationSummary
  > | null>({});
  const [preparingJobId, setPreparingJobId] = useState<number | null>(null);
  // Set synchronously, so a double click sends one create request.
  const preparingRef = useRef(false);
  const navigate = useNavigate();

  const loadJobsAndCandidate = useCallback(async () => {
    // Not part of the Promise.all below: a failure here must not stop
    // the jobs from loading.
    const applicationsRequest = listApplications()
      .then(activeApplicationsByJob)
      .catch(() => null);

    const [
      jobsResponse,
      currentCandidate,
      cvs,
      matchesResponse,
    ] = await Promise.all([
      api.get<Job[]>("/api/v1/jobs"),
      dataOrIfNotFound<Candidate | null>(
        api.get<Candidate>("/api/v1/candidates/me"),
        null,
      ),
      dataOrIfNotFound<CVDocument[]>(
        api.get<CVDocument[]>("/api/v1/candidates/me/cvs"),
        [],
      ),
      api.get<CandidateJobMatchResponse[]>(
        "/api/v1/candidate-job-matches",
      ),
    ]);

    setJobs(jobsResponse.data);
    setCandidate(currentCandidate);

    const selectedCV =
      cvs.find(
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
    setActiveApplications(await applicationsRequest);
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

  async function handlePrepare(job: Job) {
    if (!activeCV) {
      setError(
        "You need an active, approved CV before you can prepare an application. Visit My CVs to approve and activate a CV.",
      );
      return;
    }

    if (preparingRef.current) {
      return;
    }
    preparingRef.current = true;

    setError("");
    setSuccess("");
    setPreparingJobId(job.id);

    try {
      const application = await createApplication(job.id);
      navigate(`/applications/${application.id}`);
    } catch (err) {
      const apiError = toApiError(err);

      if (apiError.kind === "http" && apiError.code === "application_exists") {
        // Open the existing application instead.
        try {
          const existing = activeApplicationsByJob(await listApplications())[
            job.id
          ];
          if (existing) {
            navigate(`/applications/${existing.id}`);
            return;
          }
        } catch {
          // Fall through to the message below.
        }
      }

      setError(
        messageFor(apiError, "Could not prepare an application for this job."),
      );
    } finally {
      preparingRef.current = false;
      setPreparingJobId(null);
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
          ) : !isLoading && !error && !candidate ? (
            <>
              <p>
                Create your candidate profile first, then upload and
                approve a CV to match with jobs.
              </p>
              <Link to="/profile">Go to My Profile</Link>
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

                    <div className="job-card-actions">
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

                      {activeApplications?.[job.id] ? (
                        <Link
                          className="job-application-link"
                          to={`/applications/${activeApplications[job.id].id}`}
                        >
                          View application
                        </Link>
                      ) : (
                        <button
                          type="button"
                          className="job-prepare-button"
                          onClick={() => void handlePrepare(job)}
                          disabled={!activeCV || preparingJobId !== null}
                        >
                          {preparingJobId === job.id
                            ? "Preparing..."
                            : "Prepare application"}
                        </button>
                      )}
                    </div>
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

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import {
  DESCRIPTION_MAX,
  DESCRIPTION_MIN,
  archiveJob,
  availableActions,
  createJob,
  errorMessageFor,
  getWorkspace,
  listOrganizationJobs,
  managedOrganizations,
  publishJob,
  statusLabel,
  validateDraft,
  type JobAction,
  type JobDraft,
  type WorkspaceOrganization,
} from "../lib/employerJobs";
import type { Job } from "../types/job";
import "./EmployerJobsPage.css";

const EMPTY_DRAFT: JobDraft = { job_title: "", location: "", original_description: "" };

export default function EmployerJobsPage() {
  const [organizations, setOrganizations] = useState<WorkspaceOrganization[] | null>(null);
  const [hasMemberships, setHasMemberships] = useState(false);
  const [organizationId, setOrganizationId] = useState<number | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [draft, setDraft] = useState<JobDraft>(EMPTY_DRAFT);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<keyof JobDraft, string>>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [busyJobId, setBusyJobId] = useState<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getWorkspace(controller.signal)
      .then((workspace) => {
        const managed = managedOrganizations(workspace);
        setHasMemberships(workspace.organizations.length > 0);
        setOrganizations(managed);
        setOrganizationId(managed[0]?.id ?? null);
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(errorMessageFor(err, "Could not load your organisations."));
          setOrganizations([]);
        }
      });
    return () => controller.abort();
  }, []);

  const loadJobs = useCallback(async (orgId: number) => {
    try {
      setJobs(await listOrganizationJobs(orgId));
    } catch (err) {
      setError(errorMessageFor(err, "Could not load your jobs."));
    }
  }, []);

  useEffect(() => {
    if (organizationId === null) return;
    const controller = new AbortController();
    listOrganizationJobs(organizationId, controller.signal)
      .then(setJobs)
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(errorMessageFor(err, "Could not load your jobs."));
        }
      });
    return () => controller.abort();
  }, [organizationId]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (organizationId === null || isSaving) return;
    const errors = validateDraft(draft);
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setIsSaving(true);
    setError(null);
    setMessage(null);
    try {
      const job = await createJob(organizationId, draft);
      setDraft(EMPTY_DRAFT);
      setMessage(
        job.processing_status === "processed"
          ? `"${job.job_title}" was saved and its requirements were extracted. Review them, then publish.`
          : `"${job.job_title}" was saved, but its requirements could not be extracted yet.`,
      );
      await loadJobs(organizationId);
    } catch (err) {
      setError(errorMessageFor(err, "Could not save the job."));
    } finally {
      setIsSaving(false);
    }
  }

  async function handleAction(job: Job, action: JobAction) {
    if (organizationId === null || busyJobId !== null) return;
    setBusyJobId(job.id);
    setError(null);
    setMessage(null);
    try {
      if (action === "publish") {
        await publishJob(organizationId, job.id);
        setMessage(`"${job.job_title}" is now visible to job seekers.`);
      } else {
        await archiveJob(organizationId, job.id);
        setMessage(`"${job.job_title}" was archived and is no longer visible to job seekers.`);
      }
      await loadJobs(organizationId);
    } catch (err) {
      setError(errorMessageFor(err, `Could not ${action} the job.`));
    } finally {
      setBusyJobId(null);
    }
  }

  if (organizations === null) {
    return <main className="employer-page"><p>Loading your organisations...</p></main>;
  }

  return (
    <main className="employer-page">
      <nav className="employer-nav">
        <Link to="/dashboard">Dashboard</Link>
      </nav>
      <h1>Post and manage jobs</h1>

      {error && <p className="employer-error" role="alert">{error}</p>}
      {message && <p className="employer-message" role="status">{message}</p>}

      {organizations.length === 0 ? (
        <p>
          {hasMemberships
            ? "Your organisation is waiting for verification by a platform administrator. You can post jobs once it is verified."
            : "Job posting is for company accounts. Register your company to post jobs."}
        </p>
      ) : (
        <>
          {organizations.length > 1 && (
            <label className="employer-field">
              Organisation
              <select
                value={organizationId ?? ""}
                onChange={(e) => setOrganizationId(Number(e.target.value))}
              >
                {organizations.map((o) => (
                  <option key={o.id} value={o.id}>{o.name}</option>
                ))}
              </select>
            </label>
          )}
          {organizations.length === 1 && <p className="employer-org">Posting as <strong>{organizations[0].name}</strong></p>}

          <section className="employer-card" aria-labelledby="new-job-heading">
            <h2 id="new-job-heading">New job</h2>
            <p className="employer-hint">
              After you save, CareerOS extracts the required and preferred skills, qualifications and experience.
              Check them before you publish.
            </p>
            <form onSubmit={handleSubmit} noValidate>
              <label className="employer-field">
                Job title
                <input
                  value={draft.job_title}
                  onChange={(e) => setDraft({ ...draft, job_title: e.target.value })}
                  aria-invalid={Boolean(fieldErrors.job_title)}
                />
                {fieldErrors.job_title && <span className="employer-field-error">{fieldErrors.job_title}</span>}
              </label>
              <label className="employer-field">
                Location (optional)
                <input
                  value={draft.location}
                  onChange={(e) => setDraft({ ...draft, location: e.target.value })}
                  aria-invalid={Boolean(fieldErrors.location)}
                />
                {fieldErrors.location && <span className="employer-field-error">{fieldErrors.location}</span>}
              </label>
              <label className="employer-field">
                Job description
                <textarea
                  rows={12}
                  value={draft.original_description}
                  onChange={(e) => setDraft({ ...draft, original_description: e.target.value })}
                  aria-invalid={Boolean(fieldErrors.original_description)}
                />
                <span className="employer-hint">
                  {draft.original_description.trim().length.toLocaleString("en-GB")} characters (between{" "}
                  {DESCRIPTION_MIN} and {DESCRIPTION_MAX.toLocaleString("en-GB")})
                </span>
                {fieldErrors.original_description && (
                  <span className="employer-field-error">{fieldErrors.original_description}</span>
                )}
              </label>
              <button type="submit" disabled={isSaving}>
                {isSaving ? "Saving and extracting requirements..." : "Save job"}
              </button>
            </form>
          </section>

          <section aria-labelledby="jobs-heading">
            <h2 id="jobs-heading">Your jobs</h2>
            {jobs.length === 0 ? (
              <p>No jobs yet.</p>
            ) : (
              <ul className="employer-jobs">
                {jobs.map((job) => (
                  <li key={job.id} className="employer-card">
                    <h3>{job.job_title}</h3>
                    <p className="employer-meta">
                      {job.location ?? "Location not specified"} · {statusLabel(job)}
                    </p>
                    {job.extracted_data && (
                      <dl className="employer-extracted">
                        <dt>Required skills</dt>
                        <dd>{job.extracted_data.required_skills.join(", ") || "None found"}</dd>
                        <dt>Preferred skills</dt>
                        <dd>{job.extracted_data.preferred_skills.join(", ") || "None found"}</dd>
                        <dt>Experience</dt>
                        <dd>{job.extracted_data.experience_requirement ?? "Not stated"}</dd>
                      </dl>
                    )}
                    {availableActions(job).map((action) => (
                      <button
                        key={action}
                        type="button"
                        disabled={busyJobId !== null}
                        onClick={() => void handleAction(job, action)}
                      >
                        {action === "publish" ? "Publish" : "Archive"}
                      </button>
                    ))}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </main>
  );
}

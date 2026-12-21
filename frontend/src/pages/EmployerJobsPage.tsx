import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import {
  DESCRIPTION_MAX,
  DESCRIPTION_MIN,
  archiveJob,
  availableActions,
  canEdit,
  changedFields,
  createJob,
  draftFromJob,
  errorMessageFor,
  getWorkspace,
  listOrganizationJobs,
  managedOrganizations,
  publishJob,
  statusLabel,
  updateJob,
  validateDraft,
  type JobAction,
  type JobDraft,
  type WorkspaceOrganization,
} from "../lib/employerJobs";
import ExtractionReviewNote from "../components/ai/ExtractionReviewNote";
import ExtractionRetry from "../components/processing/ExtractionRetry";
import { jobRetryStatus, retryJob } from "../lib/extractionRetry";
import type { Job } from "../types/job";
import "./EmployerJobsPage.css";

const EMPTY_DRAFT: JobDraft = { job_title: "", location: "", original_description: "" };

type FieldErrors = Partial<Record<keyof JobDraft, string>>;

// The three job fields, shared by the new-job and edit forms. `idPrefix`
// keeps the hint ids unique when both forms are on the page.
function JobFields({
  draft,
  errors,
  onChange,
  idPrefix,
}: {
  draft: JobDraft;
  errors: FieldErrors;
  onChange: (draft: JobDraft) => void;
  idPrefix: string;
}) {
  const id = (field: string) => `${idPrefix}-${field}`;
  const describedBy = (field: keyof JobDraft, extra?: string) =>
    [extra, errors[field] ? id(`${field}-error`) : undefined].filter(Boolean).join(" ") || undefined;
  return (
    <>
      <div className="employer-field">
        <label htmlFor={id("title")}>Job title</label>
        <input
          id={id("title")}
          value={draft.job_title}
          onChange={(e) => onChange({ ...draft, job_title: e.target.value })}
          aria-invalid={Boolean(errors.job_title)}
          aria-describedby={describedBy("job_title")}
        />
        {errors.job_title && <span className="employer-field-error" id={id("job_title-error")}>{errors.job_title}</span>}
      </div>
      <div className="employer-field">
        <label htmlFor={id("location")}>Location (optional)</label>
        <input
          id={id("location")}
          value={draft.location}
          onChange={(e) => onChange({ ...draft, location: e.target.value })}
          aria-invalid={Boolean(errors.location)}
          aria-describedby={describedBy("location")}
        />
        {errors.location && <span className="employer-field-error" id={id("location-error")}>{errors.location}</span>}
      </div>
      <div className="employer-field">
        <label htmlFor={id("description")}>Job description</label>
        <textarea
          id={id("description")}
          rows={12}
          value={draft.original_description}
          onChange={(e) => onChange({ ...draft, original_description: e.target.value })}
          aria-invalid={Boolean(errors.original_description)}
          aria-describedby={describedBy("original_description", id("description-count"))}
        />
        <span className="employer-hint" id={id("description-count")}>
          {draft.original_description.trim().length.toLocaleString("en-GB")} characters (between{" "}
          {DESCRIPTION_MIN} and {DESCRIPTION_MAX.toLocaleString("en-GB")})
        </span>
        {errors.original_description && (
          <span className="employer-field-error" id={id("original_description-error")}>{errors.original_description}</span>
        )}
      </div>
    </>
  );
}

export default function EmployerJobsPage() {
  const [organizations, setOrganizations] = useState<WorkspaceOrganization[] | null>(null);
  const [hasMemberships, setHasMemberships] = useState(false);
  const [organizationId, setOrganizationId] = useState<number | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [draft, setDraft] = useState<JobDraft>(EMPTY_DRAFT);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [editing, setEditing] = useState<{ job: Job; draft: JobDraft; errors: FieldErrors } | null>(null);
  const [isUpdating, setIsUpdating] = useState(false);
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

  async function handleUpdate(event: FormEvent) {
    event.preventDefault();
    if (organizationId === null || editing === null || isUpdating) return;
    const errors = validateDraft(editing.draft);
    if (Object.keys(errors).length > 0) {
      setEditing({ ...editing, errors });
      return;
    }
    const changes = changedFields(editing.job, editing.draft);
    if (Object.keys(changes).length === 0) {
      setEditing(null);
      setMessage("Nothing changed.");
      return;
    }
    setIsUpdating(true);
    setError(null);
    setMessage(null);
    try {
      const wasPublished = editing.job.visibility_status === "published";
      const job = await updateJob(organizationId, editing.job, editing.draft);
      setEditing(null);
      const parts = [`"${job.job_title}" was updated.`];
      if ("original_description" in changes) {
        parts.push(
          job.processing_status === "processed"
            ? "Its requirements were extracted again: review them."
            : "Its requirements could not be extracted yet.",
        );
      }
      parts.push(wasPublished ? "It is back in draft and hidden from job seekers until you publish it again." : "Publish it when you are ready.");
      setMessage(parts.join(" "));
      await loadJobs(organizationId);
    } catch (err) {
      setError(errorMessageFor(err, "Could not save your changes."));
    } finally {
      setIsUpdating(false);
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
    return <div className="employer-page"><p>Loading your organisations...</p></div>;
  }

  return (
    <div className="employer-page">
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
              <JobFields draft={draft} errors={fieldErrors} onChange={setDraft} idPrefix="new-job" />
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
                    <ExtractionReviewNote data={job.extracted_data} subject="job's extracted requirements" />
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
                    {job.processing_status === "extraction_failed" && job.visibility_status !== "archived" && organizationId !== null && editing?.job.id !== job.id && (
                      <ExtractionRetry
                        title="Requirements could not be extracted"
                        reason={job.processing_failure_reason}
                        fallback="Edit the description and save it to try again."
                        version={`${job.id}-${job.processing_status}-${job.processing_failure_reason}`}
                        loadStatus={(signal) => jobRetryStatus(organizationId, job.id, signal)}
                        retry={async () => {
                          setError(null);
                          setMessage(null);
                          const result = await retryJob(organizationId, job.id);
                          setMessage(
                            result.processing_status === "processed"
                              ? `The requirements of "${result.job_title}" were extracted. Review them, then publish.`
                              : `The requirements of "${result.job_title}" still could not be extracted.`,
                          );
                          await loadJobs(organizationId);
                        }}
                      />
                    )}
                    {editing?.job.id === job.id ? (
                      <form onSubmit={handleUpdate} noValidate aria-label={`Edit ${job.job_title}`} className="employer-edit">
                        <p className="employer-hint">
                          {job.visibility_status === "published"
                            ? "Saving returns this job to draft: job seekers will not see it until you publish it again. "
                            : ""}
                          Changing the description extracts the requirements again.
                        </p>
                        <JobFields
                          draft={editing.draft}
                          errors={editing.errors}
                          onChange={(next) => setEditing({ ...editing, draft: next })}
                          idPrefix={`job-${job.id}`}
                        />
                        <button type="submit" disabled={isUpdating}>
                          {isUpdating ? "Saving changes..." : "Save changes"}
                        </button>
                        <button type="button" disabled={isUpdating} onClick={() => setEditing(null)}>
                          Cancel
                        </button>
                      </form>
                    ) : (
                      canEdit(job) && (
                        <button
                          type="button"
                          disabled={busyJobId !== null || editing !== null}
                          onClick={() => {
                            setMessage(null);
                            setError(null);
                            setEditing({ job, draft: draftFromJob(job), errors: {} });
                          }}
                        >
                          Edit
                        </button>
                      )
                    )}
                    {editing?.job.id !== job.id && availableActions(job).map((action) => (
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
    </div>
  );
}

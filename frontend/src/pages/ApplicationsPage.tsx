import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import {
  listApplications,
  messageFor,
  requestIdOf,
  toApiError,
} from "../lib/applicationsApi";
import {
  PROCESSING_LABELS,
  STATUS_LABELS,
  formatDate,
  labelFor,
} from "../lib/applicationLabels";
import type { ApplicationSummary } from "../types/application";
import "./ApplicationShared.css";
import "./ApplicationsPage.css";

type LoadState =
  | { kind: "loading" }
  | { kind: "ready"; applications: ApplicationSummary[] }
  | { kind: "error"; message: string; requestId: string | null };

export default function ApplicationsPage() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  // Sets state only after the request ends (never synchronously in the
  // mount effect); retry() shows the loading state first.
  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const applications = await listApplications(signal);
      setState({ kind: "ready", applications });
    } catch (err) {
      const error = toApiError(err);
      if (error.kind === "cancelled") {
        return;
      }
      setState({
        kind: "error",
        message: messageFor(error, "Could not load your applications."),
        requestId: requestIdOf(error),
      });
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    // As in JobsPage: state is set only after the request has ended.
    async function initialize() {
      await load(controller.signal);
    }

    void initialize();
    return () => controller.abort();
  }, [load]);

  function retry() {
    setState({ kind: "loading" });
    void load();
  }

  return (
    <main className="applications-container">
      <header className="applications-heading">
        <h1>My applications</h1>
        <p>
          Applications you have prepared. Nothing is sent to an employer
          from here.
        </p>
        <p>
          <Link to="/jobs">Discover jobs</Link>
          {" · "}
          <Link to="/dashboard">Dashboard</Link>
        </p>
      </header>

      {state.kind === "loading" && <p>Loading your applications...</p>}

      {state.kind === "error" && (
        <div className="applications-message applications-error" role="alert">
          <p>{state.message}</p>
          {state.requestId && (
            <p className="applications-reference">
              Reference: {state.requestId}
            </p>
          )}
          <button type="button" onClick={retry}>
            Try again
          </button>
        </div>
      )}

      {state.kind === "ready" && state.applications.length === 0 && (
        <div className="applications-empty">
          <h2>No applications yet</h2>
          <p>
            Choose <strong>Prepare application</strong> on a job in{" "}
            <Link to="/jobs">Discover jobs</Link> to start one.
          </p>
        </div>
      )}

      {state.kind === "ready" && state.applications.length > 0 && (
        <ul className="applications-list">
          {state.applications.map((application) => (
            <li key={application.id} className="application-card">
              <div className="application-card-main">
                <h2>
                  <Link to={`/applications/${application.id}`}>
                    {application.job.job_title}
                  </Link>
                </h2>
                <p className="application-card-company">
                  {application.job.company_name || "Company not specified"}
                  {" · "}
                  {application.job.location || "Location not specified"}
                </p>
                <p className="application-card-date">
                  Started {formatDate(application.created_at)}
                </p>
              </div>

              <div className="application-card-states">
                <span
                  className={`application-badge application-status-${application.status}`}
                >
                  {labelFor(STATUS_LABELS, application.status)}
                </span>
                {application.status !== "withdrawn" && (
                  <span className="application-badge application-processing">
                    {labelFor(PROCESSING_LABELS, application.processing_status)}
                  </span>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}

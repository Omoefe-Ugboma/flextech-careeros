import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import api from "./api";
import { createApplication, listApplications, toApiError } from "./applicationsApi";
import { errorMessage, getCandidateOrNull, listMyCVs, setJobSaved } from "./careerApi";
import type { Candidate } from "../types/candidate";
import type { CVDocument } from "../types/cv";
import type { CandidateJobMatchResponse } from "../types/job";

// The candidate context every job action needs: the profile, the active
// approved CV and the latest saved match per job.
export function useJobActions(onMessage: (message: string, tone?: "success" | "error") => void) {
  const navigate = useNavigate();
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [activeCV, setActiveCV] = useState<CVDocument | null>(null);
  const [matches, setMatches] = useState<Record<number, CandidateJobMatchResponse>>({});
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState<{ jobId: number; action: "match" | "prepare" | "save" } | null>(null);
  const preparingRef = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    (async () => {
      try {
        const current = await getCandidateOrNull(controller.signal);
        const cvs = current ? await listMyCVs(controller.signal) : [];
        const matchList = current
          ? (await api.get<CandidateJobMatchResponse[]>("/api/v1/candidate-job-matches", { signal: controller.signal, timeout: 30_000 })).data
          : [];
        const latest: Record<number, CandidateJobMatchResponse> = {};
        for (const match of matchList) {
          if (!latest[match.job_description_id]) latest[match.job_description_id] = match;
        }
        setCandidate(current);
        setActiveCV(cvs.find((d) => d.is_active && d.review_status === "approved") ?? null);
        setMatches(latest);
      } catch {
        // The job list still works; actions explain what is missing.
      } finally {
        if (!controller.signal.aborted) setReady(true);
      }
    })();
    return () => controller.abort();
  }, []);

  const match = useCallback(
    async (jobId: number, jobTitle: string): Promise<CandidateJobMatchResponse | null> => {
      if (!candidate || !activeCV) {
        onMessage("Approve and activate a CV before matching it against jobs.", "error");
        return null;
      }
      setBusy({ jobId, action: "match" });
      try {
        const response = await api.post<CandidateJobMatchResponse>(
          "/api/v1/candidate-job-matches",
          { candidate_id: candidate.id, cv_document_id: activeCV.id, job_description_id: jobId },
          { timeout: 60_000 },
        );
        setMatches((previous) => ({ ...previous, [jobId]: response.data }));
        onMessage(`Match assessment for ${jobTitle} is ready.`);
        return response.data;
      } catch (err) {
        onMessage(errorMessage(err, "Could not assess your match for this job."), "error");
        return null;
      } finally {
        setBusy(null);
      }
    },
    [candidate, activeCV, onMessage],
  );

  const prepare = useCallback(
    async (jobId: number) => {
      if (!activeCV) {
        onMessage("Approve and activate a CV before preparing an application.", "error");
        return;
      }
      if (preparingRef.current) return;
      preparingRef.current = true;
      setBusy({ jobId, action: "prepare" });
      try {
        const application = await createApplication(jobId);
        navigate(`/applications/${application.id}`);
      } catch (err) {
        const apiError = toApiError(err);
        if (apiError.kind === "http" && apiError.code === "application_exists") {
          try {
            const existing = (await listApplications()).find((a) => a.job_description_id === jobId && a.status !== "withdrawn");
            if (existing) {
              navigate(`/applications/${existing.id}`);
              return;
            }
          } catch {
            // Fall through to the message.
          }
        }
        onMessage(errorMessage(err, "Could not prepare an application for this job."), "error");
      } finally {
        preparingRef.current = false;
        setBusy(null);
      }
    },
    [activeCV, navigate, onMessage],
  );

  const toggleSave = useCallback(
    async (jobId: number, saved: boolean): Promise<boolean> => {
      if (!candidate) {
        onMessage("Create your candidate profile to save jobs.", "error");
        return !saved;
      }
      setBusy({ jobId, action: "save" });
      try {
        await setJobSaved(jobId, saved);
        onMessage(saved ? "Job saved." : "Job removed from saved jobs.");
        return saved;
      } catch (err) {
        onMessage(errorMessage(err, "Could not update saved jobs."), "error");
        return !saved;
      } finally {
        setBusy(null);
      }
    },
    [candidate, onMessage],
  );

  return { ready, candidate, activeCV, matches, busy, match, prepare, toggleSave };
}

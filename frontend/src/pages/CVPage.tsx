import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { Link } from "react-router-dom";

import Icon from "../components/ui/Icon";
import { Alert, Badge, Button, Card, EmptyState, Modal, PageHeader, PageSkeleton } from "../components/ui/primitives";
import ExtractionRetry from "../components/processing/ExtractionRetry";
import { useToast } from "../components/ui/toast-context";
import type { Tone } from "../lib/format";
import api from "../lib/api";
import { deleteCV, downloadCV, errorMessage, getCandidateOrNull, listMyCVs } from "../lib/careerApi";
import { formatDate } from "../lib/format";
import { cvRetryStatus, retryCV } from "../lib/extractionRetry";
import { isLiveMode, usePublicConfig } from "../lib/publicConfig";
import { useAsync } from "../lib/useAsync";
import type { CVDocument } from "../types/cv";

import CVReviewForm from "./CVReviewForm";
import "./CVPage.css";

const MAX_FILE_SIZE = 5 * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".pdf", ".docx"];
const IN_PROGRESS = new Set(["uploaded", "text_extracted"]);
const POLL_MS = 4000;

function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

const PROCESSING_LABELS: Record<string, { label: string; tone: Tone }> = {
  uploaded: { label: "Waiting to be read", tone: "amber" },
  text_extracted: { label: "Extracting information", tone: "amber" },
  processed: { label: "Ready for review", tone: "blue" },
  failed: { label: "Text extraction failed", tone: "red" },
  extraction_failed: { label: "AI extraction failed", tone: "red" },
};

function documentStatus(document: CVDocument): { label: string; tone: Tone } {
  if (document.review_status === "approved") return { label: "Approved", tone: "green" };
  if (document.review_status === "rejected") return { label: "Rejected", tone: "red" };
  return PROCESSING_LABELS[document.processing_status] ?? { label: document.processing_status.replaceAll("_", " "), tone: "gray" };
}

function ExtractedSummary({ document }: { document: CVDocument }) {
  const data = document.approved_data ?? document.extracted_data;
  if (!data) return null;
  const facts = [
    { label: "Skills", value: data.skills?.length ?? 0 },
    { label: "Roles", value: data.work_experience?.length ?? 0 },
    { label: "Education", value: data.education?.length ?? 0 },
    { label: "Certifications", value: data.certifications?.length ?? 0 },
  ];
  return (
    <div className="grid-4" style={{ gap: 8 }}>
      {facts.map((f) => (
        <div key={f.label} className="card" style={{ padding: "10px 12px", boxShadow: "none", background: "var(--surface-muted)" }}>
          <div className="stat-label">{f.label}</div>
          <div className="text-strong" style={{ fontSize: "1.2rem" }}>{f.value}</div>
        </div>
      ))}
    </div>
  );
}

export default function CVPage() {
  const toast = useToast();
  // A new account has no candidate profile yet: that is a normal state
  // (the API answers 404), not a failure to load the documents.
  const state = useAsync(
    async (signal) => {
      const candidate = await getCandidateOrNull(signal);
      const documents = candidate ? await listMyCVs(signal) : [];
      return { candidate, documents };
    },
    [],
    "Could not load your CV documents. Please try again.",
  );
  const candidate = state.data?.candidate ?? null;
  const documents = state.data?.documents ?? [];
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [isActivating, setIsActivating] = useState(false);
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<CVDocument | null>(null);
  const [deleting, setDeleting] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  // Release controls: the backend's data mode decides what the uploader
  // must confirm, and the API refuses an upload without it.
  const dataConfig = usePublicConfig();
  const live = isLiveMode(dataConfig);
  const [acknowledged, setAcknowledged] = useState(false);
  const canUpload = dataConfig.status === "loaded" && acknowledged && !isUploading;

  const loadDocuments = state.reload;
  // CVs may be read after the upload has been answered: look again until
  // each is finished, then say so.
  const waiting = documents.filter((d) => IN_PROGRESS.has(d.processing_status)).length;
  const wasWaiting = useRef(false);
  useEffect(() => {
    if (waiting === 0) {
      if (wasWaiting.current) toast.show("Your CV has been read. The result is shown below.");
      wasWaiting.current = false;
      return;
    }
    wasWaiting.current = true;
    const timer = window.setInterval(() => void loadDocuments(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [waiting, loadDocuments, toast]);

  const selected =
    documents.find((d) => d.id === selectedId) ?? documents.find((d) => d.is_active) ?? documents[0] ?? null;

  async function upload(file: File) {
    if (!candidate) return;
    setError("");
    if (dataConfig.status !== "loaded") return setError("Upload settings could not be loaded. Refresh the page and try again.");
    if (!acknowledged) {
      return setError(live ? "Confirm that you have read the privacy notice before uploading." : "Confirm that this CV contains synthetic data only.");
    }
    const extension = file.name.substring(file.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED_EXTENSIONS.includes(extension)) return setError("Only PDF and DOCX files are supported.");
    if (file.size === 0) return setError("The selected file is empty.");
    if (file.size > MAX_FILE_SIZE) return setError("The CV must not exceed 5 MB.");

    const formData = new FormData();
    formData.append("file", file);
    formData.append("data_acknowledgement", dataConfig.config.cv_upload_acknowledgement);
    setIsUploading(true);
    try {
      const response = await api.post<CVDocument>(`/api/v1/candidates/${candidate.id}/cv`, formData, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 180_000,
      });
      await loadDocuments();
      setSelectedId(response.data.id);
      if (response.data.processing_status === "processed") toast.show("CV uploaded and processed. Review the extracted information.");
      else if (IN_PROGRESS.has(response.data.processing_status)) toast.show("CV uploaded. We are reading it now; you can leave this page.");
      else setError("Your CV was uploaded, but processing did not complete. The reason is shown with the document below; you may be able to try again.");
    } catch (err) {
      setError(errorMessage(err, "CV upload failed. Please try again."));
    } finally {
      setIsUploading(false);
    }
  }

  function handleFileInput(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) void upload(file);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files?.[0];
    if (file && canUpload) void upload(file);
  }

  function handleDocumentApproved(updated: CVDocument) {
    state.setData((data) => ({ ...data, documents: data.documents.map((d) => (d.id === updated.id ? updated : d)) }));
    toast.show("CV information approved. Activate it to use it for matching.");
    setError("");
  }

  async function activate() {
    if (!candidate || !selected) return;
    setIsActivating(true);
    setError("");
    try {
      await api.post(`/api/v1/candidates/${candidate.id}/cv/${selected.id}/activate`);
      await loadDocuments();
      toast.show("Active CV updated. Matching and applications now use this CV.");
    } catch (err) {
      setError(errorMessage(err, "Could not activate this CV. Please try again."));
    } finally {
      setIsActivating(false);
    }
  }

  async function confirmDeletion() {
    if (!confirmDelete) return;
    setDeleting(true);
    try {
      await deleteCV(confirmDelete.id);
      toast.show(`${confirmDelete.original_filename} deleted.`);
      setConfirmDelete(null);
      await loadDocuments();
    } catch (err) {
      setError(errorMessage(err, "Could not delete this CV."));
      setConfirmDelete(null);
    } finally {
      setDeleting(false);
    }
  }

  async function download(document: CVDocument) {
    try {
      await downloadCV(document.id, document.original_filename);
    } catch (err) {
      toast.show(errorMessage(err, "Could not download this CV."), "error");
    }
  }

  if (state.status === "loading" && !state.data) return <PageSkeleton />;

  if (!state.data) {
    return (
      <Alert tone="error" title="CV documents unavailable" action={<Button variant="secondary" size="sm" onClick={() => void state.reload()}>Try again</Button>}>
        {state.error}
      </Alert>
    );
  }

  if (!candidate) {
    return (
      <div>
        <PageHeader title="CV documents" description="Upload your CV and review the information CareerOS extracts from it." />
        <Card>
          <EmptyState icon="user" title="Create your candidate profile first" action={<Link to="/profile" className="btn">Create profile</Link>}>
            CVs belong to a candidate profile. Add your name and contact details, then come back to upload your CV.
          </EmptyState>
        </Card>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="CV documents"
        description="Upload a CV, review what AI extracted, correct anything that is wrong, then approve and activate it for matching."
        actions={
          <Button icon="upload" loading={isUploading} disabled={!canUpload} onClick={() => inputRef.current?.click()}>
            {isUploading ? "Uploading & extracting…" : "Upload CV"}
          </Button>
        }
      />
      <input ref={inputRef} type="file" accept=".pdf,.docx" hidden onChange={handleFileInput} disabled={isUploading} />

      <div
        className="card"
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        style={{
          marginBottom: 20,
          borderStyle: "dashed",
          borderWidth: 2,
          borderColor: dragging ? "var(--blue-500)" : "var(--border-strong)",
          background: dragging ? "var(--blue-50)" : "var(--surface)",
          transition: "all 120ms var(--ease)",
        }}
      >
        <div className="row" style={{ padding: "18px 22px", gap: 16 }}>
          <span className="stat-icon"><Icon name={isUploading ? "refresh" : "upload"} size={20} /></span>
          <div style={{ flex: 1 }}>
            <div className="text-strong">{isUploading ? "Uploading and extracting your CV…" : "Drag and drop a CV here, or choose a file"}</div>
            <div className="text-sm text-muted">PDF or DOCX, up to 5 MB. Its full text, including names and contact details, is sent to our AI provider (OpenAI) to be read. You then review the result.</div>
          </div>
          <Button variant="secondary" disabled={!canUpload} onClick={() => inputRef.current?.click()}>Choose file</Button>
        </div>
        {dataConfig.status === "error" ? (
          <div style={{ padding: "0 22px 16px" }}>
            <Alert tone="error">Upload settings could not be loaded, so uploads are paused. Refresh the page and try again.</Alert>
          </div>
        ) : (
          <label className="row text-sm" style={{ padding: "0 22px 16px", gap: 8, alignItems: "flex-start" }}>
            <input
              type="checkbox"
              checked={acknowledged}
              disabled={dataConfig.status !== "loaded"}
              onChange={(event) => setAcknowledged(event.target.checked)}
            />
            <span>
              {live && dataConfig.status === "loaded" && dataConfig.config.privacy_notice ? (
                <>
                  I have read the{" "}
                  <a href={dataConfig.config.privacy_notice.url} target="_blank" rel="noreferrer">privacy notice</a>{" "}
                  (version {dataConfig.config.privacy_notice.version}), which explains how my CV is processed.
                </>
              ) : (
                "I confirm this CV contains synthetic test data only: not a real person's CV or personal information."
              )}
            </span>
          </label>
        )}
      </div>

      {error && <div style={{ marginBottom: 16 }}><Alert tone="error">{error}</Alert></div>}

      <div className="grid-main-side grid-side-main">
        <Card title="Your documents" description={`${documents.length} uploaded`} bodyClassName="">
          {documents.length === 0 ? (
            <EmptyState icon="file" title="No CV uploaded yet">Upload your first CV to build your career profile.</EmptyState>
          ) : (
            <ul className="list" role="listbox" aria-label="CV documents">
              {documents.map((document) => {
                const status = documentStatus(document);
                const active = document.id === selected?.id;
                return (
                  <li key={document.id} role="option" aria-selected={active}>
                    <button
                      type="button"
                      className="list-item list-item-link"
                      onClick={() => {
                        setSelectedId(document.id);
                        setError("");
                      }}
                      style={{ width: "100%", border: 0, background: active ? "var(--blue-50)" : "transparent", textAlign: "left", cursor: "pointer", boxShadow: active ? "inset 3px 0 0 var(--blue-500)" : undefined }}
                    >
                      <Icon name="file" size={18} className="text-muted" />
                      <span style={{ flex: 1, minWidth: 0 }}>
                        <span className="text-strong truncate" style={{ display: "block" }}>{document.original_filename}</span>
                        <span className="text-xs text-muted">{formatFileSize(document.file_size)} · {formatDate(document.created_at)}</span>
                        <span className="row-wrap" style={{ marginTop: 6 }}>
                          <Badge tone={status.tone}>{status.label}</Badge>
                          {document.is_active && <Badge tone="navy">Active</Badge>}
                        </span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        <div className="stack">
          {!selected ? (
            <Card>
              <EmptyState icon="eye" title="Select a CV">Choose a document to see its extracted information.</EmptyState>
            </Card>
          ) : (
            <>
              <Card
                title={selected.original_filename}
                description={`Uploaded ${formatDate(selected.created_at)} · ${formatFileSize(selected.file_size)} · ${selected.file_type.replace(".", "").toUpperCase()}`}
                actions={
                  <div className="row-wrap">
                    <Button variant="secondary" size="sm" icon="download" onClick={() => void download(selected)}>Download</Button>
                    <Button
                      variant="danger"
                      size="sm"
                      icon="trash"
                      disabled={selected.is_active}
                      title={selected.is_active ? "Activate another CV before deleting this one." : undefined}
                      onClick={() => setConfirmDelete(selected)}
                    >
                      Delete
                    </Button>
                  </div>
                }
              >
                <div className="stack">
                  <div className="row-wrap">
                    <Badge tone={documentStatus(selected).tone} dot>{documentStatus(selected).label}</Badge>
                    {selected.is_active && <Badge tone="navy">Active CV for matching</Badge>}
                    {selected.reviewed_at && <span className="text-sm text-muted">Reviewed {formatDate(selected.reviewed_at)}</span>}
                  </div>
                  <ExtractedSummary document={selected} />
                  {selected.review_status === "approved" && !selected.is_active && (
                    <Alert tone="info" title="Approved but not active" action={<Button size="sm" loading={isActivating} onClick={() => void activate()} style={{ marginTop: 8 }}>Make this my active CV</Button>}>
                      Matching, skill-gap analysis, applications and interview preparation use your active CV.
                    </Alert>
                  )}
                  {(selected.processing_status === "failed" || selected.processing_status === "extraction_failed") && (
                    <ExtractionRetry
                      key={selected.id}
                      title={selected.processing_status === "failed" ? "The file could not be read" : "AI extraction failed"}
                      reason={selected.processing_failure_reason}
                      fallback="You can delete this document and upload a text-based PDF or DOCX."
                      version={`${selected.id}-${selected.processing_status}-${selected.processing_failure_reason}`}
                      loadStatus={(signal) => cvRetryStatus(selected.id, signal)}
                      retry={async () => {
                        const result = await retryCV(selected.id);
                        await loadDocuments();
                        if (result.processing_status === "processed") toast.show("Extraction succeeded. Review the extracted information.");
                        else toast.show("Extraction failed again.", "error");
                      }}
                    />
                  )}
                </div>
              </Card>

              {selected.processing_status === "processed" && selected.extracted_data ? (
                <Card title="Review extracted information" description="Correct anything AI got wrong. Only what you approve is used by CareerOS.">
                  <CVReviewForm key={`${selected.id}-${selected.review_status}`} document={selected} onApproved={handleDocumentApproved} />
                </Card>
              ) : (
                selected.processing_status !== "failed" &&
                selected.processing_status !== "extraction_failed" && (
                  <Card>
                    <EmptyState icon="clock" title="Extraction in progress">The extracted information appears here when processing finishes. This page updates by itself, and you can leave it.</EmptyState>
                  </Card>
                )
              )}
            </>
          )}
        </div>
      </div>

      {confirmDelete && (
        <Modal
          title="Delete this CV?"
          description={`"${confirmDelete.original_filename}" and its extracted information will be permanently deleted, along with any match assessments made with it. This cannot be undone.`}
          onClose={() => !deleting && setConfirmDelete(null)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setConfirmDelete(null)} disabled={deleting}>Cancel</Button>
              <Button variant="danger-solid" loading={deleting} onClick={() => void confirmDeletion()}>Delete permanently</Button>
            </>
          }
        />
      )}
    </div>
  );
}

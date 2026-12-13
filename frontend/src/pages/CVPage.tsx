import {
  useCallback,
  useEffect,
  useState,
  type ChangeEvent,
} from "react";
import axios from "axios";

import api from "../lib/api";
import type { Candidate } from "../types/candidate";
import type { CVDocument } from "../types/cv";

import CVReviewForm from "./CVReviewForm";
import "./CVPage.css";

const MAX_FILE_SIZE = 5 * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".pdf", ".docx"];

function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }

  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function getStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    uploaded: "Uploaded",
    text_extracted: "Extracting information",
    processed: "Processed successfully",
    failed: "Text extraction failed",
    extraction_failed: "AI extraction failed",
  };

  return labels[status] ?? status.replaceAll("_", " ");
}

function getDocumentStatusLabel(document: CVDocument): string {
  if (document.review_status === "approved") {
    return "Approved";
  }

  if (document.review_status === "rejected") {
    return "Rejected";
  }

  if (document.processing_status === "processed") {
    return "Ready for review";
  }

  return getStatusLabel(document.processing_status);
}

function getDocumentStatusClass(document: CVDocument): string {
  if (document.review_status === "approved") {
    return "approved";
  }

  if (document.review_status === "rejected") {
    return "rejected";
  }

  return document.processing_status;
}

export default function CVPage() {
  const [candidate, setCandidate] = useState<Candidate | null>(null);

  const [documents, setDocuments] = useState<CVDocument[]>([]);

  const [selectedDocument, setSelectedDocument] =
    useState<CVDocument | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isUploading, setIsUploading] = useState(false);
  const [isActivating, setIsActivating] = useState(false);

  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const loadDocuments = useCallback(async () => {
    const candidateResponse = await api.get<Candidate>(
      "/api/v1/candidates/me",
    );

    setCandidate(candidateResponse.data);

    const documentsResponse = await api.get<CVDocument[]>(
      "/api/v1/candidates/me/cvs",
    );

    setDocuments(documentsResponse.data);

    setSelectedDocument((previous) => {
      if (!previous) {
        return null;
      }

      return (
        documentsResponse.data.find(
          (document) => document.id === previous.id,
        ) ?? null
      );
    });
  }, []);

  useEffect(() => {
    let active = true;

    async function initialize() {
      try {
        await loadDocuments();
      } catch {
        if (active) {
          setError(
            "Could not load your CV documents. Please try again.",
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
  }, [loadDocuments]);

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];

    if (!file || !candidate) {
      return;
    }

    setError("");
    setSuccess("");

    const extension = file.name
      .substring(file.name.lastIndexOf("."))
      .toLowerCase();

    if (!ALLOWED_EXTENSIONS.includes(extension)) {
      setError("Only PDF and DOCX files are supported.");
      event.target.value = "";
      return;
    }

    if (file.size === 0) {
      setError("The selected file is empty.");
      event.target.value = "";
      return;
    }

    if (file.size > MAX_FILE_SIZE) {
      setError("The CV must not exceed 5 MB.");
      event.target.value = "";
      return;
    }

    const formData = new FormData();
    formData.append("file", file);

    setIsUploading(true);

    try {
      const response = await api.post<CVDocument>(
        `/api/v1/candidates/${candidate.id}/cv`,
        formData,
        {
          headers: {
            "Content-Type": "multipart/form-data",
          },
        },
      );

      const uploadedDocument = response.data;

      await loadDocuments();

      setSelectedDocument(uploadedDocument);

      if (uploadedDocument.processing_status === "processed") {
        setSuccess("Your CV was uploaded and processed successfully.");
      } else {
        setError(
          "Your CV was uploaded, but processing did not complete successfully.",
        );
      }
    } catch (err) {
      if (axios.isAxiosError(err)) {
        const detail = err.response?.data?.detail;

        setError(
          typeof detail === "string"
            ? detail
            : "CV upload failed. Please try again.",
        );
      } else {
        setError("An unexpected error occurred during upload.");
      }
    } finally {
      setIsUploading(false);
      event.target.value = "";
    }
  }

  function handleDocumentApproved(updatedDocument: CVDocument) {
    setSelectedDocument(updatedDocument);

    setDocuments((previous) =>
      previous.map((document) =>
        document.id === updatedDocument.id
          ? updatedDocument
          : document,
      ),
    );

    setSuccess(
      "Your CV information has been approved successfully.",
    );

    setError("");
  }

  async function handleActivateCV() {
    if (!candidate || !selectedDocument) {
      return;
    }

    if (selectedDocument.review_status !== "approved") {
      setError("Only approved CVs can be activated.");
      return;
    }

    if (selectedDocument.is_active) {
      setError("This CV is already active.");
      return;
    }

    setError("");
    setSuccess("");
    setIsActivating(true);

    try {
      await api.post(
        `/api/v1/candidates/${candidate.id}/cv/${selectedDocument.id}/activate`,
      );

      // Reload the list so the previously active CV is also updated.
      await loadDocuments();

      setSuccess(
        "Your active CV has been updated successfully.",
      );
    } catch (err) {
      if (axios.isAxiosError(err)) {
        const detail = err.response?.data?.detail;

        setError(
          typeof detail === "string"
            ? detail
            : "Could not activate this CV. Please try again.",
        );
      } else {
        setError(
          "An unexpected error occurred while activating your CV.",
        );
      }
    } finally {
      setIsActivating(false);
    }
  }

  if (isLoading) {
    return (
      <main className="cv-container">
        <p>Loading your CV documents...</p>
      </main>
    );
  }

  return (
    <main className="cv-container">
      <header className="cv-heading">
        <div>
          <h1>My CVs</h1>
          <p>
            Upload your CV and review the information extracted by CareerOS AI.
          </p>
        </div>
      </header>

      <section className="cv-upload-card">
        <div>
          <h2>Upload a CV</h2>
          <p>
            Supported formats: PDF and DOCX. Maximum size: 5 MB.
          </p>
        </div>

        <label className="cv-upload-button">
          {isUploading
            ? "Uploading and processing..."
            : "Choose CV file"}

          <input
            type="file"
            accept=".pdf,.docx"
            disabled={isUploading || !candidate}
            onChange={handleUpload}
          />
        </label>
      </section>

      {error && (
        <p className="cv-message cv-error" role="alert">
          {error}
        </p>
      )}

      {success && (
        <p className="cv-message cv-success" role="status">
          {success}
        </p>
      )}

      <section className="cv-content">
        <div className="cv-list-section">
          <h2>Uploaded documents</h2>

          {documents.length === 0 ? (
            <div className="cv-empty-state">
              <h3>No CV uploaded yet</h3>
              <p>
                Upload your first CV to begin building your career profile.
              </p>
            </div>
          ) : (
            <div className="cv-document-list">
              {documents.map((document) => (
                <button
                  type="button"
                  key={document.id}
                  className={`cv-document-item ${
                    selectedDocument?.id === document.id
                      ? "cv-document-selected"
                      : ""
                  }`}
                  onClick={() => {
                    setSelectedDocument(document);
                    setError("");
                    setSuccess("");
                  }}
                >
                  <span className="cv-document-name">
                    {document.original_filename}
                  </span>

                  <span className="cv-document-meta">
                    {formatFileSize(document.file_size)}
                    {" · "}
                    {new Date(
                      document.created_at,
                    ).toLocaleDateString()}
                  </span>

                  <span
                    className={`cv-status cv-status-${getDocumentStatusClass(document)}`}
                  >
                    {getDocumentStatusLabel(document)}
                  </span>

                  {document.is_active && (
                    <span className="cv-active-badge">
                      Active CV
                    </span>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="cv-details-section">
          <h2>CV information</h2>

          {!selectedDocument ? (
            <div className="cv-empty-state">
              <p>
                Select an uploaded CV to view its extracted information.
              </p>
            </div>
          ) : (
            <>
              <h3>{selectedDocument.original_filename}</h3>

              <p>
                Processing status:{" "}
                <strong>
                  {getStatusLabel(
                    selectedDocument.processing_status,
                  )}
                </strong>
              </p>

              <p>
                Review status:{" "}
                <strong>
                  {selectedDocument.review_status.replaceAll(
                    "_",
                    " ",
                  )}
                </strong>
              </p>

              {selectedDocument.is_active && (
                <p className="cv-active-message">
                  This is your currently active CV.
                </p>
              )}

              {selectedDocument.review_status === "approved" &&
                !selectedDocument.is_active && (
                  <button
                    type="button"
                    className="cv-activate-button"
                    onClick={handleActivateCV}
                    disabled={isActivating}
                  >
                    {isActivating
                      ? "Activating..."
                      : "Activate this CV"}
                  </button>
                )}

              {selectedDocument.processing_status === "processed" &&
              selectedDocument.extracted_data ? (
                <CVReviewForm
                  key={selectedDocument.id}
                  document={selectedDocument}
                  onApproved={handleDocumentApproved}
                />
              ) : (
                <p>
                  Extracted information is not available yet.
                  Check the processing status before continuing.
                </p>
              )}
            </>
          )}
        </div>
      </section>
    </main>
  );
}

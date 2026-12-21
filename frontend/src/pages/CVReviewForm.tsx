
import { useState, type FormEvent } from "react";
import axios from "axios";

import ExtractionReviewNote from "../components/ai/ExtractionReviewNote";
import { withoutReview } from "../lib/extractionReview";
import { Button, Modal } from "../components/ui/primitives";
import api from "../lib/api";
import type {
  CVDocument,
  CVExtraction,
  EducationEntry,
  WorkExperienceEntry,
  ProjectEntry,
  CertificationEntry,
} from "../types/cv";

interface CVReviewFormProps {
  document: CVDocument;
  onApproved: (document: CVDocument) => void;
}

function createReviewData(data: CVExtraction): CVExtraction {
  return {
    // The review block (what to check) is shown, never sent back as data.
    ...withoutReview(data),
    education: data.education ?? [],
    work_experience: data.work_experience ?? [],
    projects: data.projects ?? [],
    certifications: data.certifications ?? [],
    skills: data.skills ?? [],
  };
}

export default function CVReviewForm({
  document,
  onApproved,
}: CVReviewFormProps) {
  const [form, setForm] = useState<CVExtraction>(() =>
    createReviewData(document.extracted_data as CVExtraction),
  );

  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [confirming, setConfirming] = useState(false);

  function updateField<K extends keyof CVExtraction>(
    field: K,
    value: CVExtraction[K],
  ) {
    setForm((previous) => ({
      ...previous,
      [field]: value,
    }));
  }

  function updateEducation(
    index: number,
    field: keyof EducationEntry,
    value: string | null,
  ) {
    setForm((previous) => ({
      ...previous,
      education: previous.education.map((entry, i) =>
        i === index ? { ...entry, [field]: value } : entry,
      ),
    }));
  }

  function addEducation() {
    setForm((previous) => ({
      ...previous,
      education: [
        ...previous.education,
        {
          institution: "",
          qualification: "",
          field_of_study: "",
          start_date: "",
          end_date: "",
        },
      ],
    }));
  }

  function removeEducation(index: number) {
    setForm((previous) => ({
      ...previous,
      education: previous.education.filter((_, i) => i !== index),
    }));
  }

  function updateWorkExperience(
    index: number,
    field: keyof WorkExperienceEntry,
    value: string | string[] | null,
  ) {
    setForm((previous) => ({
      ...previous,
      work_experience: previous.work_experience.map((entry, i) =>
        i === index ? { ...entry, [field]: value } : entry,
      ),
    }));
  }

  function addWorkExperience() {
    setForm((previous) => ({
      ...previous,
      work_experience: [
        ...previous.work_experience,
        {
          job_title: "",
          company: "",
          location: "",
          start_date: "",
          end_date: "",
          responsibilities: [],
        },
      ],
    }));
  }

  function removeWorkExperience(index: number) {
    setForm((previous) => ({
      ...previous,
      work_experience: previous.work_experience.filter(
        (_, i) => i !== index,
      ),
    }));
  }

  function updateProject(
    index: number,
    field: keyof ProjectEntry,
    value: string | string[] | null,
  ) {
    setForm((previous) => ({
      ...previous,
      projects: previous.projects.map((entry, i) =>
        i === index ? { ...entry, [field]: value } : entry,
      ),
    }));
  }

  function addProject() {
    setForm((previous) => ({
      ...previous,
      projects: [
        ...previous.projects,
        {
          name: "",
          description: "",
          technologies: [],
        },
      ],
    }));
  }

  function removeProject(index: number) {
    setForm((previous) => ({
      ...previous,
      projects: previous.projects.filter((_, i) => i !== index),
    }));
  }

  function updateCertification(
    index: number,
    field: keyof CertificationEntry,
    value: string | null,
  ) {
    setForm((previous) => ({
      ...previous,
      certifications: previous.certifications.map((entry, i) =>
        i === index ? { ...entry, [field]: value } : entry,
      ),
    }));
  }

  function addCertification() {
    setForm((previous) => ({
      ...previous,
      certifications: [
        ...previous.certifications,
        {
          name: "",
          issuing_organization: "",
          date_obtained: "",
        },
      ],
    }));
  }

  function removeCertification(index: number) {
    setForm((previous) => ({
      ...previous,
      certifications: previous.certifications.filter(
        (_, i) => i !== index,
      ),
    }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!form.full_name?.trim() || !form.email?.trim()) {
      setError("Full name and email address are required.");
      return;
    }

    setError("");
    setConfirming(true);
  }

  async function approve() {
    setConfirming(false);
    setIsSaving(true);
    setError("");
    setSuccess("");

    try {
      const response = await api.post<CVDocument>(
        `/api/v1/candidates/${document.candidate_id}/cv/${document.id}/approve`,
        form,
      );

      setSuccess("Your CV information has been approved.");
      onApproved(response.data);
    } catch (err) {
      if (axios.isAxiosError(err)) {
        const detail = err.response?.data?.detail;

        setError(
          typeof detail === "string"
            ? detail
            : "Could not approve your CV information.",
        );
      } else {
        setError("An unexpected error occurred.");
      }
    } finally {
      setIsSaving(false);
    }
  }

  if (document.review_status === "approved") {
    return (
      <p className="cv-message cv-success">
        This CV has already been approved.
      </p>
    );
  }

  return (
    <form className="cv-review-form" onSubmit={handleSubmit}>
      <div className="cv-review-heading">
        <h3>Review your extracted information</h3>
        <p>
          CareerOS AI has extracted the information below. Check and correct
          every section before approving it.
        </p>
      </div>

      <ExtractionReviewNote data={document.extracted_data} subject="extraction" />

      <h4>1. Personal information</h4>

      <label htmlFor="review-full-name">Full name *</label>
      <input
        id="review-full-name"
        value={form.full_name ?? ""}
        required
        onChange={(event) =>
          updateField("full_name", event.target.value)
        }
      />

      <label htmlFor="review-email">Email address *</label>
      <input
        id="review-email"
        type="email"
        value={form.email ?? ""}
        required
        onChange={(event) =>
          updateField("email", event.target.value)
        }
      />

      <label htmlFor="review-phone">Phone number</label>
      <input
        id="review-phone"
        value={form.phone ?? ""}
        onChange={(event) =>
          updateField("phone", event.target.value)
        }
      />

      <label htmlFor="review-location">Location</label>
      <input
        id="review-location"
        value={form.location ?? ""}
        onChange={(event) =>
          updateField("location", event.target.value)
        }
      />

      <h4>2. Professional information</h4>

      <label htmlFor="review-headline">Professional headline</label>
      <input
        id="review-headline"
        value={form.professional_headline ?? ""}
        onChange={(event) =>
          updateField("professional_headline", event.target.value)
        }
      />

      <label htmlFor="review-summary">Professional summary</label>
      <textarea
        id="review-summary"
        rows={6}
        value={form.professional_summary ?? ""}
        onChange={(event) =>
          updateField("professional_summary", event.target.value)
        }
      />

      <label htmlFor="review-skills">
        Skills (separate each skill with a comma)
      </label>
      <textarea
        id="review-skills"
        rows={4}
        value={form.skills.join(", ")}
        onChange={(event) =>
          updateField(
            "skills",
            event.target.value
              .split(",")
              .map((skill) => skill.trim())
              .filter(Boolean),
          )
        }
      />

      <h4>3. Education</h4>

      {form.education.map((entry, index) => (
        <div className="cv-review-preserved" key={`education-${index}`}>
          <h5>Education {index + 1}</h5>

          <label>Institution</label>
          <input
            value={entry.institution ?? ""}
            onChange={(event) =>
              updateEducation(index, "institution", event.target.value)
            }
          />

          <label>Qualification</label>
          <input
            value={entry.qualification ?? ""}
            onChange={(event) =>
              updateEducation(index, "qualification", event.target.value)
            }
          />

          <label>Field of study</label>
          <input
            value={entry.field_of_study ?? ""}
            onChange={(event) =>
              updateEducation(index, "field_of_study", event.target.value)
            }
          />

          <label>Start date</label>
          <input
            value={entry.start_date ?? ""}
            onChange={(event) =>
              updateEducation(index, "start_date", event.target.value)
            }
          />

          <label>End date</label>
          <input
            value={entry.end_date ?? ""}
            onChange={(event) =>
              updateEducation(index, "end_date", event.target.value)
            }
          />

          <button
            type="button"
            className="cv-remove-button"
            onClick={() => removeEducation(index)}
          >
            Remove education
          </button>
        </div>
      ))}

      <button type="button" className="cv-add-button" onClick={addEducation}>
        + Add education
      </button>

      <h4>4. Work experience</h4>

      {form.work_experience.map((entry, index) => (
        <div className="cv-review-preserved" key={`experience-${index}`}>
          <h5>Work experience {index + 1}</h5>

          <label>Job title</label>
          <input
            value={entry.job_title ?? ""}
            onChange={(event) =>
              updateWorkExperience(index, "job_title", event.target.value)
            }
          />

          <label>Company</label>
          <input
            value={entry.company ?? ""}
            onChange={(event) =>
              updateWorkExperience(index, "company", event.target.value)
            }
          />

          <label>Location</label>
          <input
            value={entry.location ?? ""}
            onChange={(event) =>
              updateWorkExperience(index, "location", event.target.value)
            }
          />

          <label>Start date</label>
          <input
            value={entry.start_date ?? ""}
            onChange={(event) =>
              updateWorkExperience(index, "start_date", event.target.value)
            }
          />

          <label>End date</label>
          <input
            value={entry.end_date ?? ""}
            onChange={(event) =>
              updateWorkExperience(index, "end_date", event.target.value)
            }
          />

          <label>Responsibilities (separate each with a new line)</label>
          <textarea
            rows={5}
            value={entry.responsibilities.join("\n")}
            onChange={(event) =>
              updateWorkExperience(
                index,
                "responsibilities",
                event.target.value
                  .split("\n")
                  .map((item) => item.trim())
                  .filter(Boolean),
              )
            }
          />

          <button
            type="button"
            className="cv-remove-button"
            onClick={() => removeWorkExperience(index)}
          >
            Remove work experience
          </button>
        </div>
      ))}

      <button
        type="button"
        className="cv-add-button"
        onClick={addWorkExperience}
      >
        + Add work experience
      </button>

      <h4>5. Projects</h4>

      {form.projects.map((entry, index) => (
        <div className="cv-review-preserved" key={`project-${index}`}>
          <h5>Project {index + 1}</h5>

          <label>Project name</label>
          <input
            value={entry.name ?? ""}
            onChange={(event) =>
              updateProject(index, "name", event.target.value)
            }
          />

          <label>Description</label>
          <textarea
            rows={4}
            value={entry.description ?? ""}
            onChange={(event) =>
              updateProject(index, "description", event.target.value)
            }
          />

          <label>Technologies (separate with commas)</label>
          <textarea
            rows={3}
            value={entry.technologies.join(", ")}
            onChange={(event) =>
              updateProject(
                index,
                "technologies",
                event.target.value
                  .split(",")
                  .map((item) => item.trim())
                  .filter(Boolean),
              )
            }
          />

          <button
            type="button"
            className="cv-remove-button"
            onClick={() => removeProject(index)}
          >
            Remove project
          </button>
        </div>
      ))}

      <button type="button" className="cv-add-button" onClick={addProject}>
        + Add project
      </button>

      <h4>6. Certifications</h4>

      {form.certifications.map((entry, index) => (
        <div className="cv-review-preserved" key={`certification-${index}`}>
          <h5>Certification {index + 1}</h5>

          <label>Certification name</label>
          <input
            value={entry.name ?? ""}
            onChange={(event) =>
              updateCertification(index, "name", event.target.value)
            }
          />

          <label>Issuing organisation</label>
          <input
            value={entry.issuing_organization ?? ""}
            onChange={(event) =>
              updateCertification(
                index,
                "issuing_organization",
                event.target.value,
              )
            }
          />

          <label>Date obtained</label>
          <input
            value={entry.date_obtained ?? ""}
            onChange={(event) =>
              updateCertification(index, "date_obtained", event.target.value)
            }
          />

          <button
            type="button"
            className="cv-remove-button"
            onClick={() => removeCertification(index)}
          >
            Remove certification
          </button>
        </div>
      ))}

      <button
        type="button"
        className="cv-add-button"
        onClick={addCertification}
      >
        + Add certification
      </button>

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

      <button
        type="submit"
        className="cv-approve-button"
        disabled={isSaving}
      >
        {isSaving ? "Approving..." : "Approve CV information"}
      </button>

      {confirming && (
        <Modal
          title="Approve your CV information?"
          description="Have you checked every section? Approving saves this information to your candidate profile, and only approved information is used by CareerOS."
          onClose={() => setConfirming(false)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setConfirming(false)}>Keep reviewing</Button>
              <Button onClick={() => void approve()}>Approve</Button>
            </>
          }
        />
      )}
    </form>
  );
}

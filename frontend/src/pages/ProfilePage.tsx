
import { useEffect, useState, type FormEvent } from "react";
import axios from "axios";

import api from "../lib/api";
import type {
  Candidate,
  CandidateCreate,
} from "../types/candidate";

import "./ProfilePage.css";

const emptyForm: CandidateCreate = {
  full_name: "",
  email: "",
  phone: "",
  location: "",
  professional_headline: "",
  professional_summary: "",
};

export default function ProfilePage() {
  const [form, setForm] = useState<CandidateCreate>(emptyForm);
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    let active = true;

    async function loadProfile() {
      try {
        const response = await api.get<Candidate>(
          "/api/v1/candidates/me",
        );

        if (!active) return;

        setCandidate(response.data);
        setForm({
          full_name: response.data.full_name,
          email: response.data.email,
          phone: response.data.phone ?? "",
          location: response.data.location ?? "",
          professional_headline:
            response.data.professional_headline ?? "",
          professional_summary:
            response.data.professional_summary ?? "",
        });
      } catch (err) {
        if (!active) return;

        if (
          axios.isAxiosError(err) &&
          err.response?.status === 404
        ) {
          setCandidate(null);
        } else {
          setError("Could not load your profile. Please try again.");
        }
      } finally {
        if (active) setIsLoading(false);
      }
    }

    void loadProfile();

    return () => {
      active = false;
    };
  }, []);

  function updateField(
    field: keyof CandidateCreate,
    value: string,
  ) {
    setForm((previous) => ({
      ...previous,
      [field]: value,
    }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    setError("");
    setSuccess("");
    setIsSaving(true);

    const payload: CandidateCreate = {
      full_name: form.full_name.trim(),
      email: form.email.trim().toLowerCase(),
      phone: form.phone?.trim() || null,
      location: form.location?.trim() || null,
      professional_headline:
        form.professional_headline?.trim() || null,
      professional_summary:
        form.professional_summary?.trim() || null,
    };

    try {
      const response = candidate
        ? await api.put<Candidate>(
            `/api/v1/candidates/${candidate.id}`,
            payload,
          )
        : await api.post<Candidate>(
            "/api/v1/candidates",
            payload,
          );

      setCandidate(response.data);
      setSuccess("Your profile has been saved successfully.");
    } catch (err) {
      if (axios.isAxiosError(err)) {
        const detail = err.response?.data?.detail;

        setError(
          typeof detail === "string"
            ? detail
            : "Could not save your profile. Please try again.",
        );
      } else {
        setError("An unexpected error occurred.");
      }
    } finally {
      setIsSaving(false);
    }
  }

  if (isLoading) {
    return <main className="profile-container">Loading your profile...</main>;
  }

  return (
    <main className="profile-container">
      <header className="profile-heading">
        <div>
          <h1>My Profile</h1>
          <p>Manage your personal and professional information.</p>
        </div>
      </header>

      <form className="profile-card" onSubmit={handleSubmit}>
        <h2>Personal information</h2>

        <label htmlFor="full_name">Full name</label>
        <input
          id="full_name"
          required
          minLength={2}
          maxLength={150}
          value={form.full_name}
          onChange={(e) => updateField("full_name", e.target.value)}
        />

        <label htmlFor="email">Email address</label>
        <input
          id="email"
          type="email"
          required
          value={form.email}
          onChange={(e) => updateField("email", e.target.value)}
        />

        <label htmlFor="phone">Phone number</label>
        <input
          id="phone"
          maxLength={30}
          value={form.phone ?? ""}
          onChange={(e) => updateField("phone", e.target.value)}
        />

        <label htmlFor="location">Location</label>
        <input
          id="location"
          maxLength={150}
          value={form.location ?? ""}
          onChange={(e) => updateField("location", e.target.value)}
        />

        <h2>Professional information</h2>

        <label htmlFor="professional_headline">
          Professional headline
        </label>
        <input
          id="professional_headline"
          maxLength={255}
          placeholder="e.g. Python Backend Developer"
          value={form.professional_headline ?? ""}
          onChange={(e) =>
            updateField("professional_headline", e.target.value)
          }
        />

        <label htmlFor="professional_summary">
          Professional summary
        </label>
        <textarea
          id="professional_summary"
          rows={5}
          value={form.professional_summary ?? ""}
          onChange={(e) =>
            updateField("professional_summary", e.target.value)
          }
        />

        {error && <p className="profile-error">{error}</p>}
        {success && <p className="profile-success">{success}</p>}

        <button type="submit" disabled={isSaving}>
          {isSaving
            ? "Saving..."
            : candidate
              ? "Save changes"
              : "Create profile"}
        </button>
      </form>
    </main>
  );
}

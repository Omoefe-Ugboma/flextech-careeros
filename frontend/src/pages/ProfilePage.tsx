import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import Icon, { type IconName } from "../components/ui/Icon";
import { Alert, Button, Card, EmptyState, PageHeader, PageSkeleton, ProgressBar } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import { useAuth } from "../context/useAuth";
import {
  errorMessage,
  getCandidateOrNull,
  getProfileDetails,
  saveCandidate,
  saveProfileDetails,
} from "../lib/careerApi";
import { initials } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import type { Candidate, CandidateCreate } from "../types/candidate";
import type {
  CareerPreferences,
  Completeness,
  EmploymentType,
  ProfileDetails,
  ProfileDetailsRead,
  Proficiency,
  Seniority,
  WorkArrangement,
} from "../types/career";

const EMPTY_PREFERENCES: CareerPreferences = {
  target_roles: [],
  preferred_locations: [],
  work_arrangements: [],
  employment_types: [],
  seniority: null,
  notice_period: null,
  salary_expectation: null,
  open_to_relocation: false,
};

const EMPTY_DETAILS: ProfileDetails = {
  skills: [],
  education: [],
  experience: [],
  certifications: [],
  languages: [],
  projects: [],
  links: [],
  preferences: EMPTY_PREFERENCES,
};

type TabKey = "basics" | "experience" | "education" | "skills" | "credentials" | "links" | "preferences";

const TABS: { key: TabKey; label: string; icon: IconName }[] = [
  { key: "basics", label: "Personal", icon: "user" },
  { key: "experience", label: "Experience", icon: "briefcase" },
  { key: "education", label: "Education", icon: "graduation" },
  { key: "skills", label: "Skills & languages", icon: "sparkles" },
  { key: "credentials", label: "Certifications & projects", icon: "award" },
  { key: "links", label: "Links", icon: "link" },
  { key: "preferences", label: "Career preferences", icon: "compass" },
];

// --------------------------------------------------------- list editor

interface FieldDef<T> {
  key: keyof T & string;
  label: string;
  required?: boolean;
  placeholder?: string;
  multiline?: boolean;
  type?: "text" | "url";
  options?: { value: string; label: string }[];
  maxLength?: number;
  span?: boolean;
}

function ListEditor<T extends object>({
  items,
  onChange,
  fields,
  empty,
  addLabel,
  title,
  summary,
  blank,
  icon,
}: {
  items: T[];
  onChange: (items: T[]) => void;
  fields: FieldDef<T>[];
  empty: string;
  addLabel: string;
  title: string;
  summary: (item: T) => { primary: string; secondary?: string };
  blank: T;
  icon: IconName;
}) {
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState<T>(blank);
  const [problem, setProblem] = useState("");

  function start(index: number | null) {
    setDraft(index === null ? blank : { ...items[index] });
    setEditing(index === null ? -1 : index);
    setProblem("");
  }

  function commit() {
    const missing = fields.find((f) => f.required && !String((draft as Record<string, unknown>)[f.key] ?? "").trim());
    if (missing) {
      setProblem(`${missing.label} is required.`);
      return;
    }
    const cleaned = Object.fromEntries(
      Object.entries(draft as Record<string, unknown>).map(([k, v]) => [k, typeof v === "string" ? v.trim() || null : v]),
    ) as T;
    onChange(editing === -1 ? [...items, cleaned] : items.map((item, i) => (i === editing ? cleaned : item)));
    setEditing(null);
  }

  return (
    <Card
      title={title}
      actions={editing === null && <Button size="sm" variant="secondary" icon="plus" onClick={() => start(null)}>{addLabel}</Button>}
      bodyClassName=""
    >
      {items.length === 0 && editing === null && <EmptyState icon={icon} title={empty} />}
      {items.length > 0 && (
        <ul className="list">
          {items.map((item, index) => {
            const { primary, secondary } = summary(item);
            return (
              <li key={index} className="list-item">
                <span className="stat-icon" style={{ width: 34, height: 34 }}>
                  <Icon name={icon} size={16} />
                </span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div className="text-strong">{primary}</div>
                  {secondary && <div className="text-sm text-muted">{secondary}</div>}
                </div>
                <Button size="sm" variant="ghost" icon="edit" onClick={() => start(index)} aria-label={`Edit ${primary}`} />
                <Button size="sm" variant="ghost" icon="trash" onClick={() => onChange(items.filter((_, i) => i !== index))} aria-label={`Remove ${primary}`} />
              </li>
            );
          })}
        </ul>
      )}
      {editing !== null && (
        <div className="card-body" style={{ borderTop: items.length ? "1px solid var(--border)" : undefined, background: "var(--surface-muted)" }}>
          <div className="form-grid">
            {fields.map((field) => {
              const value = String((draft as Record<string, unknown>)[field.key] ?? "");
              const id = `edit-${title}-${field.key}`.replace(/\s+/g, "-");
              const set = (next: string) => setDraft({ ...draft, [field.key]: next });
              return (
                <div key={field.key} className={`field ${field.span || field.multiline ? "span-2" : ""}`}>
                  <label className="field-label" htmlFor={id}>
                    {field.label}
                    {field.required && " *"}
                  </label>
                  {field.options ? (
                    <select id={id} className="select" value={value} onChange={(e) => set(e.target.value)}>
                      {field.options.map((o) => (
                        <option key={o.value} value={o.value}>{o.label}</option>
                      ))}
                    </select>
                  ) : field.multiline ? (
                    <textarea id={id} className="textarea" value={value} maxLength={field.maxLength} placeholder={field.placeholder} onChange={(e) => set(e.target.value)} />
                  ) : (
                    <input id={id} className="input" type={field.type ?? "text"} value={value} maxLength={field.maxLength ?? 150} placeholder={field.placeholder} onChange={(e) => set(e.target.value)} />
                  )}
                </div>
              );
            })}
          </div>
          {problem && <p className="field-error" style={{ marginTop: 8 }}>{problem}</p>}
          <div className="form-actions" style={{ marginTop: 16 }}>
            <Button variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
            <Button onClick={commit}>{editing === -1 ? "Add" : "Update"}</Button>
          </div>
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------- tag input

function TagInput({ label, values, onChange, placeholder, max = 100, id }: { label: string; values: string[]; onChange: (v: string[]) => void; placeholder?: string; max?: number; id: string }) {
  const [text, setText] = useState("");
  function add() {
    const parts = text.split(",").map((p) => p.trim()).filter(Boolean);
    const existing = new Set(values.map((v) => v.toLowerCase()));
    const next = [...values];
    for (const part of parts) {
      if (!existing.has(part.toLowerCase()) && next.length < max) {
        next.push(part.slice(0, 60));
        existing.add(part.toLowerCase());
      }
    }
    onChange(next);
    setText("");
  }
  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>{label}</label>
      <div className="row" style={{ gap: 8 }}>
        <input
          id={id}
          className="input"
          value={text}
          placeholder={placeholder}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              add();
            }
          }}
        />
        <Button variant="secondary" onClick={add} disabled={!text.trim()}>Add</Button>
      </div>
      {values.length > 0 && (
        <div className="row-wrap" style={{ marginTop: 6 }}>
          {values.map((value) => (
            <span key={value} className="chip">
              {value}
              <button type="button" onClick={() => onChange(values.filter((v) => v !== value))} aria-label={`Remove ${value}`}>
                <Icon name="x" size={12} />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function CheckGroup<T extends string>({ legend, options, values, onChange }: { legend: string; options: { value: T; label: string }[]; values: T[]; onChange: (v: T[]) => void }) {
  return (
    <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
      <legend className="field-label" style={{ marginBottom: 6 }}>{legend}</legend>
      <div className="row-wrap" style={{ gap: 14 }}>
        {options.map((option) => (
          <label key={option.value} className="checkbox">
            <input
              type="checkbox"
              checked={values.includes(option.value)}
              onChange={(e) => onChange(e.target.checked ? [...values, option.value] : values.filter((v) => v !== option.value))}
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

// ---------------------------------------------------------------- page

export default function ProfilePage() {
  const state = useAsync(
    async (signal) => {
      const candidate = await getCandidateOrNull(signal);
      const details = candidate ? await getProfileDetails(signal) : null;
      return { candidate, details };
    },
    [],
    "Could not load your profile.",
  );

  if (state.status === "loading") return <PageSkeleton />;
  if (!state.data) {
    return <Alert tone="error" title="Profile unavailable" action={<Button variant="secondary" size="sm" onClick={() => void state.reload()}>Try again</Button>}>{state.error}</Alert>;
  }
  return <ProfileEditor initialCandidate={state.data.candidate} initialDetails={state.data.details} />;
}

function ProfileEditor({ initialCandidate, initialDetails }: { initialCandidate: Candidate | null; initialDetails: ProfileDetailsRead | null }) {
  const { user } = useAuth();
  const toast = useToast();
  const [tab, setTab] = useState<TabKey>("basics");
  const [candidate, setCandidate] = useState<Candidate | null>(initialCandidate);
  const [form, setForm] = useState<CandidateCreate>(() => ({
    full_name: initialCandidate?.full_name ?? "",
    email: initialCandidate?.email ?? user?.email ?? "",
    phone: initialCandidate?.phone ?? "",
    location: initialCandidate?.location ?? "",
    professional_headline: initialCandidate?.professional_headline ?? "",
    professional_summary: initialCandidate?.professional_summary ?? "",
  }));
  const [details, setDetails] = useState<ProfileDetails>(() =>
    initialDetails
      ? { ...EMPTY_DETAILS, ...initialDetails.details, preferences: { ...EMPTY_PREFERENCES, ...initialDetails.details.preferences } }
      : EMPTY_DETAILS,
  );
  const [completeness, setCompleteness] = useState<Completeness | null>(initialDetails?.completeness ?? null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  function updateDetails(patch: Partial<ProfileDetails>) {
    setDetails((d) => ({ ...d, ...patch }));
    setDirty(true);
  }

  function updatePrefs(patch: Partial<CareerPreferences>) {
    updateDetails({ preferences: { ...details.preferences, ...patch } });
  }

  async function saveBasics(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const saved = await saveCandidate(candidate, {
        full_name: form.full_name.trim(),
        email: form.email.trim().toLowerCase(),
        phone: form.phone?.trim() || null,
        location: form.location?.trim() || null,
        professional_headline: form.professional_headline?.trim() || null,
        professional_summary: form.professional_summary?.trim() || null,
      });
      const created = candidate === null;
      setCandidate(saved);
      const read = await getProfileDetails();
      setCompleteness(read.completeness);
      toast.show(created ? "Profile created. Next, upload your CV." : "Personal information saved.");
    } catch (err) {
      setError(errorMessage(err, "Could not save your profile. Please try again."));
    } finally {
      setSaving(false);
    }
  }

  async function saveDetails() {
    setSaving(true);
    setError("");
    try {
      const read = await saveProfileDetails(details);
      setDetails({ ...EMPTY_DETAILS, ...read.details });
      setCompleteness(read.completeness);
      setDirty(false);
      toast.show("Profile saved.");
    } catch (err) {
      setError(errorMessage(err, "Some details could not be saved. Check the highlighted values and try again."));
    } finally {
      setSaving(false);
    }
  }

  const hasProfile = candidate !== null;
  const percent = completeness?.percent ?? 0;

  return (
    <div>
      <PageHeader
        title="Profile"
        description="Your professional identity. CareerOS uses only what you save here and in your approved CVs."
        actions={
          hasProfile && tab !== "basics" ? (
            <Button icon="check" loading={saving} disabled={!dirty} onClick={() => void saveDetails()}>
              {dirty ? "Save changes" : "Saved"}
            </Button>
          ) : undefined
        }
      />

      <div className="grid-main-side">
        <div className="stack">
          {!hasProfile && (
            <Alert tone="info" title="Create your candidate profile">
              Start with your name and contact details. You can add experience, skills and preferences once the profile exists.
            </Alert>
          )}
          {error && <Alert tone="error">{error}</Alert>}

          <div className="tabs" role="tablist" aria-label="Profile sections">
            {TABS.map((t) => (
              <button
                key={t.key}
                role="tab"
                type="button"
                className="tab"
                aria-selected={tab === t.key}
                disabled={!hasProfile && t.key !== "basics"}
                onClick={() => setTab(t.key)}
              >
                {t.label}
              </button>
            ))}
          </div>

          {tab === "basics" && (
            <form className="card" onSubmit={saveBasics}>
              <div className="card-header"><div><h2>Personal & contact information</h2><p>Used on your profile and for applications you prepare.</p></div></div>
              <div className="card-body form-grid">
                <div className="field">
                  <label className="field-label" htmlFor="full_name">Full name *</label>
                  <input id="full_name" className="input" required minLength={2} maxLength={150} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
                </div>
                <div className="field">
                  <label className="field-label" htmlFor="email">Email *</label>
                  <input id="email" className="input" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
                </div>
                <div className="field">
                  <label className="field-label" htmlFor="phone">Phone</label>
                  <input id="phone" className="input" maxLength={30} value={form.phone ?? ""} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
                </div>
                <div className="field">
                  <label className="field-label" htmlFor="location">Location</label>
                  <input id="location" className="input" maxLength={150} placeholder="City, Country" value={form.location ?? ""} onChange={(e) => setForm({ ...form, location: e.target.value })} />
                </div>
                <div className="field span-2">
                  <label className="field-label" htmlFor="headline">Professional headline</label>
                  <input id="headline" className="input" maxLength={255} placeholder="e.g. Senior Backend Engineer · Python, AWS" value={form.professional_headline ?? ""} onChange={(e) => setForm({ ...form, professional_headline: e.target.value })} />
                </div>
                <div className="field span-2">
                  <label className="field-label" htmlFor="summary">Professional summary</label>
                  <textarea id="summary" className="textarea" rows={5} value={form.professional_summary ?? ""} onChange={(e) => setForm({ ...form, professional_summary: e.target.value })} />
                </div>
              </div>
              <div className="card-footer form-actions">
                <Button type="submit" loading={saving}>{hasProfile ? "Save personal information" : "Create profile"}</Button>
              </div>
            </form>
          )}

          {tab === "experience" && (
            <ListEditor
              title="Work experience"
              icon="briefcase"
              items={details.experience}
              onChange={(experience) => updateDetails({ experience })}
              addLabel="Add role"
              empty="No work experience added"
              blank={{ job_title: "", company: "", location: "", start_date: "", end_date: "", description: "" }}
              summary={(e) => ({ primary: `${e.job_title} · ${e.company}`, secondary: [e.start_date, e.end_date || (e.start_date ? "Present" : "")].filter(Boolean).join(" – ") || e.location || undefined })}
              fields={[
                { key: "job_title", label: "Job title", required: true },
                { key: "company", label: "Company", required: true },
                { key: "location", label: "Location" },
                { key: "start_date", label: "Start", placeholder: "e.g. Mar 2021", maxLength: 30 },
                { key: "end_date", label: "End", placeholder: "e.g. Present", maxLength: 30 },
                { key: "description", label: "What you did", multiline: true, maxLength: 3000, placeholder: "Responsibilities and achievements you can evidence." },
              ]}
            />
          )}

          {tab === "education" && (
            <ListEditor
              title="Education"
              icon="graduation"
              items={details.education}
              onChange={(education) => updateDetails({ education })}
              addLabel="Add education"
              empty="No education added"
              blank={{ institution: "", qualification: "", field_of_study: "", start_date: "", end_date: "" }}
              summary={(e) => ({ primary: e.qualification ? `${e.qualification}${e.field_of_study ? `, ${e.field_of_study}` : ""}` : e.institution, secondary: [e.institution, [e.start_date, e.end_date].filter(Boolean).join(" – ")].filter(Boolean).join(" · ") })}
              fields={[
                { key: "institution", label: "Institution", required: true, span: true },
                { key: "qualification", label: "Qualification", placeholder: "e.g. BSc" },
                { key: "field_of_study", label: "Field of study" },
                { key: "start_date", label: "Start", maxLength: 30 },
                { key: "end_date", label: "End", maxLength: 30 },
              ]}
            />
          )}

          {tab === "skills" && (
            <>
              <Card title="Skills" description="Skills you can evidence. Your approved CV's skills are also used for matching.">
                <TagInput id="skills" label="Add skills (comma-separated)" values={details.skills} onChange={(skills) => updateDetails({ skills })} placeholder="e.g. Python, PostgreSQL" />
              </Card>
              <ListEditor
                title="Languages"
                icon="globe"
                items={details.languages}
                onChange={(languages) => updateDetails({ languages })}
                addLabel="Add language"
                empty="No languages added"
                blank={{ language: "", proficiency: "professional" as Proficiency }}
                summary={(l) => ({ primary: l.language, secondary: l.proficiency.charAt(0).toUpperCase() + l.proficiency.slice(1) })}
                fields={[
                  { key: "language", label: "Language", required: true, maxLength: 60 },
                  { key: "proficiency", label: "Proficiency", options: ["basic", "conversational", "professional", "fluent", "native"].map((v) => ({ value: v, label: v.charAt(0).toUpperCase() + v.slice(1) })) },
                ]}
              />
            </>
          )}

          {tab === "credentials" && (
            <>
              <ListEditor
                title="Certifications"
                icon="award"
                items={details.certifications}
                onChange={(certifications) => updateDetails({ certifications })}
                addLabel="Add certification"
                empty="No certifications added"
                blank={{ name: "", issuer: "", year: "" }}
                summary={(c) => ({ primary: c.name, secondary: [c.issuer, c.year].filter(Boolean).join(" · ") || undefined })}
                fields={[
                  { key: "name", label: "Certification", required: true, span: true },
                  { key: "issuer", label: "Issuer" },
                  { key: "year", label: "Year", maxLength: 30 },
                ]}
              />
              <ListEditor
                title="Projects"
                icon="code"
                items={details.projects}
                onChange={(projects) => updateDetails({ projects })}
                addLabel="Add project"
                empty="No projects added"
                blank={{ name: "", description: "", url: "" }}
                summary={(p) => ({ primary: p.name, secondary: p.url ?? undefined })}
                fields={[
                  { key: "name", label: "Project name", required: true },
                  { key: "url", label: "Link", type: "url", placeholder: "https://", maxLength: 300 },
                  { key: "description", label: "Description", multiline: true, maxLength: 2000 },
                ]}
              />
            </>
          )}

          {tab === "links" && (
            <ListEditor
              title="Professional links"
              icon="link"
              items={details.links}
              onChange={(links) => updateDetails({ links })}
              addLabel="Add link"
              empty="No links added"
              blank={{ label: "", url: "" }}
              summary={(l) => ({ primary: l.label, secondary: l.url })}
              fields={[
                { key: "label", label: "Label", required: true, placeholder: "e.g. LinkedIn", maxLength: 60 },
                { key: "url", label: "URL", required: true, type: "url", placeholder: "https://", maxLength: 300 },
              ]}
            />
          )}

          {tab === "preferences" && (
            <Card title="Career & employment preferences" description="Used to describe what you are looking for. Never shared with employers.">
              <div className="stack">
                <TagInput id="roles" label="Target roles" values={details.preferences.target_roles} onChange={(target_roles) => updatePrefs({ target_roles })} max={10} placeholder="e.g. Backend Engineer" />
                <TagInput id="locations" label="Preferred locations" values={details.preferences.preferred_locations} onChange={(preferred_locations) => updatePrefs({ preferred_locations })} max={10} placeholder="e.g. London" />
                <CheckGroup<WorkArrangement>
                  legend="Work arrangement"
                  values={details.preferences.work_arrangements}
                  onChange={(work_arrangements) => updatePrefs({ work_arrangements })}
                  options={[{ value: "onsite", label: "On-site" }, { value: "hybrid", label: "Hybrid" }, { value: "remote", label: "Remote" }]}
                />
                <CheckGroup<EmploymentType>
                  legend="Employment type"
                  values={details.preferences.employment_types}
                  onChange={(employment_types) => updatePrefs({ employment_types })}
                  options={[{ value: "full_time", label: "Full-time" }, { value: "part_time", label: "Part-time" }, { value: "contract", label: "Contract" }, { value: "temporary", label: "Temporary" }, { value: "internship", label: "Internship" }]}
                />
                <div className="form-grid">
                  <div className="field">
                    <label className="field-label" htmlFor="seniority">Seniority</label>
                    <select id="seniority" className="select" value={details.preferences.seniority ?? ""} onChange={(e) => updatePrefs({ seniority: (e.target.value || null) as Seniority | null })}>
                      <option value="">Not specified</option>
                      {["entry", "junior", "mid", "senior", "lead", "principal"].map((s) => (
                        <option key={s} value={s}>{s.charAt(0).toUpperCase() + s.slice(1)}</option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="notice">Notice period</label>
                    <input id="notice" className="input" maxLength={60} placeholder="e.g. 1 month" value={details.preferences.notice_period ?? ""} onChange={(e) => updatePrefs({ notice_period: e.target.value || null })} />
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="salary">Salary expectation</label>
                    <input id="salary" className="input" maxLength={60} placeholder="Private to you" value={details.preferences.salary_expectation ?? ""} onChange={(e) => updatePrefs({ salary_expectation: e.target.value || null })} />
                  </div>
                  <div className="field" style={{ justifyContent: "flex-end" }}>
                    <label className="checkbox">
                      <input type="checkbox" checked={details.preferences.open_to_relocation} onChange={(e) => updatePrefs({ open_to_relocation: e.target.checked })} />
                      Open to relocation
                    </label>
                  </div>
                </div>
              </div>
            </Card>
          )}

          {tab !== "basics" && dirty && (
            <div className="alert alert-warning" style={{ position: "sticky", bottom: 16 }}>
              <Icon name="info" size={18} />
              <div className="alert-body row-between">
                <span>You have unsaved changes.</span>
                <Button size="sm" loading={saving} onClick={() => void saveDetails()}>Save changes</Button>
              </div>
            </div>
          )}
        </div>

        <div className="stack">
          <div className="card card-body stack" style={{ alignItems: "center", textAlign: "center" }}>
            <span className="avatar avatar-lg">{initials(form.full_name || user?.email)}</span>
            <div>
              <h2>{form.full_name || "Your name"}</h2>
              <p className="text-sm text-muted">{form.professional_headline || "Add a professional headline"}</p>
              {form.location && (
                <p className="text-sm text-muted row" style={{ justifyContent: "center", gap: 4, marginTop: 4 }}>
                  <Icon name="mapPin" size={14} /> {form.location}
                </p>
              )}
            </div>
          </div>
          <Card title="Profile completeness">
            <div className="stack-sm">
              <div className="row-between">
                <span className="text-sm text-secondary">{percent}% complete</span>
              </div>
              <ProgressBar value={percent} tone={percent >= 80 ? "green" : undefined} />
              <ul className="list" style={{ marginTop: 8 }}>
                {(completeness?.items ?? []).map((item) => (
                  <li key={item.key} className="row text-sm" style={{ padding: "5px 0", color: item.complete ? "var(--text-secondary)" : "var(--text)" }}>
                    <span style={{ color: item.complete ? "var(--green-600)" : "var(--gray-300)" }}>
                      <Icon name={item.complete ? "checkCircle" : "info"} size={16} />
                    </span>
                    <span style={{ flex: 1, textDecoration: item.complete ? "line-through" : undefined }}>{item.label}</span>
                    <span className="text-xs text-muted">+{item.weight}%</span>
                  </li>
                ))}
              </ul>
              {!completeness && <p className="text-sm text-muted">Create your profile to start tracking completeness.</p>}
            </div>
          </Card>
          <Card>
            <div className="stack-sm">
              <h3>Have a CV?</h3>
              <p className="text-sm text-secondary">Upload it and CareerOS extracts your experience for you to review and approve.</p>
              <Link to="/cv" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }}>Go to CV documents</Link>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

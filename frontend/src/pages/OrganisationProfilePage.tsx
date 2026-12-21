import { useState, type FormEvent } from "react";

import { Alert, Badge, Button, Card, EmptyState, PageHeader, PageSkeleton } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import { useWorkspace } from "../context/workspace-context";
import { errorMessage } from "../lib/careerApi";
import { formatDate } from "../lib/format";
import {
  changedProfileFields,
  describeChange,
  draftFromProfile,
  FIELD_LABELS,
  getOrganizationProfile,
  updateOrganizationProfile,
  validateProfileDraft,
  withdrawProfileChange,
  type OrganizationProfile,
  type ProfileDraft,
} from "../lib/organizationProfile";
import { useAsync } from "../lib/useAsync";

// Members see their organisation's public details; company admins edit
// them. A new name or website is reviewed by CareerOS before it shows.
export default function OrganisationProfilePage() {
  const { roles } = useWorkspace();
  const organizations = [...(roles?.adminOrganizations ?? []), ...(roles?.recruiterOrganizations ?? [])];
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const organization = organizations.find((o) => o.id === selectedId) ?? organizations[0];

  if (!roles) return <PageSkeleton />;
  if (!organization) {
    return (
      <Card>
        <EmptyState icon="building" title="No organisation">Your organisation profile is available once your organisation has been approved.</EmptyState>
      </Card>
    );
  }
  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow={organization.name}
        title="Organisation profile"
        description="The details candidates and CareerOS see for your organisation."
        actions={
          organizations.length > 1 ? (
            <label className="row text-sm">
              Organisation
              <select className="select" value={organization.id} onChange={(e) => setSelectedId(Number(e.target.value))}>
                {organizations.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
              </select>
            </label>
          ) : undefined
        }
      />
      <Profile key={organization.id} organizationId={organization.id} />
    </div>
  );
}

function Profile({ organizationId }: { organizationId: number }) {
  const state = useAsync((signal) => getOrganizationProfile(organizationId, signal), [organizationId], "Could not load the organisation profile.");
  if (state.status === "loading" && !state.data) return <PageSkeleton />;
  if (!state.data) {
    return (
      <Alert tone="error" title="Profile unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void state.reload()}>Try again</button>}>
        {state.error}
      </Alert>
    );
  }
  return <ProfileView profile={state.data} onChanged={(p) => state.setData(() => p)} reload={state.reload} />;
}

function ProfileView({ profile, onChanged, reload }: { profile: OrganizationProfile; onChanged: (p: OrganizationProfile) => void; reload: () => Promise<void> }) {
  const toast = useToast();
  const [draft, setDraft] = useState<ProfileDraft>(() => draftFromProfile(profile));
  const [errors, setErrors] = useState<Partial<Record<keyof ProfileDraft, string>>>({});
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);

  async function save(event: FormEvent) {
    event.preventDefault();
    const problems = validateProfileDraft(draft);
    setErrors(problems);
    if (Object.keys(problems).length) return;
    const changes = changedProfileFields(profile, draft);
    if (!Object.keys(changes).length) {
      toast.show("Nothing changed.", "info");
      return;
    }
    setSaving(true);
    setFormError("");
    try {
      const result = await updateOrganizationProfile(profile.id, changes);
      onChanged(result.profile);
      setDraft(draftFromProfile(result.profile));
      const parts: string[] = [];
      if (result.applied.length) parts.push(`${result.applied.map((f) => FIELD_LABELS[f]).join(" and ")} updated.`);
      if (result.awaiting_review.length) parts.push(`${result.awaiting_review.map((f) => FIELD_LABELS[f]).join(" and ")} sent for review.`);
      toast.show(parts.join(" ") || "Saved.", "success");
    } catch (err) {
      setFormError(errorMessage(err, "Your changes could not be saved. Please try again."));
    } finally {
      setSaving(false);
    }
  }

  async function withdraw() {
    setWithdrawing(true);
    try {
      await withdrawProfileChange(profile.id);
      toast.show("The change was withdrawn.", "success");
      await reload();
    } catch (err) {
      toast.show(errorMessage(err, "The change could not be withdrawn."), "error");
    } finally {
      setWithdrawing(false);
    }
  }

  const pending = profile.pending_change;
  const decision = profile.latest_decision;

  return (
    <div className="grid-main-side">
      <div className="stack-lg">
        {pending && (
          <Alert
            tone="info"
            title="Waiting for review"
            action={profile.can_edit ? <Button size="sm" variant="secondary" loading={withdrawing} onClick={() => void withdraw()}>Withdraw change</Button> : undefined}
          >
            {describeChange(pending)}. Requested {formatDate(pending.created_at)}. Your current details stay in place until CareerOS approves the change.
          </Alert>
        )}
        {!pending && decision?.status === "rejected" && (
          <Alert tone="error" title="Change not approved">
            {describeChange(decision)}. {decision.review_reason ? `Reason: ${decision.review_reason}` : ""}
          </Alert>
        )}
        {profile.can_edit ? (
          <Card title="Edit details" description="Contact phone and description change at once. A new name or website is checked by CareerOS first.">
            <form className="stack" onSubmit={save} noValidate aria-label="Organisation details">
              {(["name", "website", "contact_phone"] as const).map((field) => (
                <div className="field" key={field}>
                  <label className="field-label" htmlFor={`org-${field}`}>
                    {FIELD_LABELS[field]} {field !== "name" && <span className="text-muted">(optional)</span>}
                    {(field === "name" || field === "website") && <Badge tone="gray">Reviewed</Badge>}
                  </label>
                  <input
                    id={`org-${field}`}
                    className="input"
                    type={field === "website" ? "url" : field === "contact_phone" ? "tel" : "text"}
                    value={draft[field]}
                    onChange={(e) => setDraft({ ...draft, [field]: e.target.value })}
                    aria-invalid={Boolean(errors[field])}
                    aria-describedby={errors[field] ? `org-${field}-error` : undefined}
                  />
                  {errors[field] && <span className="field-error" id={`org-${field}-error`}>{errors[field]}</span>}
                </div>
              ))}
              <div className="field">
                <label className="field-label" htmlFor="org-description">Description <span className="text-muted">(optional)</span></label>
                <textarea
                  id="org-description"
                  className="textarea"
                  rows={6}
                  value={draft.description}
                  onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                  aria-invalid={Boolean(errors.description)}
                  aria-describedby={errors.description ? "org-description-error" : undefined}
                />
                {errors.description && <span className="field-error" id="org-description-error">{errors.description}</span>}
              </div>
              {formError && <Alert tone="error">{formError}</Alert>}
              <div><Button type="submit" loading={saving}>Save changes</Button></div>
            </form>
          </Card>
        ) : (
          <Alert tone="info" title="Read only">Only your organisation's administrators can change these details.</Alert>
        )}
      </div>
      <Card title="Current details">
        <dl className="kv">
          <dt>Name</dt><dd>{profile.name}</dd>
          <dt>Email</dt><dd>{profile.company_email}</dd>
          <dt>Website</dt><dd>{profile.website ?? "Not given"}</dd>
          <dt>Contact phone</dt><dd>{profile.contact_phone ?? "Not given"}</dd>
          <dt>Description</dt><dd style={{ whiteSpace: "pre-wrap" }}>{profile.description ?? "Not given"}</dd>
        </dl>
      </Card>
    </div>
  );
}

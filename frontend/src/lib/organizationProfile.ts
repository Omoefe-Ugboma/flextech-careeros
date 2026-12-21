// Organisation profile (members read it, company admins edit it). Name
// and website changes wait for a platform admin; contact phone and
// description apply at once. The server enforces all of this.

import api from "./api";

export interface ProfileChange {
  id: number;
  status: "pending" | "approved" | "rejected" | "superseded" | "withdrawn";
  proposed: Partial<Record<"name" | "website", string | null>>;
  previous: Partial<Record<"name" | "website", string | null>>;
  review_reason: string | null;
  created_at: string;
  reviewed_at: string | null;
}

export interface OrganizationProfile {
  id: number;
  name: string;
  company_email: string;
  website: string | null;
  contact_phone: string | null;
  description: string | null;
  is_verified: boolean;
  can_edit: boolean;
  pending_change: ProfileChange | null;
  latest_decision: ProfileChange | null;
}

export interface ProfileDraft {
  name: string;
  website: string;
  contact_phone: string;
  description: string;
}

export interface ProfileUpdateResult {
  profile: OrganizationProfile;
  applied: string[];
  awaiting_review: string[];
}

export interface AdminProfileChange extends ProfileChange {
  organization_id: number;
  organization_name: string;
  requested_by_user_id: number | null;
}

const base = (id: number) => `/api/v1/organizations/${id}/profile`;
const query = (id: number) => ({ params: { organization_id: id } });

export const NAME_MAX = 200;
export const WEBSITE_MAX = 255;
export const DESCRIPTION_MAX = 5000;

export const FIELD_LABELS: Record<string, string> = {
  name: "Name",
  website: "Website",
  contact_phone: "Contact phone",
  description: "Description",
};

export async function getOrganizationProfile(id: number, signal?: AbortSignal): Promise<OrganizationProfile> {
  return (await api.get<OrganizationProfile>(base(id), { ...query(id), signal })).data;
}

export async function updateOrganizationProfile(id: number, changes: Partial<ProfileDraft>): Promise<ProfileUpdateResult> {
  return (await api.patch<ProfileUpdateResult>(base(id), changes, query(id))).data;
}

export async function withdrawProfileChange(id: number): Promise<void> {
  await api.delete(`${base(id)}/pending-change`, query(id));
}

export async function listProfileChanges(status: "pending" | "all", signal?: AbortSignal): Promise<AdminProfileChange[]> {
  return (await api.get<AdminProfileChange[]>("/api/v1/admin/organization-profile-changes", { params: { status }, signal })).data;
}

export async function reviewProfileChange(changeId: number, decision: "approve" | "reject", reason?: string): Promise<void> {
  const cleaned = reason?.trim();
  await api.post(`/api/v1/admin/organization-profile-changes/${changeId}/${decision}`, cleaned ? { confirm: true, reason: cleaned } : { confirm: true });
}

export function draftFromProfile(profile: OrganizationProfile): ProfileDraft {
  return {
    name: profile.name,
    website: profile.website ?? "",
    contact_phone: profile.contact_phone ?? "",
    description: profile.description ?? "",
  };
}

/** Only the fields that differ from the saved profile (trimmed). */
export function changedProfileFields(profile: OrganizationProfile, draft: ProfileDraft): Partial<ProfileDraft> {
  const saved = draftFromProfile(profile);
  const changes: Partial<ProfileDraft> = {};
  for (const key of Object.keys(saved) as (keyof ProfileDraft)[]) {
    const value = key === "name" ? draft[key].replace(/\s+/g, " ").trim() : draft[key].trim();
    if (value !== saved[key].trim()) changes[key] = value;
  }
  return changes;
}

function isHttpsWebsite(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname.includes(".") && !url.username && !url.password && !/\s/.test(value);
  } catch {
    return false;
  }
}

export function validateProfileDraft(draft: ProfileDraft): Partial<Record<keyof ProfileDraft, string>> {
  const errors: Partial<Record<keyof ProfileDraft, string>> = {};
  const name = draft.name.trim();
  if (name.length < 2) errors.name = "Enter the organisation's name.";
  else if (name.length > NAME_MAX) errors.name = `Use at most ${NAME_MAX} characters.`;
  const website = draft.website.trim();
  if (website) {
    if (!isHttpsWebsite(website)) errors.website = "Enter a website address starting with https://, for example https://www.example.com.";
    else if (website.length > WEBSITE_MAX) errors.website = `Use at most ${WEBSITE_MAX} characters.`;
  }
  const phone = draft.contact_phone.trim();
  if (phone) {
    const digits = phone.replace(/\D/g, "").length;
    if (!/^\+?[0-9 ()-]+$/.test(phone) || digits < 6 || digits > 20) {
      errors.contact_phone = "Enter a telephone number using digits, spaces, brackets, hyphens and an optional leading +.";
    }
  }
  if (draft.description.trim().length > DESCRIPTION_MAX) errors.description = `Use at most ${DESCRIPTION_MAX.toLocaleString("en-GB")} characters.`;
  return errors;
}

export function describeChange(change: ProfileChange): string {
  return Object.entries(change.proposed)
    .map(([field, value]) => `${FIELD_LABELS[field] ?? field}: ${change.previous[field as "name" | "website"] ?? "(none)"} → ${value ?? "(none)"}`)
    .join("; ");
}

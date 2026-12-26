// Platform administration. Every call needs a verified platform
// administrator; the server enforces that and audits every change.

import api from "./api";
import { registrationErrorMessage } from "./registration";
import type { Tone } from "./format";

const ADMIN = "/api/v1/admin";

export type OrganizationStatus = "pending" | "approved" | "suspended" | "rejected";

export interface AdminOrganization {
  id: number;
  name: string;
  status: OrganizationStatus;
  company_email: string;
  contact_phone: string | null;
  website: string | null;
  description: string | null;
  created_at: string;
  administrators: {
    user_id: number;
    email: string;
    full_name: string | null;
    email_verified: boolean;
    membership_status: string;
  }[];
}

export interface AdminUser {
  id: number;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_verified: boolean;
  created_at: string;
  platform_roles: string[];
  memberships: { organization_id: number; organization_name: string; role: string; status: string }[];
  // An active legal hold: the account-deletion purge skips this account.
  legal_hold: boolean;
}

export interface UserPage {
  total: number;
  limit: number;
  offset: number;
  users: AdminUser[];
}

export interface AuditEvent {
  id: number;
  created_at: string;
  action: string;
  actor_user_id: number | null;
  actor_email: string | null;
  organization_id: number | null;
  organization_name: string | null;
  subject_user_id: number | null;
  subject_email: string | null;
  invitation_id: number | null;
  details: Record<string, unknown> | null;
}

export interface AuditPage {
  events: AuditEvent[];
  next_before_id: number | null;
}

export interface PlatformMetrics {
  users: { total: number; active: number; unverified: number; suspended: number; job_seekers: number; platform_admins: number };
  organizations: Record<OrganizationStatus, number>;
  active_memberships: { company_admin: number; recruiter: number };
  pending_invitations: number;
  audit_events_last_24_hours: number;
  generated_at: string;
}

export interface UserFilters {
  q?: string;
  status?: "active" | "unverified" | "suspended";
  role?: "job_seeker" | "platform_admin" | "company_admin" | "recruiter";
  limit?: number;
  offset?: number;
}

export interface AuditFilters {
  action?: string;
  before_id?: number;
  limit?: number;
}

export async function getMetrics(signal?: AbortSignal): Promise<PlatformMetrics> {
  return (await api.get<PlatformMetrics>(`${ADMIN}/metrics`, { signal })).data;
}

export async function listOrganizations(status: OrganizationStatus | "all", signal?: AbortSignal): Promise<AdminOrganization[]> {
  return (await api.get<AdminOrganization[]>(`${ADMIN}/organizations`, { params: { status }, signal })).data;
}

export async function listUsers(filters: UserFilters, signal?: AbortSignal): Promise<UserPage> {
  return (await api.get<UserPage>(`${ADMIN}/users`, { params: cleanParams(filters), signal })).data;
}

export async function listAuditEvents(filters: AuditFilters, signal?: AbortSignal): Promise<AuditPage> {
  return (await api.get<AuditPage>(`${ADMIN}/audit-events`, { params: cleanParams(filters), signal })).data;
}

export type OrganizationAction = "approve" | "reject" | "suspend" | "reactivate";
export type UserAction = "suspend" | "reactivate";

/** Approve takes no body; the others must be confirmed, and suspensions
 * must give a reason (the server refuses them otherwise). */
export async function actOnOrganization(id: number, action: OrganizationAction, reason?: string): Promise<void> {
  const body = action === "approve" ? undefined : confirmation(reason);
  await api.post(`${ADMIN}/organizations/${id}/${action}`, body);
}

export async function setLegalHold(id: number, hold: boolean, reason: string): Promise<void> {
  await api.post(`${ADMIN}/users/${id}/legal-hold${hold ? "" : "/release"}`, confirmation(reason));
}

export async function actOnUser(id: number, action: UserAction, reason?: string): Promise<AdminUser> {
  return (await api.post<AdminUser>(`${ADMIN}/users/${id}/${action}`, confirmation(reason))).data;
}

function confirmation(reason?: string): { confirm: true; reason?: string } {
  const cleaned = reason?.split(/\s+/).filter(Boolean).join(" ");
  return cleaned ? { confirm: true, reason: cleaned } : { confirm: true };
}

function cleanParams<T extends object>(filters: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(filters).filter(([, value]) => value !== undefined && value !== null && String(value).trim() !== ""),
  ) as Partial<T>;
}

// --- presentation helpers -----------------------------------------------------------

export const ORGANIZATION_STATUS: Record<OrganizationStatus, { label: string; tone: Tone }> = {
  pending: { label: "Awaiting review", tone: "amber" },
  approved: { label: "Approved", tone: "green" },
  suspended: { label: "Suspended", tone: "red" },
  rejected: { label: "Rejected", tone: "gray" },
};

/** Actions offered for an organisation in each status (the server
 * enforces the same rules). */
export function organizationActions(status: OrganizationStatus): OrganizationAction[] {
  return { pending: ["approve", "reject"], approved: ["suspend"], suspended: ["reactivate"], rejected: [] }[status] as OrganizationAction[];
}

export const ACTION_COPY: Record<OrganizationAction | UserAction, { label: string; past: string; reasonRequired: boolean; danger: boolean }> = {
  approve: { label: "Approve", past: "approved", reasonRequired: false, danger: false },
  reject: { label: "Reject", past: "rejected", reasonRequired: false, danger: true },
  suspend: { label: "Suspend", past: "suspended", reasonRequired: true, danger: true },
  reactivate: { label: "Reactivate", past: "reactivated", reasonRequired: false, danger: false },
};

export const REASON_MIN = 5;
export const REASON_MAX = 500;

/** Mirrors the server's reason rule: at least 5 characters once spaces
 * are collapsed, at most 500. Optional reasons may be left empty. */
export function reasonProblem(reason: string, required: boolean): string | null {
  const cleaned = reason.split(/\s+/).filter(Boolean).join(" ");
  if (!cleaned) return required ? "Give a reason. It is recorded in the audit log." : null;
  if (cleaned.length < REASON_MIN) return `Give a reason of at least ${REASON_MIN} characters.`;
  if (cleaned.length > REASON_MAX) return `Keep the reason under ${REASON_MAX} characters.`;
  return null;
}

/** A user's status as one label. */
export function userStatus(user: Pick<AdminUser, "is_active" | "is_verified">): { label: string; tone: Tone } {
  if (!user.is_active) return { label: "Suspended", tone: "red" };
  if (!user.is_verified) return { label: "Email not verified", tone: "amber" };
  return { label: "Active", tone: "green" };
}

/** Whether this console may suspend or reactivate the account: never
 * your own, never a platform administrator (those change only through
 * the audited provisioning scripts). */
export function canChangeUserStatus(user: AdminUser, currentUserId: number | undefined): boolean {
  return user.id !== currentUserId && !user.platform_roles.includes("platform_admin");
}

export const AUDIT_ACTIONS: Record<string, string> = {
  "organization.approved": "Organisation approved",
  "organization.rejected": "Organisation rejected",
  "organization.suspended": "Organisation suspended",
  "organization.reactivated": "Organisation reactivated",
  "user.suspended": "Account suspended",
  "user.reactivated": "Account reactivated",
  "user.registered_by_invitation": "Account created from an invitation",
  "invitation.created": "Recruiter invited",
  "invitation.superseded": "Invitation replaced by a newer one",
  "invitation.revoked": "Invitation withdrawn",
  "invitation.accepted": "Invitation accepted",
  "membership.activated": "Membership activated",
  "membership.revoked": "Recruiter access removed",
  "platform_admin.granted": "Platform admin access granted",
  "platform_admin.revoked": "Platform admin access removed",
  "user.data_exported": "Personal data exported",
  "organization.profile_updated": "Organisation details updated",
  "organization.profile_change_requested": "Organisation name or website change requested",
  "organization.profile_change_withdrawn": "Organisation change withdrawn",
  "organization.profile_change_reviewed": "Organisation change reviewed",
  "user.deletion_requested": "Account deletion requested",
  "user.deletion_cancelled": "Account deletion cancelled",
  "user.deletion_completed": "Account deleted",
  "user.sessions_revoked": "Signed out of other devices",
  "cv.upload_acknowledged": "CV upload data acknowledgement",
  "user.legal_hold_placed": "Legal hold placed",
  "user.legal_hold_released": "Legal hold released",
  "job.created": "Job posting created",
  "job.updated": "Job posting edited",
  "job.published": "Job posting published",
  "job.archived": "Job posting archived",
  "application.sent": "Application sent to an employer",
  "application.sent_withdrawn": "Sent application withdrawn",
  "application.stage_changed": "Received application moved",
  "registration_invitation.created": "Registration invitation sent",
  "registration_invitation.revoked": "Registration invitation withdrawn",
  "registration_invitation.accepted": "Registered by invitation",
  "user.privacy_notice_accepted": "Privacy notice accepted",
  "user.second_factor_enabled": "Two-step sign-in turned on",
  "user.second_factor_disabled": "Two-step sign-in turned off",
  "user.second_factor_reset": "Two-step sign-in reset by an operator",
  "user.second_factor_recovery_used": "Recovery code used to sign in",
};

export function auditActionLabel(action: string): string {
  return AUDIT_ACTIONS[action] ?? action;
}

/** "Who": the signed-in actor, or the provisioning operator. */
export function auditActor(event: AuditEvent): string {
  if (event.actor_email) return event.actor_email;
  const operator = event.details?.operator;
  if (typeof operator === "string") return `${operator} (provisioning script)`;
  if (event.actor_user_id !== null) return `User ${event.actor_user_id}`;
  return "System";
}

/** Details as "key: value" pairs for display, in a stable order. */
export function auditDetails(event: AuditEvent): [string, string][] {
  return Object.entries(event.details ?? {})
    .filter(([key, value]) => key !== "operator" && value !== null && value !== undefined && value !== "")
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, value]) => [key.replace(/_/g, " "), typeof value === "object" ? JSON.stringify(value) : String(value)]);
}

export const adminErrorMessage = registrationErrorMessage;

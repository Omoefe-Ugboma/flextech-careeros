// Company-admin team management: recruiter invitations and members.
// The server checks every call (verified company admin of an approved,
// active organisation); the invitation link itself is never returned.

import api from "./api";
import { registrationErrorMessage } from "./registration";
import type { Tone } from "./format";

export type InvitationStatus = "pending" | "accepted" | "revoked" | "expired";

export interface Invitation {
  id: number;
  email: string;
  role: string;
  status: InvitationStatus;
  created_at: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
}

export interface InvitationCreated extends Invitation {
  invitation_email_sent: boolean;
}

export interface Member {
  user_id: number;
  email: string;
  full_name: string | null;
  role: string;
  status: string;
  joined_at: string;
}

const base = (organizationId: number) => `/api/v1/organizations/${organizationId}`;

export async function listInvitations(organizationId: number, signal?: AbortSignal): Promise<Invitation[]> {
  return (await api.get<Invitation[]>(`${base(organizationId)}/invitations`, { signal })).data;
}

export async function inviteRecruiter(organizationId: number, email: string): Promise<InvitationCreated> {
  const body = { email: email.trim().toLowerCase() };
  return (await api.post<InvitationCreated>(`${base(organizationId)}/invitations`, body)).data;
}

export async function revokeInvitation(organizationId: number, invitationId: number): Promise<Invitation> {
  return (await api.post<Invitation>(`${base(organizationId)}/invitations/${invitationId}/revoke`)).data;
}

export async function listMembers(organizationId: number, signal?: AbortSignal): Promise<Member[]> {
  return (await api.get<Member[]>(`${base(organizationId)}/members`, { signal })).data;
}

export async function revokeMember(organizationId: number, userId: number): Promise<void> {
  await api.post(`${base(organizationId)}/members/${userId}/revoke`, { confirm: true });
}

export const INVITATION_STATUS: Record<InvitationStatus, { label: string; tone: Tone }> = {
  pending: { label: "Waiting for acceptance", tone: "blue" },
  accepted: { label: "Accepted", tone: "green" },
  revoked: { label: "Withdrawn", tone: "gray" },
  expired: { label: "Expired", tone: "amber" },
};

export const MEMBER_STATUS: Record<string, { label: string; tone: Tone }> = {
  active: { label: "Active", tone: "green" },
  pending: { label: "Pending", tone: "amber" },
  revoked: { label: "Access removed", tone: "gray" },
  suspended: { label: "Suspended", tone: "red" },
  rejected: { label: "Rejected", tone: "gray" },
};

export const ROLE_LABEL: Record<string, string> = {
  company_admin: "Company admin",
  recruiter: "Recruiter",
};

/** Only active recruiters can be removed here (never administrators,
 * never yourself). */
export function canRemoveMember(member: Member, currentUserId: number | undefined): boolean {
  return member.role === "recruiter" && member.status === "active" && member.user_id !== currentUserId;
}

/** Simple shape check before sending; the server validates properly. */
export function emailProblem(email: string): string | null {
  const value = email.trim();
  if (!value) return "Enter the recruiter's email address.";
  if (value.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) return "Enter a valid email address.";
  return null;
}

export function invitationSentMessage(created: InvitationCreated): { tone: "success" | "error"; text: string } {
  return created.invitation_email_sent
    ? { tone: "success", text: `Invitation sent to ${created.email}. It expires in 72 hours.` }
    : {
        tone: "error",
        text: `The invitation for ${created.email} was created, but the email could not be sent. Invite the same address again to send a new link.`,
      };
}

export const teamErrorMessage = registrationErrorMessage;

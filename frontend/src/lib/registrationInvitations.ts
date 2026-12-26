// Registration by invitation (backend api/registration_invitations.py).
import api from "./api";
import type { Tone } from "./format";

const ADMIN = "/api/v1/admin/registration-invitations";

export type InvitationKind = "candidate" | "organisation";

export interface RegistrationInvitation {
  id: number;
  email: string;
  kind: InvitationKind;
  status: "pending" | "accepted" | "revoked" | "expired";
  created_at: string;
  expires_at: string;
}

export const INVITATION_STATUS: Record<RegistrationInvitation["status"], { label: string; tone: Tone }> = {
  pending: { label: "Waiting", tone: "amber" },
  accepted: { label: "Registered", tone: "green" },
  revoked: { label: "Withdrawn", tone: "gray" },
  expired: { label: "Expired", tone: "gray" },
};

export async function lookUpRegistrationInvitation(token: string): Promise<{ email: string; kind: InvitationKind }> {
  return (await api.post<{ email: string; kind: InvitationKind }>("/api/v1/auth/registration-invitation/lookup", { token })).data;
}

export async function listRegistrationInvitations(signal?: AbortSignal): Promise<RegistrationInvitation[]> {
  return (await api.get<RegistrationInvitation[]>(ADMIN, { signal })).data;
}

export async function inviteToRegister(email: string, kind: InvitationKind): Promise<RegistrationInvitation & { email_sent: boolean }> {
  return (await api.post<RegistrationInvitation & { email_sent: boolean }>(ADMIN, { email: email.trim().toLowerCase(), kind })).data;
}

export async function withdrawRegistrationInvitation(id: number): Promise<void> {
  await api.delete(`${ADMIN}/${id}`);
}

import axios from "axios";

import api from "./api";
import { errorMessage } from "./careerApi";
import { registrationErrorMessage } from "./registration";

export interface InvitationSummary {
  organization_name: string;
  email: string;
  role: string;
  expires_at: string;
  // Whether the invited address already has an account (sign in to
  // accept) or not (create one here).
  account_exists: boolean;
}

export interface InvitationAccepted {
  message: string;
  organization_id: number;
  role: string;
}

export async function lookUpInvitation(token: string): Promise<InvitationSummary> {
  return (await api.post<InvitationSummary>("/api/v1/invitations/lookup", { token })).data;
}

export async function acceptInvitation(token: string): Promise<InvitationAccepted> {
  return (await api.post<InvitationAccepted>("/api/v1/invitations/accept", { token })).data;
}

export async function acceptInvitationWithNewAccount(
  token: string,
  fullName: string,
  password: string,
  noticeVersion?: string,
): Promise<InvitationAccepted> {
  const name = fullName.split(/\s+/).filter(Boolean).join(" ");
  const body = { token, full_name: name, password, privacy_notice_version: noticeVersion };
  return (await api.post<InvitationAccepted>("/api/v1/invitations/accept-new", body)).data;
}

/** Which part of the acceptance page to show. */
export type InvitationView =
  | "create-account" // no account for the invited address: create one here
  | "sign-in" // an account exists and nobody is signed in
  | "accept" // signed in as the invited address
  | "wrong-account"; // signed in as someone else

export function invitationView(summary: InvitationSummary, signedInEmail: string | null | undefined): InvitationView {
  if (signedInEmail) {
    return signedInEmail.trim().toLowerCase() === summary.email.toLowerCase() ? "accept" : "wrong-account";
  }
  return summary.account_exists ? "sign-in" : "create-account";
}

/** The API's reason for an invitation that cannot be used (unknown,
 * expired, withdrawn, already used, wrong account), or a fallback. */
export function invitationErrorMessage(err: unknown, fallback: string): string {
  if (axios.isAxiosError(err)) {
    const status = err.response?.status;
    const detail = err.response?.data?.detail;
    if ((status === 403 || status === 404 || status === 409 || status === 410) && typeof detail === "string") {
      return detail;
    }
    if (status === 400 || status === 422) return registrationErrorMessage(err, fallback);
  }
  return errorMessage(err, fallback);
}

/** The sign-in link that brings the person back to this invitation. */
export function signInToAcceptPath(token: string): string {
  const back = `/invitations/accept?${new URLSearchParams({ token }).toString()}`;
  return `/login?${new URLSearchParams({ next: back }).toString()}`;
}

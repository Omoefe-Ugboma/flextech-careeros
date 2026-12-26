import axios from "axios";

import api from "./api";
import { errorMessage } from "./careerApi";

/** The API's answer to every registration, new address or not: it never
 * reveals whether an account already exists. */
export interface RegistrationAccepted {
  message: string;
  verification_email_sent: boolean;
}

/** What the deployment may ask of anyone registering (useRegistrationGate). */
export interface RegistrationConditions {
  privacy_notice_version?: string;
  invitation_token?: string;
}

export interface CandidateRegistration extends RegistrationConditions {
  full_name: string;
  email: string;
  password: string;
}

export interface OrganisationRegistration extends RegistrationConditions {
  company_name: string;
  company_email: string;
  contact_phone: string;
  website?: string;
  description?: string;
  admin_full_name: string;
  admin_email: string;
  password: string;
}

// The same rules the API applies (app/schemas/auth.py), checked first so
// people get a specific message without a round trip.

/** Trims and collapses spaces, as the API stores it. */
export function cleanName(value: string): string {
  return value.split(/\s+/).filter(Boolean).join(" ");
}

export function nameProblem(value: string, who = "your"): string | null {
  const name = cleanName(value);
  if (!name || !/\p{L}/u.test(name)) return `Enter ${who} name.`;
  if (name.length > 120) return "Names can be at most 120 characters.";
  // Control and invisible formatting characters (whitespace aside).
  if (/[\p{Cc}\p{Cf}]/u.test(value.replace(/\s/g, ""))) return "Remove special characters from the name.";
  return null;
}

export function phoneProblem(value: string): string | null {
  const phone = cleanName(value);
  const digits = (phone.match(/\d/g) ?? []).length;
  if (!/^\+?[0-9 ()-]+$/.test(phone) || digits < 6 || digits > 20 || phone.length > 40) {
    return "Enter a telephone number using digits, spaces, brackets, hyphens and an optional leading +.";
  }
  return null;
}

export function passwordProblem(password: string, confirm: string): string | null {
  if (password !== confirm) return "Your passwords do not match.";
  if (password.length < 12 || password.length > 128) return "Your password must contain between 12 and 128 characters.";
  return null;
}

const FIELD_LABELS: Record<string, string> = {
  full_name: "Name",
  admin_full_name: "Administrator name",
  email: "Email address",
  admin_email: "Administrator email",
  company_email: "Organisation email",
  company_name: "Organisation name",
  contact_phone: "Telephone",
  website: "Website",
  description: "Description",
  password: "Password",
};

/** A readable message for a failed registration: the API's 400 reason
 * (e.g. a too-common password), the first field the API refused, or a
 * general fallback. Never echoes submitted values. */
export function registrationErrorMessage(err: unknown, fallback: string): string {
  if (axios.isAxiosError(err) && err.response?.status === 422) {
    const detail = err.response.data?.detail;
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { loc?: unknown[]; msg?: unknown };
      const field = String(first.loc?.[first.loc.length - 1] ?? "");
      const label = FIELD_LABELS[field];
      const msg = typeof first.msg === "string" ? first.msg.replace(/^Value error, /, "") : "";
      if (label && msg) return `${label}: ${msg}`;
      if (label) return `Check the ${label.toLowerCase()} and try again.`;
    }
  }
  return errorMessage(err, fallback);
}

export async function registerCandidate(body: CandidateRegistration): Promise<RegistrationAccepted> {
  const response = await api.post<RegistrationAccepted>("/api/v1/auth/register", {
    full_name: cleanName(body.full_name),
    email: body.email.trim().toLowerCase(),
    password: body.password,
    privacy_notice_version: body.privacy_notice_version,
    invitation_token: body.invitation_token,
  });
  return response.data;
}

export async function registerOrganisation(body: OrganisationRegistration): Promise<RegistrationAccepted> {
  const optional = (value?: string) => (value && value.trim() ? value.trim() : undefined);
  const response = await api.post<RegistrationAccepted>("/api/v1/auth/register/company", {
    company_name: body.company_name.trim(),
    company_email: body.company_email.trim().toLowerCase(),
    contact_phone: cleanName(body.contact_phone),
    website: optional(body.website),
    description: optional(body.description),
    admin_full_name: cleanName(body.admin_full_name),
    admin_email: body.admin_email.trim().toLowerCase(),
    password: body.password,
    privacy_notice_version: body.privacy_notice_version,
    invitation_token: body.invitation_token,
  });
  return response.data;
}

// The signed-in user's own account: personal data export.

import api from "./api";

export const EXPORT_LIMIT_MESSAGE = "You have exported your data several times in the last hour. Please try again later.";

function filenameFrom(disposition: string | undefined): string {
  const match = disposition?.match(/filename="([^"]+)"/);
  return match?.[1] ?? "careeros-data.zip";
}

/** Downloads the ZIP of everything CareerOS holds about the caller. */
export async function downloadMyData(): Promise<string> {
  const response = await api.get<Blob>("/api/v1/account/export", { timeout: 120_000, responseType: "blob" });
  const filename = filenameFrom(response.headers["content-disposition"] as string | undefined);
  const url = URL.createObjectURL(response.data);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return filename;
}

export async function acceptPrivacyNotice(version: string): Promise<void> {
  await api.post("/api/v1/account/privacy-notice", { version });
}

// ---- Account deletion (staged; see docs/privacy/retention-and-deletion-policy.md)

export const DELETION_PHRASE = "DELETE MY ACCOUNT";

export interface DeletionStatus {
  status: "none" | "scheduled";
  requested_at: string | null;
  scheduled_for: string | null;
  grace_days: number;
  can_request: boolean;
  // Why a request is not possible: "platform_admin" or "sole_company_admin".
  blocked_reason: string | null;
}

export async function getDeletionStatus(signal?: AbortSignal): Promise<DeletionStatus> {
  return (await api.get<DeletionStatus>("/api/v1/account/deletion", { signal })).data;
}

export async function requestDeletion(password: string, confirmation: string): Promise<DeletionStatus> {
  return (await api.post<DeletionStatus>("/api/v1/account/deletion", { password, confirmation })).data;
}

export async function cancelDeletion(): Promise<DeletionStatus> {
  return (await api.delete<DeletionStatus>("/api/v1/account/deletion")).data;
}

export const DELETION_BLOCKED: Record<string, string> = {
  platform_admin: "Platform administrator accounts cannot be deleted here. Ask an operator to remove your platform access first.",
  sole_company_admin: "You are the only administrator of an organisation. Invite another administrator before deleting your account.",
};

// ---- AI usage (the caller's own, rolling 24 hours)

export interface AiUsageItem {
  operation: string;
  label: string;
  used: number;
  limit: number; // 0: turned off
  next_available_at: string | null;
}

export async function getAiUsage(signal?: AbortSignal): Promise<{ window_hours: number; items: AiUsageItem[] }> {
  return (await api.get<{ window_hours: number; items: AiUsageItem[] }>("/api/v1/account/ai-usage", { signal })).data;
}

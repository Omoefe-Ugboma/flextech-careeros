// The signed-in user's own sessions (devices and browsers).

import api from "./api";

export interface SignedInSession {
  id: number;
  device_label: string;
  created_at: string;
  last_used_at: string | null;
  expires_at: string;
  current: boolean;
}

export async function listSessions(signal?: AbortSignal): Promise<SignedInSession[]> {
  return (await api.get<SignedInSession[]>("/api/v1/auth/sessions", { signal })).data;
}

export async function revokeSession(id: number): Promise<void> {
  await api.delete(`/api/v1/auth/sessions/${id}`);
}

export async function revokeOtherSessions(): Promise<number> {
  return (await api.post<{ revoked: number }>("/api/v1/auth/sessions/revoke-others")).data.revoked;
}

/** The most recent activity we know of: the last refresh, else sign-in. */
export function lastActive(session: SignedInSession): string {
  return session.last_used_at ?? session.created_at;
}

// Two-step sign-in for platform administrators (backend api/second_factor.py).
import api from "./api";

const URL = "/api/v1/auth/second-factor";

export interface SecondFactorState {
  enabled: boolean;
  available: boolean;
  required: boolean;
  recovery_codes_left: number;
}

export interface SecondFactorSetup {
  key: string;
  uri: string;
}

export async function getSecondFactor(signal?: AbortSignal): Promise<SecondFactorState> {
  return (await api.get<SecondFactorState>(URL, { signal })).data;
}

export async function beginSecondFactor(password: string): Promise<SecondFactorSetup> {
  return (await api.post<SecondFactorSetup>(`${URL}/setup`, { password })).data;
}

export async function confirmSecondFactor(code: string): Promise<string[]> {
  return (await api.post<{ recovery_codes: string[] }>(`${URL}/confirm`, { code })).data.recovery_codes;
}

export async function enterSecondFactor(code: string): Promise<void> {
  await api.post(`${URL}/verify`, { code });
}

export async function renewRecoveryCodes(code: string): Promise<string[]> {
  return (await api.post<{ recovery_codes: string[] }>(`${URL}/recovery-codes`, { code })).data.recovery_codes;
}

export async function disableSecondFactor(password: string, code: string): Promise<void> {
  await api.post(`${URL}/disable`, { password, code });
}

export interface User {
  id: number;
  email: string;
  // NULL for accounts created before names were collected.
  full_name?: string | null;
  is_active: boolean;
  is_verified: boolean;
  // A view-only demonstration account. The server enforces it.
  is_demo?: boolean;
  // What must be done before the server answers anything else: enter the
  // two-step code, or accept the privacy notice now in force.
  second_factor_due?: boolean;
  privacy_notice_due?: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
}

export interface UserRegister {
  email: string;
  password: string;
}

export interface CompanyRegister {
  company_name: string;
  company_email: string;
  website?: string | null;
  description?: string | null;
  admin_email: string;
  password: string;
}

export interface UserLogin {
  email: string;
  password: string;
}

// Opening the demo as one of the people the server offers.
export interface DemoEntry {
  persona: string;
}

export interface EmailVerificationRequest {
  token: string;
}

export interface ResendVerificationRequest {
  email: string;
}

export interface ForgotPasswordRequest {
  email: string;
}

export interface ResetPasswordRequest {
  token: string;
  new_password: string;
}

export interface ApiMessage {
  message: string;
}
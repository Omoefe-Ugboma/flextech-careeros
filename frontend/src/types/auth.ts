export interface User {
  id: number;
  email: string;
  // NULL for accounts created before names were collected.
  full_name?: string | null;
  is_active: boolean;
  is_verified: boolean;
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
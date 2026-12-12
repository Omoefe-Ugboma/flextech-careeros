export interface OrganizationMembership {
  organization_id: number;
  organization_name: string;
  role: string;
  membership_status: string;
  organization_is_active: boolean;
  organization_is_verified: boolean;
}

export interface User {
  id: number;
  email: string;
  is_active: boolean;
  is_verified: boolean;
  created_at: string;
  updated_at: string;
  platform_roles: string[];
  organization_memberships: OrganizationMembership[];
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
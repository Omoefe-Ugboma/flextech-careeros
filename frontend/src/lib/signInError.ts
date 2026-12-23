import axios from "axios";
import { SignInUnavailableError } from "./session";

export const SIGN_IN_FAILED = "Unable to sign in. Check your email and password and try again.";
export const SIGN_IN_THROTTLED = "Too many sign-in attempts. Please wait a few minutes and try again.";
export const SIGN_IN_BUSY = "CareerOS is busy right now. Please try again in a moment.";

/** What the sign-in page shows for a failed sign-in, and whether to
 * offer to resend the verification email. */
export function signInError(err: unknown): { message: string; needsVerification: boolean } {
  if (err instanceof SignInUnavailableError) return { message: err.message, needsVerification: false };
  if (axios.isAxiosError(err)) {
    const status = err.response?.status;
    const detail = err.response?.data?.detail;
    // 403: the password was right but the account cannot sign in yet
    // (e.g. email not verified): show the API's reason.
    if (status === 403 && typeof detail === "string") {
      return { message: detail, needsVerification: /verif/i.test(detail) };
    }
    // 400: the server could not verify the connection (not the password).
    if (status === 400 && typeof detail === "string") {
      return { message: detail, needsVerification: false };
    }
    // 429: too many failed sign-ins from this network.
    if (status === 429) {
      return { message: typeof detail === "string" ? detail : SIGN_IN_THROTTLED, needsVerification: false };
    }
    // 503: too many sign-ins at this moment; the password was not checked.
    if (status === 503) {
      return { message: typeof detail === "string" ? detail : SIGN_IN_BUSY, needsVerification: false };
    }
  }
  // 401 and anything else: never say which of email or password was wrong.
  return { message: SIGN_IN_FAILED, needsVerification: false };
}

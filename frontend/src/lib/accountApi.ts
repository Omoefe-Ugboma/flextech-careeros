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

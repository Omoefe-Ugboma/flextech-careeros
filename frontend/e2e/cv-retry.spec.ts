// A CV whose AI extraction fails (the fake provider's [[fail-ai:2]]: two
// failed calls, the upload's attempt and the client's one internal retry)
// shows the reason, offers "Try again" after the cooldown, and
// is extracted on retry. Synthetic CV text only.
import { expect, test } from "@playwright/test";

import { ACCOUNTS, signIn, syntheticPdf } from "./helpers";

test("a failed CV extraction shows its reason and succeeds on retry", async ({ page }) => {
  await signIn(page, ACCOUNTS.dana);
  await page.goto("/cv");

  const marker = `retry-${Date.now()}`;
  const pdf = syntheticPdf([
    "Name: Dana Candidate",
    "Headline: Data analyst",
    "Location: Port Louis",
    "Skills: Kotlin, Terraform, Synthetic Retry Skill",
    `Summary: Synthetic CV for the retry test ${marker}. [[fail-ai:2]]`,
  ]);
  // Release controls: a demo deployment requires the synthetic-data confirmation.
  await page.getByRole("checkbox", { name: /synthetic test data only/ }).check();
  await page.locator('input[type="file"]').setInputFiles({ name: `dana-retry-${marker}.pdf`, mimeType: "application/pdf", buffer: pdf });

  await expect(page.getByText(/processing did not complete/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("The AI service could not be reached.")).toBeVisible();
  // Retry is offered by itself once the short test cooldown has passed.
  await expect(page.getByText("3 of 3 retries left.")).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Try again" }).click();

  await expect(page.getByText("Synthetic Retry Skill").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("The AI service could not be reached.")).toHaveCount(0);
});

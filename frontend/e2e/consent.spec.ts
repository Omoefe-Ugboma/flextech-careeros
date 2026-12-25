// Consent end to end: an organisation asks, the candidate decides, views
// are recorded, and the history respects each audience's privacy rules.
import { expect, test, type Page } from "@playwright/test";

import { ACCOUNTS, signIn, signOut } from "./helpers";

async function decide(page: Page, organisation: string, button: string) {
  await page.goto("/sharing");
  const row = page.getByRole("row", { name: new RegExp(organisation) });
  await row.getByRole("button", { name: button }).click();
  await page.getByRole("dialog").getByRole("button", { name: button }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
}

test("request, grant, view, revoke, and the history for each audience", async ({ page }) => {
  // The recruiter asks Dana to share.
  await signIn(page, ACCOUNTS.recruiter);
  await page.goto("/employer/candidates");
  await page.getByLabel("Candidate's email").fill(ACCOUNTS.dana);
  await page.getByRole("button", { name: "Send request" }).click();
  await expect(page.getByText(/request/i).first()).toBeVisible();
  // Recruiters have no consent history panel.
  await expect(page.getByText("Consent history")).toHaveCount(0);
  await signOut(page);

  // Dana shares.
  await signIn(page, ACCOUNTS.dana);
  await decide(page, "Northwind Synthetic Ltd", "Share my profile");
  await signOut(page);

  // The recruiter views the shared profile (recorded once).
  await signIn(page, ACCOUNTS.recruiter);
  await page.goto("/employer/candidates");
  await page.getByRole("button", { name: "View profile" }).first().click();
  await expect(page.getByText("Dana Candidate").first()).toBeVisible();
  await signOut(page);

  // Dana stops sharing and sees the whole history, organisation named, staff not.
  await signIn(page, ACCOUNTS.dana);
  await decide(page, "Northwind Synthetic Ltd", "Stop sharing");
  const history = page.getByRole("list", { name: "History" });
  await expect(history.getByText("Access revoked")).toBeVisible();
  await expect(history.getByText("Profile viewed")).toBeVisible();
  await expect(history.getByText("Access granted")).toBeVisible();
  await expect(history.getByText("Access requested")).toBeVisible();
  await expect(history).not.toContainText("Rita");
  await signOut(page);

  // The company admin sees the history but no longer Dana's name.
  await signIn(page, ACCOUNTS.northwindAdmin);
  await page.goto("/employer/candidates");
  const orgHistory = page.getByRole("list", { name: "Consent history" });
  await expect(orgHistory.getByText("Access revoked")).toBeVisible();
  await expect(orgHistory).not.toContainText("Dana");
  await expect(orgHistory.getByText(/Candidate not sharing/).first()).toBeVisible();
  await signOut(page);

  // The platform admin sees identifiers only.
  await signIn(page, ACCOUNTS.platformAdmin);
  await page.goto("/admin/audit");
  const platform = page.getByRole("list", { name: "Candidate consent events" });
  // The demo people have consent events of their own in this list.
  const northwind = platform.getByRole("listitem").filter({ hasText: "Northwind Synthetic Ltd" });
  await expect(northwind.getByText("Access revoked")).toBeVisible();
  await expect(platform).not.toContainText("Dana");
});

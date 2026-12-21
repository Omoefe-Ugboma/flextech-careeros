import { expect, test } from "@playwright/test";

import { ACCOUNTS, signIn } from "./helpers";

test("health endpoint and sign-in page load", async ({ page, request }) => {
  expect((await request.get("/health")).ok()).toBeTruthy();
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("a seeded candidate signs in and reaches the dashboard", async ({ page }) => {
  await signIn(page, ACCOUNTS.casey);
  await expect(page).toHaveURL(/\/dashboard/);
});

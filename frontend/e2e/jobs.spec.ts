// Job editing: an organisation edits a draft (requirements re-extracted),
// publishes it, a candidate sees it, and editing it again hides it until
// it is republished.
import { expect, test } from "@playwright/test";

import { ACCOUNTS, signIn, signOut } from "./helpers";

test("edit, re-extract, publish, and editing a published job returns it to draft", async ({ page }) => {
  await signIn(page, ACCOUNTS.northwindAdmin);
  await page.goto("/employer/jobs");
  let card = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Platform Engineer (draft)" }) });
  await card.getByRole("button", { name: "Edit" }).click();

  const form = page.getByRole("form", { name: "Edit Platform Engineer (draft)" });
  await form.getByLabel("Job title").fill("Platform Engineer");
  const description = form.getByLabel("Job description");
  const original = await description.inputValue();
  expect(original).toContain("Required skills: Kubernetes, Terraform");
  await description.fill(original.replace("Required skills: Kubernetes, Terraform", "Required skills: Kubernetes, Terraform, Ansible"));
  await form.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status")).toContainText('"Platform Engineer" was updated. Its requirements were extracted again');

  card = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Platform Engineer", exact: true }) });
  await expect(card).toContainText("Ansible");
  await card.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByRole("status")).toContainText("is now visible to job seekers");
  await signOut(page);

  await signIn(page, ACCOUNTS.casey);
  await page.goto("/jobs");
  await expect(page.getByText("Platform Engineer", { exact: true }).first()).toBeVisible();
  await signOut(page);

  // Editing the published job hides it again until republished.
  await signIn(page, ACCOUNTS.northwindAdmin);
  await page.goto("/employer/jobs");
  card = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Platform Engineer", exact: true }) });
  await card.getByRole("button", { name: "Edit" }).click();
  const again = page.getByRole("form", { name: "Edit Platform Engineer" });
  await expect(again).toContainText("Saving returns this job to draft");
  await again.getByLabel("Location (optional)").fill("Leeds (hybrid)");
  await again.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status")).toContainText("back in draft and hidden from job seekers");
  await signOut(page);

  await signIn(page, ACCOUNTS.casey);
  await page.goto("/jobs");
  await expect(page.getByText("Backend Engineer").first()).toBeVisible();
  await expect(page.getByText("Platform Engineer", { exact: true })).toHaveCount(0);
});

test("another organisation's admin neither sees nor can edit Northwind's jobs", async ({ page }) => {
  await signIn(page, ACCOUNTS.contosoAdmin);
  await page.goto("/employer/jobs");
  await expect(page.getByRole("heading", { name: "Contoso Support Engineer" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Backend Engineer|Data Analyst|Platform Engineer/ })).toHaveCount(0);
});

test("a failed extraction shows its reason and succeeds on retry", async ({ page }) => {
  await signIn(page, ACCOUNTS.recruiter);
  await page.goto("/employer/jobs");
  await page.getByLabel("Job title").fill("Site Reliability Engineer");
  await page.getByLabel("Job description").fill(
    "Keep our platform healthy and fast. [[fail-ai:2]]\nRequired skills: Linux, Prometheus\nPreferred skills: Go",
  );
  await page.getByRole("button", { name: "Save job" }).click();
  await expect(page.getByRole("status")).toContainText("could not be extracted yet");

  const card = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Site Reliability Engineer" }) });
  await expect(card.getByText("The AI service could not be reached.")).toBeVisible();
  // A short wait after the failure, then the retry is offered by itself.
  await expect(card.getByText("3 of 3 retries left.")).toBeVisible({ timeout: 15_000 });
  await card.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("status")).toContainText('The requirements of "Site Reliability Engineer" were extracted.');
  await expect(card).toContainText("Linux, Prometheus");
  await expect(card.getByRole("button", { name: "Publish" })).toBeVisible();
});

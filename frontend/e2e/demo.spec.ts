// Exploring the demo as each of the four people, as a visitor would: no
// password, every page opens, and the server refuses every change.
import { expect, test, type Page } from "@playwright/test";

const PEOPLE = [
  { title: "Experienced candidate", name: "Amara Vossbury", pages: 12 },
  { title: "New candidate", name: "Jonah Whitlowe", pages: 12 },
  { title: "Recruiter", name: "Idris Fenmoor", pages: 7 },
  { title: "Company administrator", name: "Rosalind Tembrook", pages: 8 },
];
const REFUSED = "This demo is view-only, so nothing was changed.";

async function enter(page: Page, title: string) {
  await page.goto("/login");
  await page.getByRole("button", { name: new RegExp(`^${title}`) }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
}

// Every page in the person's menu, once it has loaded.
async function menu(page: Page, expected: number): Promise<string[]> {
  const links = page.locator(".sidebar nav a");
  await expect(links).toHaveCount(expected);
  return links.evaluateAll((all) => all.map((a) => a.getAttribute("href")!));
}

for (const person of PEOPLE) {
  test(`${person.name}: every page opens and only reads`, async ({ page }) => {
    const changes: string[] = [];
    const problems: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/api/v1/") && request.method() !== "GET" && !request.url().includes("/api/v1/auth/")) {
        changes.push(`${request.method()} ${request.url()}`);
      }
    });
    page.on("response", (response) => {
      if (response.url().includes("/api/v1/") && response.status() >= 400 && !response.url().includes("/api/v1/auth/")) {
        problems.push(`${response.status()} ${response.url()}`);
      }
    });
    page.on("pageerror", (error) => problems.push(String(error)));

    await enter(page, person.title);
    await expect(page.locator(".demo-notice")).toContainText(`exploring the demo as ${person.name}`);
    await expect(page.locator(".demo-banner")).toHaveText(
      "Free to explore. CareerOS is a demonstration with fictional people, jobs and CVs. Please don't enter a real CV or personal details.",
    );
    const links = await menu(page, person.pages);
    expect(links.filter((link) => link.startsWith("/admin"))).toEqual([]);
    for (const link of links) {
      await page.goto(link);
      await expect(page.locator("#main-content h1").first()).toBeVisible();
      await page.waitForLoadState("networkidle");
    }
    await page.getByRole("button", { name: /^Notifications/ }).click();
    await page.waitForLoadState("networkidle");
    expect(changes).toEqual([]);
    expect(problems).toEqual([]);

    await page.goto("/admin");
    await expect(page.getByRole("heading", { name: "Platform overview" })).toHaveCount(0);
    await page.getByRole("button", { name: "Leave the demo" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });
}

test("a candidate cannot save a job or draft an application", async ({ page }) => {
  await enter(page, "Experienced candidate");
  await page.goto("/jobs");
  const save = page.getByRole("button", { name: /^Save/ }).first();
  await save.click();
  await expect(page.locator(".demo-notice")).toContainText(REFUSED);
});

test("a recruiter sees the pipeline and cannot move anyone", async ({ page }) => {
  await enter(page, "Recruiter");
  await expect(page.getByText("Applications by stage")).toBeVisible();
  await page.goto("/employer/applications");
  await page.getByRole("button", { name: /^Open .*application/ }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Cover letter" })).toBeVisible();
  await dialog.getByLabel("Stage").selectOption("hired");
  await dialog.getByRole("button", { name: "Move to Hired" }).click();
  await expect(page.locator(".demo-notice")).toContainText(REFUSED);
  await page.reload();
  await expect(page.getByRole("button", { name: "Hired (0)" })).toBeVisible();
});

test("an administrator cannot invite anyone", async ({ page }) => {
  await enter(page, "Company administrator");
  await page.goto("/organisation/team");
  await page.getByLabel(/email/i).first().fill("a.stranger@outside.example.org");
  await page.getByRole("button", { name: /invit/i }).first().click();
  await expect(page.locator(".demo-notice")).toContainText(REFUSED);
  await expect(page.locator("#main-content").getByText("a.stranger@outside.example.org")).toHaveCount(0);
});

test("every demo page fits a small phone", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 375, height: 812 });
  const overflow = async () => {
    await page.waitForLoadState("networkidle");
    return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  };
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Explore the demo" })).toBeVisible();
  expect(await overflow(), "/login").toBeLessThanOrEqual(1);
  for (const person of PEOPLE) {
    await enter(page, person.title);
    for (const link of await menu(page, person.pages)) {
      await page.goto(link);
      await expect(page.locator(".demo-notice")).toBeVisible();
      await expect(page.locator(".demo-banner")).toBeVisible();
      expect(await overflow(), `${person.name} ${link}`).toBeLessThanOrEqual(1);
      // Text for screen readers takes no room, whatever fonts this computer has.
      const widest = await page
        .locator(".sr-only")
        .evaluateAll((all) => Math.max(0, ...all.map((e) => e.getBoundingClientRect().width)));
      expect(widest, `hidden text on ${person.name} ${link}`).toBeLessThanOrEqual(1);
    }
    await page.getByRole("button", { name: "Leave the demo" }).click();
    await expect(page).toHaveURL(/\/login$/);
  }
});

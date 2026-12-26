// Responsive and role-access acceptance: each role's main pages at
// desktop, tablet and two phone widths: the page renders its heading,
// nothing overflows horizontally, and on narrow screens the navigation
// opens from the menu button. Then each role is kept out of the others'
// areas. Read-only: nothing here changes data.
import { expect, test, type Page } from "@playwright/test";

import { ACCOUNTS, signIn } from "./helpers";

const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "large phone", width: 430, height: 932 },
  { name: "small phone", width: 375, height: 812 },
];

const JOURNEYS: { role: string; email: string; pages: string[]; navLink: string }[] = [
  { role: "candidate", email: ACCOUNTS.casey, pages: ["/dashboard", "/cv", "/jobs", "/sharing", "/applications", "/settings"], navLink: "Job discovery" },
  {
    role: "company admin",
    email: ACCOUNTS.northwindAdmin,
    pages: ["/dashboard", "/employer/jobs", "/employer/applications", "/employer/candidates", "/organisation/team", "/organisation/profile"],
    navLink: "Organisation profile",
  },
  { role: "recruiter", email: ACCOUNTS.recruiter, pages: ["/employer/jobs", "/employer/applications", "/employer/candidates", "/organisation/profile"], navLink: "Organisation profile" },
  { role: "platform admin", email: ACCOUNTS.platformAdmin, pages: ["/admin", "/admin/organisations", "/admin/users", "/admin/audit"], navLink: "Audit log" },
];

async function horizontalOverflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

for (const viewport of VIEWPORTS) {
  for (const journey of JOURNEYS) {
    test(`${journey.role} at ${viewport.name} (${viewport.width}px)`, async ({ page }) => {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await signIn(page, journey.email);
      for (const path of journey.pages) {
        await page.goto(path);
        await expect(page.getByRole("heading", { level: 1 }).first(), path).toBeVisible();
        await page.waitForLoadState("networkidle");
        expect(await horizontalOverflow(page), `${path} overflows at ${viewport.width}px`).toBeLessThanOrEqual(1);
      }
      const menu = page.getByRole("button", { name: "Open navigation" });
      if (await menu.isVisible()) {
        await menu.click();
      }
      const nav = page.getByRole("complementary", { name: "Main navigation" });
      const link = nav.getByRole("link", { name: journey.navLink, exact: false }).first();
      await expect(link).toBeVisible();
      await link.click();
      await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    });
  }
}

const FORBIDDEN: { role: string; email: string; paths: string[]; marker: RegExp }[] = [
  { role: "candidate", email: ACCOUNTS.casey, paths: ["/admin/organisations", "/organisation/team", "/organisation/profile"], marker: /^Organisations$|^Team and invitations$|^Organisation profile$/ },
  { role: "recruiter", email: ACCOUNTS.recruiter, paths: ["/admin/organisations", "/organisation/team"], marker: /^Organisations$|^Team and invitations$/ },
  { role: "company admin", email: ACCOUNTS.northwindAdmin, paths: ["/admin/organisations", "/admin/audit"], marker: /^Organisations$|^Audit log$/ },
];

for (const rule of FORBIDDEN) {
  test(`${rule.role} is kept out of other roles' pages`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await signIn(page, rule.email);
    for (const path of rule.paths) {
      await page.goto(path);
      await page.waitForLoadState("networkidle");
      await expect(page.getByRole("heading", { level: 1, name: rule.marker }), path).toHaveCount(0);
    }
  });
}

test("a candidate opening the job posting page gets guidance, not a form", async ({ page }) => {
  // /employer/jobs is deliberately open to every signed-in user (it
  // explains how to register a company); the API refuses job management.
  await signIn(page, ACCOUNTS.casey);
  await page.goto("/employer/jobs");
  await expect(page.getByText("Job posting is for company accounts.")).toBeVisible();
  await expect(page.getByRole("button", { name: /Create|Save|Publish/ })).toHaveCount(0);
  await expect(page.getByRole("textbox")).toHaveCount(0);
});

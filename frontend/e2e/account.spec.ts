// Personal data export from Settings, as a candidate and as staff.
import { readFile } from "node:fs/promises";

import { expect, test } from "@playwright/test";

import { ACCOUNTS, signIn } from "./helpers";

for (const who of ["casey", "recruiter"] as const) {
  test(`${who} downloads their data as a ZIP`, async ({ page }) => {
    await signIn(page, ACCOUNTS[who]);
    await page.goto("/settings");
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download my data" }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/^careeros-data-\d{8}\.zip$/);
    const bytes = await readFile(await download.path());
    expect(bytes.subarray(0, 2).toString()).toBe("PK");
    const text = bytes.toString("latin1");
    expect(text).toContain("data.json");
    expect(text).toContain("README.txt");
    await expect(page.getByText(/Your data was downloaded as/)).toBeVisible();
  });
}

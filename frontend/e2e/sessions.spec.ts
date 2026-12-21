// Signed-in devices: two browser contexts are two devices. Signing out
// "all other devices" from one ends the other's session, which is sent
// back to the sign-in page; this device stays signed in.
import { expect, test } from "@playwright/test";

import { ACCOUNTS, signIn } from "./helpers";

test("sign out all other devices ends the other session and keeps this one", async ({ browser }) => {
  const laptop = await browser.newContext();
  const phone = await browser.newContext();
  try {
    const phonePage = await phone.newPage();
    await signIn(phonePage, ACCOUNTS.dana);

    const laptopPage = await laptop.newPage();
    await signIn(laptopPage, ACCOUNTS.dana);
    await laptopPage.goto("/settings");
    const list = laptopPage.getByRole("list", { name: "Signed-in devices" });
    await expect(list.getByText("This device")).toHaveCount(1);
    expect(await list.getByRole("listitem").count()).toBeGreaterThanOrEqual(2);

    await laptopPage.getByRole("button", { name: "Sign out all other devices" }).click();
    await expect(laptopPage.getByText(/other devices? (was|were) signed out\./)).toBeVisible();
    await expect(list.getByRole("listitem")).toHaveCount(1);

    // The other device is signed out: on its next load it is sent to sign in.
    await phonePage.goto("/settings");
    await expect(phonePage).toHaveURL(/\/login/);

    // This device is still signed in, also after a reload (refresh works).
    await laptopPage.reload();
    await expect(laptopPage.getByRole("list", { name: "Signed-in devices" })).toBeVisible();
  } finally {
    await laptop.close();
    await phone.close();
  }
});

import { expect, test } from "@playwright/test";
import { openDemo, openKitturTab } from "./helpers";

/**
 * The judge journey on the shared month_end instance. Every rupee value asserted here is a
 * Section 16 golden-scenario number, so the UI is checked against the same truth as the backend.
 */

test("landing page tells the story and one click opens the accountant workspace", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("MunimAI prepares.");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("The accountant files.");
  const ledger = page.getByRole("table");
  await expect(ledger).toContainText("₹3,400 overcharge flagged");
  await expect(ledger).toContainText("₹34,200 credit at risk");
  await expect(ledger).toContainText("Cash tax ₹19,010, not ₹40,610");

  await openDemo(page);
  const kittur = page.getByRole("row").filter({ hasText: "Kittur Cement and Hardware" });
  await expect(kittur).toContainText("₹5,310.00");
});

test("reconciliation shows claimable ITC, money at risk and the cases behind it", async ({ page }) => {
  await openKitturTab(page, "Reconciliation", "recon");
  await expect(page.getByText("₹58,210.00").first()).toBeVisible();
  await expect(page.getByText("₹5,310.00").first()).toBeVisible();
  await expect(page.getByText("No reconciliation items found for this run.")).toHaveCount(0);
  await expect(page.getByRole("cell", { name: "MISSING_IN_BOOKS" }).first()).toBeVisible();
  await expect(page.getByRole("cell", { name: "MATCHED" }).first()).toBeVisible();
});

test("GSTR-3B draft applies Rule 88A and shows the nudge saving", async ({ page }) => {
  await openKitturTab(page, "Returns", "returns");
  await expect(page.getByText("₹19,010.00").first()).toBeVisible();
  await expect(page.getByText(/₹40,610\.00/).first()).toBeVisible();
  await expect(page.getByText("₹21,600.00").first()).toBeVisible();
  await expect(page.getByText("SANDBOX").first()).toBeVisible();
});

test("e-way bill was issued in the sandbox with a 12-digit number starting with 9", async ({ page }) => {
  await openKitturTab(page, "E-way bills", "eway");
  await expect(page.getByText(/^9\d{11}$/).first()).toBeVisible();
  await expect(page.getByText("Valid till 19 Nov 2026, 11:59 pm").first()).toBeVisible();
});

test("audit chain re-verifies as intact", async ({ page }) => {
  await openKitturTab(page, "Rules Q&A and audit", "rules");
  await page.getByRole("link", { name: "Audit Chain" }).click();
  await page.getByRole("button", { name: "Re-Verify" }).click();
  await expect(page.getByText(/Chain Verified \(\d+ entries\)/)).toBeVisible();
});

test("rules Q&A answers with a dated, cited rate", async ({ page }) => {
  await openKitturTab(page, "Rules Q&A and audit", "rules");
  await page.getByPlaceholder(/Ask about HSN rates/).fill("What is the GST rate on cement?");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByText(/18%/).first()).toBeVisible();
  await expect(page.getByText(/09\/2025/).first()).toBeVisible();
});

test("owner chat: a typed GST question gets a cited reply and the agent feed is readable", async ({ page }) => {
  await openDemo(page);
  await page.getByRole("link", { name: "Simulator", exact: true }).click();
  const input = page.getByPlaceholder(/Type message/);
  await input.fill("What is the GST rate on cement?");
  await input.press("Enter");
  await expect(page.getByText(/HSN 2523/).last()).toBeVisible();
  await expect(page.getByText(/Prepared GSTR-1 and GSTR-3B drafts/).first()).toBeVisible();
  await expect(page.getByText(/"total_at_risk_paise"/)).toHaveCount(0);
});

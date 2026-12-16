import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const DEMO_CA = { email: "ca@demo.munimai.local", password: "demo-ca-pass" };
export const DEMO_CA2 = { email: "ca2@demo.munimai.local", password: "demo-ca-pass" };

/** Sign in the way a judge does: the one-click button on the landing page. */
export async function openDemo(page: Page): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: /Open the (live demo|workspace)/ }).click();
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByRole("heading", { name: "Clients Overview" })).toBeVisible();
}

/** Open a Kittur Cement workspace tab through the landing page's "Go straight to a screen" list. */
export async function openKitturTab(page: Page, screenLabel: string, tab: string): Promise<void> {
  await page.goto("/");
  const row = page.getByRole("listitem").filter({ hasText: screenLabel });
  await row.getByRole("button", { name: "Open" }).click();
  await expect(page).toHaveURL(new RegExp(`/app/clients/[0-9a-f-]+/${tab}$`));
  await expect(page.getByRole("heading", { name: /Kittur Cement and Hardware/ })).toBeVisible();
}

/** API login for a request context; returns the CSRF token for mutating calls. */
export async function apiLogin(
  request: APIRequestContext,
  creds: { email: string; password: string },
): Promise<string> {
  const resp = await request.post("/api/v1/auth/login", { data: creds });
  expect(resp.status(), await resp.text()).toBe(200);
  const body = (await resp.json()) as { csrf_token: string };
  return body.csrf_token;
}

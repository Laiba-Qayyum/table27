import { expect, test, type Browser, type Page } from "@playwright/test";

const PASSWORD = "e2e-password-123";
const ADMIN_EMAIL = "admin@example.com";
const ADMIN_PASSWORD = process.env.SEED_ADMIN_PASSWORD ?? "dev-only-admin-pass";

function uniqueEmail(tag: string): string {
  return `e2e-${tag}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;
}

async function signUp(page: Page, email: string): Promise<void> {
  await page.goto("/login");
  await page.getByTestId("toggle-mode").click();
  await page.getByTestId("email").fill(email);
  await page.getByTestId("password").fill(PASSWORD);
  await page.getByTestId("submit").click();
  await expect(page.getByTestId("nav-bookings")).toBeVisible();
}

async function logIn(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.getByTestId("email").fill(email);
  await page.getByTestId("password").fill(password);
  await page.getByTestId("submit").click();
  await expect(page.getByTestId("nav-bookings")).toBeVisible();
}

/** First table that is currently available at a venue (other runs may have booked some). */
async function firstAvailableTable(page: Page): Promise<string> {
  const table = page.locator('[data-testid^="table-"][data-state="available"]').first();
  await expect(table).toBeVisible();
  return (await table.getAttribute("data-testid")) as string;
}

async function newUserPage(browser: Browser, tag: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await signUp(page, uniqueEmail(tag));
  return page;
}

test("full journey: signup, queue, hold, pay, ticket, scan once, rescan rejected @mobile", async ({
  page,
  browser,
}) => {
  await signUp(page, uniqueEmail("journey"));

  // Queue + live map
  await page.goto("/venues/desert-bloom");
  await expect(page.getByTestId("queue-admitted")).toBeVisible();
  const tableId = await firstAvailableTable(page);
  await page.getByTestId(tableId).click();
  await page.getByTestId("hold-button").click();

  // Hold with countdown
  await expect(page).toHaveURL(/\/bookings\?focus=/);
  const booking = page.getByTestId("booking").first();
  await expect(booking).toHaveAttribute("data-status", "held");
  await expect(booking.getByTestId("countdown")).toHaveText(/^[45]:\d\d$/);

  // Pay (mock provider -> signed webhook)
  await booking.getByTestId("pay-button").click();
  await expect(page).toHaveURL(/\/pay\/mock\//);
  await page.getByTestId("mock-pay").click();
  await expect(page.getByTestId("booking").first()).toHaveAttribute("data-status", "confirmed");

  // Ticket
  await page.getByTestId("ticket-link").first().click();
  await expect(page.getByAltText("Ticket QR code")).toBeVisible();
  const payload = (await page.getByTestId("qr-payload").textContent())?.trim() ?? "";
  expect(payload).toMatch(/^T27\./);

  // Door staff scans it: first valid, second rejected
  const admin = await (await browser.newContext()).newPage();
  await logIn(admin, ADMIN_EMAIL, ADMIN_PASSWORD);
  await admin.goto("/admin/scan");
  await admin.getByTestId("manual-code").fill(payload);
  await admin.getByTestId("manual-submit").click();
  await expect(admin.getByTestId("scan-result")).toHaveAttribute("data-result", "valid");
  await admin.getByTestId("manual-submit").click();
  await expect(admin.getByTestId("scan-result")).toHaveAttribute("data-result", "already_used");
});

test("two users race for the same table: exactly one gets it", async ({ browser }) => {
  const [alice, bob] = await Promise.all([newUserPage(browser, "alice"), newUserPage(browser, "bob")]);
  for (const p of [alice, bob]) {
    await p.goto("/venues/creek-lantern");
    await expect(p.getByTestId("queue-admitted")).toBeVisible();
  }
  const tableId = await firstAvailableTable(alice);
  await alice.getByTestId(tableId).click();
  await bob.getByTestId(tableId).click();

  await Promise.all([alice.getByTestId("hold-button").click(), bob.getByTestId("hold-button").click()]);

  const outcome = async (p: Page) =>
    (await p.waitForURL(/\/bookings/, { timeout: 5000 }).then(() => "won").catch(() => null)) ??
    ((await p.getByTestId("hold-error").isVisible()) ? "lost" : "unknown");
  const results = (await Promise.all([outcome(alice), outcome(bob)])).sort();
  expect(results).toEqual(["lost", "won"]);
});

test("security headers and CSP are present on pages", async ({ page }) => {
  const res = await page.goto("/");
  const headers = res?.headers() ?? {};
  expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(headers["content-security-policy"]).toMatch(/script-src 'self' 'nonce-/);
  expect(headers["x-content-type-options"]).toBe("nosniff");
  expect(headers["x-frame-options"]).toBe("DENY");
});

test("STRIDE S7: login redirect cannot send users to another site", async ({ page, baseURL }) => {
  const email = uniqueEmail("redirect");
  await page.goto("/login?next=//evil.example/phish");
  await page.getByTestId("toggle-mode").click();
  await page.getByTestId("email").fill(email);
  await page.getByTestId("password").fill(PASSWORD);
  await page.getByTestId("submit").click();
  await expect(page.getByTestId("nav-bookings")).toBeVisible();
  expect(new URL(page.url()).origin).toBe(new URL(baseURL as string).origin);
});

test("STRIDE I6: injected markup is rendered as text, not executed", async ({ page }) => {
  // React escapes text; the CSP would block inline script even if it did not.
  let dialog = false;
  page.on("dialog", () => (dialog = true));
  await page.goto("/login?next=%22%3E%3Cscript%3Ealert(1)%3C/script%3E");
  await page.getByTestId("email").fill("<img src=x onerror=alert(1)>@example.com");
  await page.getByTestId("password").fill("<script>alert(1)</script>");
  await page.getByTestId("submit").click();
  await page.waitForTimeout(500);
  expect(dialog).toBe(false);
});

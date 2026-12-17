/**
 * Captures screenshots of the real booking journey for the README demo GIF.
 * Not part of the test suite (no .spec suffix). Run:
 *   npx tsx e2e/demo-capture.ts  (or: npx playwright test --config e2e/demo.config.ts)
 * Frames go to ../docs/demo-frames/ (not committed); docs/make_gif.py turns them into a GIF.
 */
import { chromium, devices, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

const BASE = process.env.BASE_URL ?? "http://localhost:8080";
const OUT = path.resolve(__dirname, "..", "..", "docs", "demo-frames");
const ADMIN_PASSWORD = process.env.SEED_ADMIN_PASSWORD ?? "dev-only-admin-pass";
let frame = 0;

async function shot(page: Page, hold = 1): Promise<void> {
  await page.waitForTimeout(400);
  for (let i = 0; i < hold; i++) {
    await page.screenshot({ path: path.join(OUT, `${String(frame++).padStart(3, "0")}.png`) });
  }
}

async function main(): Promise<void> {
  mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const phone = { ...devices["Pixel 7"], deviceScaleFactor: 1 };
  const page = await (await browser.newContext(phone)).newPage();

  await page.goto(`${BASE}/`);
  await shot(page, 3);
  await page.goto(`${BASE}/login`);
  await page.getByTestId("toggle-mode").click();
  await page.getByTestId("email").fill(`demo-${Date.now()}@example.com`);
  await page.getByTestId("password").fill("demo-password-123");
  await shot(page, 2);
  await page.getByTestId("submit").click();
  await page.getByTestId("nav-bookings").waitFor();

  await page.goto(`${BASE}/venues/marina-skyline`);
  await page.getByTestId("queue-admitted").waitFor();
  await shot(page, 2);
  const table = page.locator('[data-testid^="table-"][data-state="available"]').first();
  await table.click();
  await page.getByTestId("hold-button").scrollIntoViewIfNeeded();
  await shot(page, 3);
  await page.getByTestId("hold-button").click();
  await page.waitForURL(/\/bookings/);
  await shot(page, 3);

  await page.getByTestId("pay-button").first().click();
  await page.waitForURL(/\/pay\/mock\//);
  await shot(page, 2);
  await page.getByTestId("mock-pay").click();
  await page.waitForURL(/\/bookings/);
  await page.locator('[data-testid="booking"][data-status="confirmed"]').first().waitFor();
  await shot(page, 2);
  await page.getByTestId("ticket-link").first().click();
  await page.getByAltText("Ticket QR code").waitFor();
  await shot(page, 4);
  const payload = (await page.getByTestId("qr-payload").textContent())?.trim() ?? "";

  const door = await (await browser.newContext(phone)).newPage();
  await door.goto(`${BASE}/login`);
  await door.getByTestId("email").fill("admin@example.com");
  await door.getByTestId("password").fill(ADMIN_PASSWORD);
  await door.getByTestId("submit").click();
  await door.getByTestId("nav-bookings").waitFor();
  await door.goto(`${BASE}/admin/scan`);
  await door.getByTestId("manual-code").fill(payload);
  await door.getByTestId("manual-submit").click();
  await door.getByTestId("scan-result").waitFor();
  await shot(door, 4);
  await door.getByTestId("manual-submit").click();
  await door.locator('[data-result="already_used"]').waitFor();
  await shot(door, 4);

  await browser.close();
  console.log(`wrote ${frame} frames to ${OUT}`);
}

void main();

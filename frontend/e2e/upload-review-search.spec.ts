import path from "node:path";
import { expect, test } from "@playwright/test";

// Requires the full stack to be running (docker compose up) at PLAYWRIGHT_BASE_URL.
test("upload an invoice, correct its total, then find it with search", async ({ page }) => {
  await page.goto("/upload");
  await page.locator('input[type="file"]').setInputFiles(
    path.join(__dirname, "fixtures", "invoice.pdf"));
  await page.getByRole("button", { name: "Upload files" }).click();

  const open = page.getByRole("link", { name: "Open" }).first();
  await expect(open).toBeVisible({ timeout: 60_000 });
  await open.click();

  await expect(page.getByRole("heading", { name: "INV-2024-0007" })).toBeVisible({ timeout: 90_000 });

  const total = page.locator('[data-field="total"]');
  await total.getByRole("button", { name: "Edit" }).click();
  const input = total.getByRole("textbox");
  await input.fill("560.00");
  await total.getByRole("button", { name: "Save" }).click();

  await expect(page.getByText("SUBTOTAL_TAX_NE_TOTAL")).toBeVisible();

  await total.getByRole("button", { name: "Edit" }).click();
  await total.getByRole("textbox").fill("549.99");
  await total.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("SUBTOTAL_TAX_NE_TOTAL")).toHaveCount(0);

  await page.goto("/search?q=INV-2024-0007");
  await expect(page.getByRole("link", { name: "INV-2024-0007" }).first()).toBeVisible();
});

// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

import { expect, test, TOKEN } from "./fixtures";

test("rejects a wrong token and keeps the user on the connect screen", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("token-input").fill("wrong-token");
  await page.getByTestId("connect").click();
  await expect(page.getByTestId("connect-error")).toHaveText("token rejected");
  await expect(page.getByTestId("live-status")).toHaveCount(0);
});

test("reports an endpoint with no orb server", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("endpoint-input").fill("http://127.0.0.1:9");
  await page.getByTestId("token-input").fill(TOKEN);
  await page.getByTestId("connect").click();
  await expect(page.getByTestId("connect-error")).toContainText("no orb server");
});

test("connects, remembers the endpoint across reloads, and disconnects", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("token-input").fill(TOKEN);
  await page.getByTestId("connect").click();
  await expect(page.getByTestId("live-status")).toHaveText("live");
  await expect(page.getByTestId("endpoint")).toContainText("127.0.0.1:8740");

  await page.reload();
  await expect(page.getByTestId("live-status")).toHaveText("live");

  await page.getByTestId("disconnect").click();
  await expect(page.getByTestId("connect")).toBeVisible();
  await expect(page.getByRole("button", { name: /^local / })).toBeVisible();
  await expect(page.getByRole("button", { name: "Forget local" })).toBeVisible();
});

test("the API refuses unauthenticated requests", async ({ request }) => {
  const r = await request.get("/api/v1/instances");
  expect(r.status()).toBe(401);
  const ok = await request.get("/api/v1/instances", { headers: { Authorization: `Bearer ${TOKEN}` } });
  expect(ok.status()).toBe(200);
});

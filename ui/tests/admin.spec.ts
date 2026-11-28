// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

import { expect, PREFIX, test } from "./fixtures";

// Host-level admin pages that need no VM: storage, networks, explorer, tasks, images, health.

test("volume create, resize, clone and delete through the Storage page", async ({ connected: page, orb }) => {
  const name = `${PREFIX}vol`.replace(/[^a-zA-Z0-9_-]/g, "");
  await page.goto("/#/storage");
  await page.getByTestId("volume-create").click();
  await page.getByTestId("volume-name").fill(name);
  await page.getByTestId("volume-size").fill("256M");
  await page.getByRole("button", { name: "Create", exact: true }).click();

  const row = page.locator(`[data-testid=volumes-table] tr[data-row="${name}"]`);
  await expect(row).toContainText("256 MiB");
  await expect(row).toContainText("ext4");

  await row.getByRole("button", { name: "Resize" }).click();
  await page.getByLabel("New size").fill("512M");
  await page.getByRole("button", { name: "Resize", exact: true }).last().click();
  await expect(row).toContainText("512 MiB");

  await row.getByRole("button", { name: "Clone" }).click();
  await page.getByRole("button", { name: "Clone", exact: true }).last().click();
  const copy = page.locator(`[data-testid=volumes-table] tr[data-row="${name}-copy"]`);
  await expect(copy).toContainText("512 MiB");

  for (const [r, n] of [[copy, `${name}-copy`], [row, name]] as const) {
    await r.getByRole("button", { name: "Delete" }).click();
    await page.getByLabel("Confirmation text").fill(n);
    await page.getByRole("button", { name: "Delete", exact: true }).last().click();
    await expect(r).toHaveCount(0);
  }
  const vols = await orb.get<{ name: string }[]>("/volumes");
  expect(vols.map((v) => v.name)).not.toContain(name);
});

test("a CNI network can be created and deleted; the default network is protected", async ({ connected: page }) => {
  const name = `${PREFIX}net`.replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 12);
  await page.goto("/#/networks");
  await page.getByTestId("network-create").click();
  await page.getByTestId("network-name").fill(name);
  await page.getByTestId("network-subnet").fill("10.97.0.0/24");
  await page.getByRole("button", { name: "Create", exact: true }).click();

  const row = page.locator(`[data-testid=networks-table] tr[data-row="${name}"]`);
  await expect(row).toContainText("10.97.0.0/24");
  await expect(row).toContainText("10.97.0.1");

  await expect(page.locator(`[data-testid=networks-table] tr[data-row="cocoon"]`).getByRole("button", { name: "Delete" }))
    .toBeDisabled();

  await row.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Delete", exact: true }).last().click();
  await expect(row).toHaveCount(0);
});

test("invalid input surfaces the server's error and changes nothing", async ({ connected: page, orb }) => {
  await page.goto("/#/networks");
  await page.getByTestId("network-create").click();
  await page.getByTestId("network-name").fill("bad");
  await page.getByTestId("network-subnet").fill("not-a-cidr");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("subnet must be CIDR");
  const nets = await orb.get<{ name: string }[]>("/networks");
  expect(nets.map((n) => n.name)).not.toContain("bad");
});

test("the API explorer calls endpoints and reports status codes", async ({ connected: page, orb }) => {
  // Whatever templates this host has, the explorer must show the same list the API returns.
  const templates = await orb.get<{ name: string }[]>("/templates");
  await page.goto("/#/api");
  await page.getByTestId("api-search").fill("/templates");
  await page.locator('[data-endpoint="GET /api/v1/templates"]').click();
  await page.getByTestId("api-send").click();
  await expect(page.getByTestId("api-status")).toHaveText("200");
  for (const t of templates) await expect(page.getByTestId("api-result")).toContainText(t.name);
  if (!templates.length) await expect(page.getByTestId("api-result")).toContainText("[]");

  await page.getByTestId("api-search").fill("instances/{name}");
  await page.locator('[data-endpoint="GET /api/v1/instances/{name}"]').click();
  await page.getByTestId("param-name").fill("does-not-exist");
  await page.getByTestId("api-send").click();
  await expect(page.getByTestId("api-status")).toHaveText("404");
  await expect(page.getByTestId("api-result")).toContainText("no instance named");
});

test("garbage collection dry run reports without evicting", async ({ connected: page, orb }) => {
  const before = (await orb.get<{ id: string }[]>("/snapshots")).length;
  await page.goto("/#/snapshots");
  await page.getByTestId("gc").click();
  await page.getByLabel("Evict snapshots").check();
  await page.getByRole("button", { name: "Dry run" }).click();
  await expect(page.getByTestId("gc-log")).toContainText(/would-evict|nothing to collect/);
  expect((await orb.get<{ id: string }[]>("/snapshots")).length).toBe(before);
});

test("host health checks render cocoon-check results", async ({ connected: page }) => {
  await page.goto("/#/settings");
  await page.getByTestId("doctor").click();
  const table = page.getByTestId("doctor-table");
  await expect(table).toContainText("/dev/kvm accessible");
  await expect(table.locator('[data-state="PASS"]').first()).toBeVisible();
  await expect(table).toContainText("Binary dependencies");
});

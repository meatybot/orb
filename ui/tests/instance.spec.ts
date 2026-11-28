// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

import { expect, Orb, PREFIX, test } from "./fixtures";

// One real microVM drives the whole lifecycle; tests run serially and share it.
test.describe.configure({ mode: "serial" });

const VM = `${PREFIX}-vm`;
const FORK = `${PREFIX}-fork`;

interface Detail { cpu: number; memory: number; state: string; ip: string; forked_from: string | null;
  raw: { config: { shared_memory?: boolean } } }

test.afterAll(async ({ request }) => {
  const orb = new Orb(request);
  await orb.remove(FORK);
  await orb.remove(VM);
});

test("launch an instance from an image through the wizard", async ({ connected: page, orb }) => {
  await page.goto("/#/instances");
  await page.getByTestId("launch").click();
  await page.getByTestId("src-image").check();
  await page.getByTestId("launch-image").fill("ghcr.io/cocoonstack/cocoon/ubuntu:24.04");
  await page.getByTestId("launch-name").fill(VM);
  await page.getByTestId("launch-cpu").fill("1");
  await page.getByTestId("launch-memory").fill("1G");
  await page.getByTestId("launch-storage").fill("10G");
  await page.getByText("Advanced: CPU limits, memory, devices").click();
  await page.getByTestId("opt-shared").check();
  await page.getByRole("button", { name: "Launch", exact: true }).click();

  await expect(page).toHaveURL(new RegExp(`#/instances/${VM}`), { timeout: 120_000 });
  await expect(page.getByTestId("instance-title")).toHaveText(VM);
  await expect(page.locator(".page-head [data-state]")).toHaveAttribute("data-state", "running");

  const info = await orb.get<Detail>(`/instances/${VM}`);
  expect(info.cpu).toBe(1);
  expect(info.memory).toBe(1024 ** 3);
  expect(info.raw.config.shared_memory).toBe(true);
});

test("instances list filters and links to the instance", async ({ connected: page }) => {
  await page.goto("/#/instances");
  const rows = page.locator("[data-testid=instances-table] tbody tr[data-row]");
  await page.getByTestId("instance-filter").fill(VM);
  await expect(rows).toHaveCount(1);
  await page.getByTestId("instance-filter").fill("zzz-no-match");
  await expect(rows).toHaveCount(0);
  await page.getByTestId("instance-filter").fill(VM);
  await rows.first().getByTestId("instance-link").click();
  await expect(page.getByTestId("instance-title")).toHaveText(VM);
});

test("run a command and see stdout and exit code", async ({ connected: page }) => {
  await page.goto(`/#/instances/${VM}`);
  await page.getByTestId("exec-input").fill("echo orb-$((6*7)); hostname; exit 4");
  await page.getByTestId("exec-run").click();
  const out = page.getByTestId("exec-output");
  await expect(out).toContainText("orb-42");
  await expect(out).toContainText(VM);
  await expect(out).toContainText("[exit 4");
});

test("the web terminal runs an interactive shell inside the guest", async ({ connected: page }) => {
  await page.goto(`/#/instances/${VM}?tab=terminal`);
  await expect(page.getByTestId("terminal-status")).toHaveText("connected");
  await page.locator(".xterm").click();
  await page.keyboard.type("echo TERM_OK_$((40+2)) $(hostname)\n");
  await expect(page.locator(".xterm-rows")).toContainText(`TERM_OK_42 ${VM}`);
});

test("upload, list, download and delete guest files", async ({ connected: page }) => {
  await page.goto(`/#/instances/${VM}?tab=files`);
  await expect(page.getByTestId("files-path")).toHaveValue("/root");
  await page.getByTestId("files-upload").setInputFiles({ name: "hello.txt", mimeType: "text/plain",
    buffer: Buffer.from("hi from playwright\n") });
  const row = page.locator('[data-testid=files-table] tr[data-file="hello.txt"]');
  await expect(row).toContainText("19 B");

  const download = page.waitForEvent("download");
  await row.getByRole("link", { name: "Download" }).click();
  const stream = await (await download).createReadStream();
  const chunks: Buffer[] = [];
  for await (const c of stream) chunks.push(Buffer.from(c));
  expect(Buffer.concat(chunks).toString()).toBe("hi from playwright\n");

  await row.getByRole("button", { name: "Delete hello.txt" }).click();
  await page.getByRole("button", { name: "Delete", exact: true }).last().click();
  await expect(row).toHaveCount(0);
});

test("checkpoint then rollback reverts guest state", async ({ connected: page, orb }) => {
  await page.goto(`/#/instances/${VM}`);
  await page.getByTestId("act-checkpoint").click();
  await page.getByTestId("cp-label").fill("before");
  await page.getByRole("button", { name: "Checkpoint", exact: true }).last().click();
  await expect(page.getByTestId("summary")).toContainText("before");

  await orb.exec(VM, "echo changed > /root/after.txt");

  await page.goto(`/#/instances/${VM}?tab=snapshots`);
  await page.getByTestId("rollback-before").click();
  await page.getByRole("button", { name: "Roll back", exact: true }).last().click();
  await expect(page.locator(".toast").filter({ hasText: "Rollback to before: done" })).toBeVisible();

  expect((await orb.exec(VM, "test -e /root/after.txt && echo present || echo absent")).stdout.trim()).toBe("absent");
});

test("attach and detach a volume while the instance runs", async ({ connected: page, orb }) => {
  const vol = `${PREFIX}d`.replace(/[^a-zA-Z0-9_-]/g, "");
  await orb.post("/volumes", { name: vol, size: "128M" });
  try {
    await page.goto(`/#/instances/${VM}?tab=storage`);
    await page.getByTestId("attach-volume").selectOption(vol);
    await page.getByTestId("attach-disk").click();
    await expect(page.getByTestId("attached-disk")).toContainText(`virtio-${vol}`);
    expect((await orb.exec(VM, `test -b /dev/disk/by-id/virtio-${vol} && echo yes`)).stdout.trim()).toBe("yes");

    const vols = await orb.get<{ name: string; attached_to: { vm: string }[] }[]>("/volumes");
    expect(vols.find((v) => v.name === vol)?.attached_to.map((a) => a.vm)).toEqual([VM]);

    await page.getByTestId("attached-disk").getByRole("button", { name: "Detach" }).click();
    await expect(page.getByTestId("attached-disk")).toHaveCount(0);
  } finally {
    await orb.delete(`/volumes/${vol}`);
  }
});

test("share a host directory into the guest over virtiofs", async ({ connected: page, orb }) => {
  await page.goto(`/#/instances/${VM}?tab=storage`);
  await page.getByTestId("share-host").fill("/etc/cni/net.d");
  await page.getByLabel("Share tag").fill("cni");
  await page.getByLabel("Guest mount").fill("/mnt/cni");
  await page.getByTestId("share-add").click();
  await expect(page.getByTestId("share-row")).toContainText("virtiofsd up");
  expect((await orb.exec(VM, "ls /mnt/cni")).stdout).toContain("10-cocoon.conflist");

  await page.getByTestId("share-row").getByRole("button", { name: "Detach" }).click();
  await expect(page.getByTestId("share-row")).toHaveCount(0);
  expect(await orb.get<unknown[]>("/shares")).toEqual([]);
});

test("pause frees the VM and resume continues with the same processes", async ({ connected: page, orb }) => {
  const pid = (await orb.exec(VM, "nohup sleep 9999 >/dev/null 2>&1 & echo $!")).stdout.trim();

  await page.goto(`/#/instances/${VM}`);
  await page.getByTestId("act-pause").click();
  await expect(page.locator(".page-head [data-state]")).toHaveAttribute("data-state", "paused");
  expect((await orb.get<Detail>(`/instances/${VM}`)).state).toBe("paused");

  await page.getByTestId("act-start").click();
  await expect(page.locator(".page-head [data-state]")).toHaveAttribute("data-state", "running");
  expect((await orb.exec(VM, `kill -0 ${pid} && echo alive`)).stdout.trim()).toBe("alive");
});

test("fork copies the running instance into an independent one", async ({ connected: page, orb }) => {
  await orb.exec(VM, "echo from-parent > /root/lineage");
  await page.goto(`/#/instances/${VM}`);
  await page.getByTestId("act-fork").click();
  await page.getByTestId("fork-name").fill(FORK);
  await page.getByRole("button", { name: "Fork", exact: true }).last().click();
  await expect(page).toHaveURL(new RegExp(`#/instances/${FORK}`), { timeout: 120_000 });

  const fork = await orb.get<Detail>(`/instances/${FORK}`);
  const src = await orb.get<Detail>(`/instances/${VM}`);
  expect(fork.forked_from).toBe(VM);
  expect(fork.ip).not.toBe(src.ip);
  expect((await orb.exec(FORK, "cat /root/lineage; hostname")).stdout).toBe(`from-parent\n${FORK}\n`);
  await orb.exec(FORK, "echo fork-only > /root/fork-only");
  expect((await orb.exec(VM, "test -e /root/fork-only && echo leak || echo isolated")).stdout.trim()).toBe("isolated");
});

test("delete requires typing the name and removes instance and checkpoints", async ({ connected: page, orb }) => {
  for (const name of [FORK, VM]) {
    await page.goto(`/#/instances/${name}`);
    await page.getByTestId("act-delete").click();
    await page.getByRole("button", { name: "Delete", exact: true }).last().click();
    await expect(page.getByTestId("instance-title")).toHaveText(name);
    await page.getByLabel("Confirmation text").fill(name);
    await page.getByRole("button", { name: "Delete", exact: true }).last().click();
    await expect(page).toHaveURL(/#\/instances$/);
  }
  const names = (await orb.get<{ name: string }[]>("/instances")).map((i) => i.name);
  expect(names).not.toContain(VM);
  const snaps = (await orb.get<{ name: string }[]>("/snapshots")).map((s) => s.name);
  expect(snaps.filter((s) => s.startsWith(`ses/${VM}/`))).toEqual([]);
});

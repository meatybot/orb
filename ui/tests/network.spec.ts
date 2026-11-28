// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

import { expect, Orb, PREFIX, test } from "./fixtures";
import type { Page } from "@playwright/test";
import { connect as tcpConnect } from "node:net";

/** Connect from the host itself and read one line: "ok", or "blocked" on error or a 3 s timeout. */
function hostProbe(ip: string, port: number): Promise<string> {
  // Executor form: the tests run on the host's Node 20, which predates Promise.withResolvers.
  return new Promise((resolve) => {
    const sock = tcpConnect({ host: ip, port, timeout: 3000 });
    sock.setEncoding("utf8");
    sock.once("data", (d) => { resolve(String(d).trim()); sock.destroy(); });
    sock.once("timeout", () => { resolve("blocked"); sock.destroy(); });
    sock.once("error", () => resolve("blocked"));
  });
}

// Two real instances: the target under test and a peer that probes it over the bridge network.
test.describe.configure({ mode: "serial" });

const VM = `${PREFIX}-net`;
const PEER = `${PREFIX}-peer`;
const GROUP = `${PREFIX}g`.replace(/[^a-zA-Z0-9_-]/g, "");

interface Nic { tap: string; network: { ip: string } | null }
interface Detail { ip: string; raw: { network_configs: Nic[] } }

async function boot(orb: Orb, name: string) {
  const t = await orb.task("POST", "/instances", { name, cpu: 1, memory: "1G", storage: "10G" });
  expect(t.status, String(t.error)).toBe("success");
}

/** Start a one-line TCP responder on port 8080 inside the guest (the image has perl, not nc). */
async function listen(orb: Orb, name: string) {
  await orb.exec(name, "printf '%s\\n' 'use IO::Socket::INET; my $s=IO::Socket::INET->new(LocalPort=>8080,Listen=>8," +
    "ReuseAddr=>1) or die; while (my $c=$s->accept) { print $c \"ok\\n\"; close $c }' > /root/l.pl; " +
    "nohup perl /root/l.pl >/dev/null 2>&1 & sleep 0.5");
}

/** What the peer sees when it connects to ip:port: "ok", or "blocked" on drop/refuse/timeout. */
async function probe(orb: Orb, ip: string, port: number) {
  const out = await orb.exec(PEER, `timeout 3 bash -c 'exec 3<>/dev/tcp/${ip}/${port}; head -n1 <&3' 2>/dev/null || echo blocked`);
  return out.stdout.trim();
}

/** Click Apply and wait until the server has applied the ruleset. The button is also disabled while
 *  the request is in flight, so waiting for it to be disabled races the save. */
async function applyFirewall(page: Page) {
  await page.getByTestId("fw-save").click();
  await expect(page.locator(".toast").filter({ hasText: "Firewall applied" }).last()).toBeVisible();
}

test.beforeAll(async ({ request }) => {
  const orb = new Orb(request);
  await boot(orb, VM);
  await boot(orb, PEER);
  await listen(orb, VM);
});

test.afterAll(async ({ request }) => {
  const orb = new Orb(request);
  await orb.remove(VM);
  await orb.remove(PEER);
  await orb.delete(`/firewall/groups/${GROUP}`);
});

test("added interfaces get their own address and only NIC 1 routes", async ({ connected: page, orb }) => {
  await page.goto(`/#/instances/${VM}?tab=network`);
  const rows = page.locator("[data-testid=nics] tbody tr[data-nic]");
  await expect(rows).toHaveCount(1);

  await page.getByTestId("nic-add").click();
  await expect(rows).toHaveCount(2, { timeout: 60_000 });
  await page.getByTestId("nic-add").click();
  await expect(rows).toHaveCount(3, { timeout: 60_000 });

  const ips = (await page.getByTestId("nic-ip").allTextContents()).map((s) => s.split("/")[0]);
  expect(new Set(ips).size).toBe(3);

  // The guest holds every address, once, and has a single default route.
  const guest = await orb.exec(VM, "ip -4 -o addr show | awk '$2!=\"lo\"{print $4}'; echo routes=$(ip -4 route show default | wc -l)");
  for (const ip of ips) expect(guest.stdout).toContain(`${ip}/`);
  expect(guest.stdout.match(/^routes=(\d+)/m)?.[1]).toBe("1");

  // Every address keeps answering another instance. Several rounds, because the original bug only
  // showed once the peer had learned the guest's MACs: replies then left through the wrong TAP.
  for (let round = 0; round < 3; round++) {
    for (const ip of ips) expect(await probe(orb, ip, 8080), `${ip}, round ${round + 1}`).toBe("ok");
  }
});

test("only the last interface can be removed, and removing it releases its address", async ({ connected: page, orb }) => {
  await page.goto(`/#/instances/${VM}?tab=network`);
  const rows = page.locator("[data-testid=nics] tbody tr[data-nic]");
  await expect(rows.nth(0).getByRole("button", { name: /^Remove/ })).toBeDisabled();
  await expect(rows.nth(1).getByRole("button", { name: /^Remove/ })).toBeDisabled();

  const lastIp = (await rows.nth(2).getByTestId("nic-ip").textContent())!.split("/")[0];
  await rows.nth(2).getByRole("button", { name: /^Remove/ }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).last().click();
  await expect(rows).toHaveCount(2, { timeout: 60_000 });

  expect((await orb.exec(VM, "ip -4 -o addr")).stdout).not.toContain(`${lastIp}/`);
  const d = await orb.get<Detail>(`/instances/${VM}`);
  expect(d.raw.network_configs.map((n) => n.network?.ip)).not.toContain(lastIp);
});

test("a firewall group created in Settings is listed with its rules", async ({ connected: page }) => {
  await page.goto("/#/settings?section=firewall");
  await page.getByTestId("fw-group-new").click();
  await page.getByTestId("fw-group-name").fill(GROUP);
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.locator(`[data-group="${GROUP}"]`)).toContainText("0 rules");

  await page.getByTestId("add-in-rule").click();
  await page.getByLabel("Rule 1 ports").fill("8080");
  await page.getByLabel("Rule 1 comment").fill("probe port");
  await page.getByTestId("fw-group-save").click();
  await expect(page.locator(`[data-group="${GROUP}"]`)).toContainText("1 rule");
});

test("enabling the firewall drops traffic that no rule allows", async ({ connected: page, orb }) => {
  const ip = (await orb.get<Detail>(`/instances/${VM}`)).ip;
  expect(await probe(orb, ip, 8080)).toBe("ok");

  await page.goto(`/#/instances/${VM}?tab=firewall`);
  await page.getByLabel("Firewall enabled").check();
  await page.getByTestId("fw-default-in").selectOption("drop");
  await applyFirewall(page);

  expect(await probe(orb, ip, 8080)).toBe("blocked");
  // Outbound defaults to allow, and replies to the instance's own connections pass.
  expect((await orb.exec(VM, "curl -4 -s -m 6 -o /dev/null -w %{http_code} http://1.1.1.1/")).stdout).toBe("301");
});

test("selecting a group opens exactly its port, and counts the hit", async ({ connected: page, orb }) => {
  const ip = (await orb.get<Detail>(`/instances/${VM}`)).ip;
  await page.goto(`/#/instances/${VM}?tab=firewall`);
  await page.getByLabel(`Use group ${GROUP}`).check();
  await applyFirewall(page);

  expect(await probe(orb, ip, 8080)).toBe("ok");
  expect(await probe(orb, ip, 22)).toBe("blocked");
  await expect(page.locator(`[data-testid=fw-groups] tr[data-group="${GROUP}"]`)).toContainText(/[1-9]\d* hits/, { timeout: 15_000 });
});

test("an instance rule scoped to a source address wins over the group", async ({ connected: page, orb }) => {
  const ip = (await orb.get<Detail>(`/instances/${VM}`)).ip;
  const peerIp = (await orb.get<Detail>(`/instances/${PEER}`)).ip;
  await page.goto(`/#/instances/${VM}?tab=firewall`);
  await page.getByTestId("add-in-rule").click();
  await page.getByLabel("Rule 1 action").selectOption("reject");
  await page.getByLabel("Rule 1 ports").fill("8080");
  await page.getByLabel("Rule 1 remote").fill(`${peerIp}/32`);
  await applyFirewall(page);

  expect(await probe(orb, ip, 8080)).toBe("blocked");
  // The host (the bridge gateway, where this test runs) is a different source, so the group's allow
  // still applies to it.
  expect(await hostProbe(ip, 8080)).toBe("ok");
});

test("a group that is in use cannot be deleted", async ({ connected: page }) => {
  await page.goto("/#/settings?section=firewall");
  await page.locator(`[data-group="${GROUP}"]`).click();
  await expect(page.getByRole("button", { name: "Delete", exact: true })).toBeDisabled();
  await expect(page.getByTestId("fw-group-editor")).toContainText(`Used by: ${VM}`);
});

test("invalid rules are refused and the live firewall is left as it was", async ({ connected: page, orb }) => {
  const before = await orb.get<{ rules: unknown[] }>(`/instances/${VM}/firewall`);
  await page.goto(`/#/instances/${VM}?tab=firewall`);
  await page.getByTestId("add-in-rule").click();
  const n = before.rules.length + 1;
  await page.getByLabel(`Rule ${n} remote`).fill("not-an-address");
  await page.getByTestId("fw-save").click();
  await expect(page.getByRole("alert")).toContainText("invalid address or CIDR");
  const after = await orb.get<{ rules: unknown[] }>(`/instances/${VM}/firewall`);
  expect(after.rules.length).toBe(before.rules.length);
});

test("disabling the firewall restores open access", async ({ connected: page, orb }) => {
  const ip = (await orb.get<Detail>(`/instances/${VM}`)).ip;
  await page.goto(`/#/instances/${VM}?tab=firewall`);
  await page.getByLabel("Firewall enabled").uncheck();
  await applyFirewall(page);
  expect(await probe(orb, ip, 8080)).toBe("ok");
});

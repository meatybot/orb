// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

import { test as base, expect, type APIRequestContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { homedir } from "node:os";

export const TOKEN = process.env.ORB_TOKEN ?? readFileSync(`${homedir()}/.config/orb/token`, "utf8").trim();
export const PREFIX = `pw-${Date.now().toString(36).slice(-5)}`;

interface Task { id: string; status: string; error: string | null; result: unknown }
export interface ExecResult { exit_code: number; stdout: string; stderr: string }

function isExecResult(v: unknown): v is ExecResult {
  return !!v && typeof v === "object" && "exit_code" in v && typeof v.exit_code === "number"
    && "stdout" in v && typeof v.stdout === "string";
}

/** Thin API client used for test setup and teardown (the UI under test is driven through the page). */
export class Orb {
  constructor(private req: APIRequestContext) {}

  private headers = { Authorization: `Bearer ${TOKEN}` };

  async get<T>(path: string): Promise<T> {
    const r = await this.req.get(`/api/v1${path}`, { headers: this.headers });
    expect(r.ok(), `GET ${path}: ${await r.text()}`).toBeTruthy();
    return (await r.json()) as T;
  }

  async task(method: "POST" | "DELETE", path: string, data?: unknown): Promise<Task> {
    const r = method === "POST"
      ? await this.req.post(`/api/v1${path}`, { headers: this.headers, data: data ?? {} })
      : await this.req.delete(`/api/v1${path}`, { headers: this.headers });
    expect(r.status(), `${method} ${path}: ${await r.text()}`).toBe(202);
    const { task } = (await r.json()) as { task: Task };
    for (let i = 0; i < 240; i++) {
      const t = await this.get<Task>(`/tasks/${task.id}`);
      if (t.status !== "running") return t;
      await new Promise((res) => setTimeout(res, 500));
    }
    throw new Error(`task ${task.id} did not finish`);
  }

  async remove(name: string) {
    const r = await this.req.get(`/api/v1/instances/${name}`, { headers: this.headers });
    if (r.status() === 404) return;
    await this.task("DELETE", `/instances/${name}`);
  }

  /** Run a shell command in a guest through the API. */
  async exec(name: string, command: string): Promise<ExecResult> {
    const r = await this.req.post(`/api/v1/instances/${name}/exec`, { headers: this.headers, data: { command } });
    expect(r.ok(), `exec in ${name}: ${await r.text()}`).toBeTruthy();
    const body: unknown = await r.json();
    if (!isExecResult(body)) throw new Error(`unexpected exec response: ${JSON.stringify(body)}`);
    return body;
  }

  async post(path: string, data: unknown) {
    const r = await this.req.post(`/api/v1${path}`, { headers: this.headers, data });
    expect(r.ok(), `POST ${path}: ${await r.text()}`).toBeTruthy();
  }

  async delete(path: string) {
    await this.req.delete(`/api/v1${path}`, { headers: this.headers });
  }
}

export async function connect(page: Page) {
  await page.goto("/");
  await page.getByTestId("token-input").fill(TOKEN);
  await page.getByTestId("connect").click();
  await expect(page.getByTestId("live-status")).toHaveText("live");
}

export const test = base.extend<{ orb: Orb; connected: Page }>({
  orb: async ({ request }, use) => use(new Orb(request)),
  connected: async ({ page }, use) => {
    await connect(page);
    await use(page);
  },
});

export { expect };

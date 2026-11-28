// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

// Live state shared by every view: server events (SSE), tasks, metrics, toasts, inventory ticks.
import { api, apiUrl, get, post, type Accepted } from "./api";
import type { HostPoint, MetricsHistory, ServerEvent, Task, VmPoint } from "./types";

const MAX_POINTS = 300;

export interface Toast { id: number; kind: "info" | "success" | "error"; text: string }

class Live {
  connected = $state(false);
  tasks = $state<Task[]>([]);
  host = $state<HostPoint[]>([]);
  vms = $state<Record<string, VmPoint[]>>({});
  /** Bumped on every inventory change; views re-fetch when it moves. */
  tick = $state(0);
  toasts = $state<Toast[]>([]);
  private es: EventSource | null = null;
  private toastSeq = 0;
  private waiters = new Map<string, (t: Task) => void>();

  async start() {
    this.stop();
    try {
      const m = await get<MetricsHistory>("/metrics");
      this.host = m.host;
      this.vms = m.vms;
      this.tasks = await get<Task[]>("/tasks");
    } catch {
      // the connection screen reports reachability; events will retry below
    }
    const es = new EventSource(apiUrl("/events", undefined, true));
    this.es = es;
    es.onopen = () => (this.connected = true);
    es.onerror = () => (this.connected = false);
    es.addEventListener("task", (e) => this.onTask(JSON.parse((e as MessageEvent).data) as ServerEvent<Task>));
    es.addEventListener("inventory", () => this.tick++);
    es.addEventListener("metrics", (e) => {
      const msg = JSON.parse((e as MessageEvent).data) as ServerEvent<{ host: HostPoint; vms: Record<string, VmPoint> }>;
      this.host = [...this.host.slice(-MAX_POINTS + 1), msg.data.host];
      const next: Record<string, VmPoint[]> = {};
      for (const [id, p] of Object.entries(msg.data.vms)) next[id] = [...(this.vms[id] ?? []).slice(-MAX_POINTS + 1), p];
      this.vms = next;
    });
  }

  stop() {
    this.es?.close();
    this.es = null;
    this.connected = false;
  }

  private onTask(msg: ServerEvent<Task>) {
    const t = msg.data;
    const i = this.tasks.findIndex((x) => x.id === t.id);
    this.tasks = i >= 0 ? this.tasks.map((x) => (x.id === t.id ? t : x)) : [t, ...this.tasks].slice(0, 200);
    if (t.status !== "running") {
      this.waiters.get(t.id)?.(t);
      this.waiters.delete(t.id);
    }
  }

  /** POST a task-backed endpoint and resolve when the task finishes. Throws on failure. */
  async run(path: string, body?: unknown, label?: string): Promise<Task> {
    const { task } = await post<Accepted>(path, body);
    return this.watch(task, label);
  }

  async runDelete(path: string, label?: string): Promise<Task> {
    const { task } = await api<Accepted>("DELETE", path);
    return this.watch(task, label);
  }

  watch(task: Task, label?: string): Promise<Task> {
    if (label) this.toast("info", `${label}…`);
    const { promise, resolve, reject } = Promise.withResolvers<Task>();
    const done = (t: Task) => {
      if (t.status === "success") {
        if (label) this.toast("success", `${label}: done`);
        resolve(t);
      } else {
        this.toast("error", `${label ?? t.op}: ${t.error}`);
        reject(new Error(t.error ?? "task failed"));
      }
    };
    const known = this.tasks.find((x) => x.id === task.id);
    if (known && known.status !== "running") {
      done(known);
      return promise;
    }
    this.waiters.set(task.id, done);
    // Poll as a fallback in case the SSE stream is down.
    const poll = setInterval(async () => {
      if (!this.waiters.has(task.id)) return clearInterval(poll);
      try {
        const t = await get<Task>(`/tasks/${task.id}`);
        if (t.status !== "running" && this.waiters.has(task.id)) {
          this.waiters.delete(task.id);
          clearInterval(poll);
          done(t);
        }
      } catch {
        // keep waiting
      }
    }, 3000);
    return promise;
  }

  toast(kind: Toast["kind"], text: string) {
    const id = ++this.toastSeq;
    this.toasts = [...this.toasts, { id, kind, text }];
    setTimeout(() => (this.toasts = this.toasts.filter((t) => t.id !== id)), kind === "error" ? 9000 : 4000);
  }

  get running() {
    return this.tasks.filter((t) => t.status === "running");
  }
}

export const live = new Live();

/** Run an async action, reporting errors as toasts. Returns undefined on failure. */
export async function attempt<T>(fn: () => Promise<T>, success?: string): Promise<T | undefined> {
  try {
    const out = await fn();
    if (success) live.toast("success", success);
    return out;
  } catch (e) {
    live.toast("error", (e as Error).message);
    return undefined;
  }
}

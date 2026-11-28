// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

// Connection to an orb endpoint (host:port + token) and a typed fetch wrapper.
import type { HostInfo, Task } from "./types";

/** Response of every task-backed endpoint (HTTP 202). */
export interface Accepted { task: Task }

export interface Connection {
  name: string;
  url: string; // e.g. http://127.0.0.1:8740 ; empty string = same origin as the UI
  token: string;
}

const STORE = "orb.connections";
const ACTIVE = "orb.active";

export function savedConnections(): Connection[] {
  try {
    return JSON.parse(localStorage.getItem(STORE) || "[]");
  } catch {
    return [];
  }
}

export function saveConnections(list: Connection[]) {
  localStorage.setItem(STORE, JSON.stringify(list));
}

export function activeConnection(): Connection | null {
  const name = localStorage.getItem(ACTIVE);
  return savedConnections().find((c) => c.name === name) ?? null;
}

export function setActive(name: string | null) {
  if (name) localStorage.setItem(ACTIVE, name);
  else localStorage.removeItem(ACTIVE);
}

export function normalizeUrl(input: string): string {
  let u = input.trim().replace(/\/+$/, "");
  if (!u) return "";
  if (!/^https?:\/\//.test(u)) u = `http://${u}`;
  return u;
}

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

let conn: Connection | null = activeConnection();

export function useConnection(c: Connection | null) {
  conn = c;
}

export function currentConnection() {
  return conn;
}

export function apiUrl(path: string, query?: Record<string, string | number | undefined>, withToken = false): string {
  const base = conn?.url ?? "";
  const u = new URL(`${base}/api/v1${path}`, location.href);
  for (const [k, v] of Object.entries(query ?? {})) if (v !== undefined && v !== "") u.searchParams.set(k, String(v));
  if (withToken && conn) u.searchParams.set("token", conn.token);
  return u.toString();
}

export function wsUrl(path: string, query?: Record<string, string | number>): string {
  return apiUrl(path, query, true).replace(/^http/, "ws");
}

type Query = Record<string, string | number | undefined>;

function errorOf(data: unknown): string | undefined {
  if (data && typeof data === "object" && "error" in data && typeof data.error === "string") return data.error;
  return undefined;
}

// The orb server is the only producer of these payloads; callers name the shape they expect.
export async function api<T>(method: string, path: string, body?: unknown,
  query?: Record<string, string | number | undefined>): Promise<T> {
  const init: RequestInit = { method, headers: { Authorization: `Bearer ${conn?.token ?? ""}` } };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) {
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(apiUrl(path, query), init);
  } catch (e) {
    throw new ApiError(`cannot reach ${conn?.url || location.origin}: ${(e as Error).message}`, 0);
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) throw new ApiError(errorOf(data) ?? `${res.status} ${res.statusText}`, res.status);
  return data as T;
}

export const get = <T = unknown>(p: string, q?: Query) => api<T>("GET", p, undefined, q);
export const post = <T = unknown>(p: string, b?: unknown, q?: Query) => api<T>("POST", p, b ?? {}, q);
export const patch = <T = unknown>(p: string, b?: unknown) => api<T>("PATCH", p, b ?? {});
export const del = <T = unknown>(p: string, q?: Query) => api<T>("DELETE", p, undefined, q);

/** Test an endpoint without making it active. */
export async function probe(url: string, token: string): Promise<HostInfo> {
  const ping: unknown = await fetch(`${url}/api/v1/ping`).then((r) => r.json()).catch(() => null);
  const ok = !!ping && typeof ping === "object" && "service" in ping && ping.service === "orb";
  if (!ok) throw new ApiError(`no orb server at ${url || location.origin}`, 0);
  const res = await fetch(`${url}/api/v1/info`, { headers: { Authorization: `Bearer ${token}` } });
  if (res.status === 401) throw new ApiError("token rejected", 401);
  if (!res.ok) throw new ApiError(`server answered ${res.status}`, res.status);
  return (await res.json()) as HostInfo;
}

export const enc = encodeURIComponent;

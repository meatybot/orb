// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

export function bytes(n: number | null | undefined, digits = 1): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  let v = Math.abs(n);
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${(n < 0 ? -v : v).toFixed(i === 0 ? 0 : digits).replace(/\.0+$/, "")} ${units[i]}`;
}

export function rate(n: number | null | undefined): string {
  return n === null || n === undefined ? "–" : `${bytes(n)}/s`;
}

export function pct(n: number | null | undefined): string {
  return n === null || n === undefined ? "–" : `${n.toFixed(n < 10 ? 1 : 0)}%`;
}

export function ago(input: string | number | null | undefined): string {
  if (!input) return "–";
  const t = typeof input === "number" ? input * 1000 : Date.parse(input.replace(/([+-]\d{2})(\d{2})$/, "$1:$2"));
  if (Number.isNaN(t)) return String(input);
  const s = Math.round((Date.now() - t) / 1000);
  if (s < 0) return "just now";
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export function datetime(input: string | number | null | undefined): string {
  if (!input) return "–";
  const t = typeof input === "number" ? new Date(input * 1000) : new Date(input.replace(/([+-]\d{2})(\d{2})$/, "$1:$2"));
  return Number.isNaN(t.getTime()) ? String(input) : t.toLocaleString();
}

export function duration(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}

export function shortId(id: string, n = 8) {
  return id?.length > n ? id.slice(0, n) : id;
}

// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

// Minimal hash router: #/instances/foo?tab=terminal -> { path: ["instances","foo"], query: {tab:"terminal"} }

function parse() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [p, q] = raw.split("?");
  return {
    path: p ? p.split("/").map(decodeURIComponent) : [],
    query: Object.fromEntries(new URLSearchParams(q ?? "")),
  };
}

class Router {
  path = $state<string[]>(parse().path);
  query = $state<Record<string, string>>(parse().query);

  constructor() {
    addEventListener("hashchange", () => {
      const r = parse();
      this.path = r.path;
      this.query = r.query;
    });
  }

  get section() {
    return this.path[0] ?? "dashboard";
  }
}

export const router = new Router();

export function href(...parts: (string | undefined)[]): string {
  return "#/" + parts.filter((p) => p !== undefined).map((p) => encodeURIComponent(p as string)).join("/");
}

export function go(...parts: string[]) {
  location.hash = href(...parts);
}

export function setQuery(q: Record<string, string>) {
  const base = location.hash.split("?")[0] || "#/";
  const qs = new URLSearchParams(q).toString();
  location.hash = qs ? `${base}?${qs}` : base;
}

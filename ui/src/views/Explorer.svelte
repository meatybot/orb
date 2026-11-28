<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { api, ApiError, apiUrl, currentConnection, get } from "../lib/api";
  import { resource } from "../lib/resource.svelte";
  import type { RouteSpec } from "../lib/types";

  const schema = resource(() => get<RouteSpec[]>("/schema"));
  let filter = $state("");
  let pick = $state<RouteSpec | null>(null);
  let params = $state<Record<string, string>>({});
  let query = $state<Record<string, string>>({});
  let body = $state("{}");
  let result = $state<{ status: number; ms: number; text: string } | null>(null);
  let busy = $state(false);

  const groups = $derived.by(() => {
    const g: Record<string, RouteSpec[]> = {};
    const q = filter.toLowerCase();
    for (const r of schema.data ?? []) {
      if (q && !`${r.method} ${r.path} ${r.summary}`.toLowerCase().includes(q)) continue;
      (g[r.group] ??= []).push(r);
    }
    return g;
  });

  const pathParams = $derived(pick ? [...pick.path.matchAll(/\{(\w+)(?::[^}]+)?\}/g)].map((m) => m[1]) : []);

  function select(r: RouteSpec) {
    pick = r;
    params = {};
    query = {};
    result = null;
    const example: Record<string, unknown> = {};
    for (const [k, p] of Object.entries(r.body)) if (p.required) example[k] = p.type === "integer" ? 0 : p.type === "boolean" ? false : "";
    body = JSON.stringify(example, null, 2);
  }

  function resolvedPath() {
    if (!pick) return "";
    return pick.path.replace(/^\/api\/v1/, "").replace(/\{(\w+)(?::[^}]+)?\}/g, (_m, k: string) =>
      k === "ref" ? (params[k] ?? "") : encodeURIComponent(params[k] ?? ""));
  }

  async function send() {
    if (!pick) return;
    busy = true;
    const started = performance.now();
    try {
      let payload: unknown;
      if (pick.method !== "GET" && pick.method !== "DELETE") payload = body.trim() ? JSON.parse(body) : {};
      const out = await api<unknown>(pick.method, resolvedPath(), payload, query);
      result = { status: 200, ms: Math.round(performance.now() - started), text: JSON.stringify(out, null, 2) };
    } catch (e) {
      result = { status: e instanceof ApiError ? e.status : 0, ms: Math.round(performance.now() - started), text: (e as Error).message };
    } finally {
      busy = false;
    }
  }

  const curl = $derived.by(() => {
    if (!pick) return "";
    const url = apiUrl(resolvedPath(), query);
    const parts = [`curl -s -X ${pick.method}`, `-H 'Authorization: Bearer $ORB_TOKEN'`];
    if (pick.method !== "GET" && pick.method !== "DELETE") parts.push(`-H 'Content-Type: application/json'`, `-d '${body.replace(/\s+/g, " ")}'`);
    parts.push(`'${url}'`);
    return parts.join(" \\\n  ");
  });

  const methodColor: Record<string, string> = { GET: "var(--info)", POST: "var(--success)", PATCH: "var(--warning)", DELETE: "var(--error)" };
</script>

<div class="page-head"><h1>API explorer</h1><span class="muted">Every endpoint of {currentConnection()?.url || location.origin}, callable from here.</span></div>

<div class="grid" style="grid-template-columns:minmax(280px,380px) 1fr">
  <div class="card" style="max-height:78vh;overflow:auto">
    <header><input type="search" bind:value={filter} placeholder="Search endpoints" aria-label="Search endpoints" class="grow" data-testid="api-search" /></header>
    {#each Object.entries(groups) as [g, routes] (g)}
      <div class="body" style="padding:8px 12px 4px"><h3 class="muted small" style="text-transform:uppercase">{g}</h3></div>
      {#each routes as r (r.method + r.path)}
        <button class="btn ghost" style="width:100%;justify-content:flex-start;height:auto;padding:6px 12px;border-radius:0;flex-direction:column;align-items:flex-start;gap:0;white-space:normal;text-align:left"
          class:selected={pick === r} onclick={() => select(r)} data-endpoint="{r.method} {r.path}">
          <span><strong class="mono" style="color:{methodColor[r.method]}">{r.method}</strong> <span class="mono small">{r.path.replace("/api/v1", "")}</span></span>
          <span class="muted small" style="font-weight:400">{r.summary}{r.task ? " · task" : ""}{r.kind !== "json" ? ` · ${r.kind}` : ""}</span>
        </button>
      {/each}
    {/each}
  </div>

  <div class="stack">
    {#if pick}
      <div class="card">
        <header><strong class="mono" style="color:{methodColor[pick.method]}">{pick.method}</strong><span class="mono">{pick.path}</span></header>
        <div class="body stack">
          <p style="margin:0">{pick.summary}</p>
          {#if pick.task}<p class="muted small" style="margin:0">Returns <code>202 {"{task}"}</code>. Follow it on the Tasks page or <code>GET /tasks/&lt;id&gt;</code>.</p>{/if}
          {#if pick.kind === "websocket" || pick.kind === "sse"}
            <p class="muted" style="margin:0">Streaming endpoint ({pick.kind}); pass the token as <code>?token=</code>. The instance pages use it.</p>
          {/if}
          {#if pathParams.length}
            <div class="form-grid">
              {#each pathParams as p (p)}<label class="field">{p}<input bind:value={params[p]} aria-label="path {p}" data-testid="param-{p}" /></label>{/each}
            </div>
          {/if}
          {#if Object.keys(pick.query).length}
            <div class="form-grid">
              {#each Object.entries(pick.query) as [k, p] (k)}
                <label class="field">?{k}{p.required ? " *" : ""}<input bind:value={query[k]} aria-label="query {k}" /><span class="hint">{p.description}</span></label>
              {/each}
            </div>
          {/if}
          {#if pick.method !== "GET" && pick.method !== "DELETE"}
            <label class="field">JSON body
              <textarea rows="8" bind:value={body} aria-label="Request body" data-testid="api-body"></textarea>
            </label>
            {#if Object.keys(pick.body).length}
              <table class="data small"><tbody>
                {#each Object.entries(pick.body) as [k, p] (k)}
                  <tr><td class="mono">{k}{p.required ? " *" : ""}</td><td class="muted">{p.type}</td><td>{p.description}</td></tr>
                {/each}
              </tbody></table>
            {/if}
          {/if}
          {#if pick.kind === "json"}
            <div class="row"><button class="btn primary" onclick={send} disabled={busy} data-testid="api-send">{#if busy}<span class="spinner"></span>{/if}Send</button>
              {#if result}<span class="badge {result.status >= 200 && result.status < 300 ? 'running' : 'error'}" data-testid="api-status">{result.status || "error"}</span><span class="muted small">{result.ms} ms</span>{/if}</div>
          {/if}
        </div>
      </div>
      {#if result}<pre class="logpane" style="height:auto;max-height:50vh" data-testid="api-result">{result.text}</pre>{/if}
      <div class="card"><header><h3>curl</h3></header><div class="body"><pre class="mono small">{curl}</pre></div></div>
    {:else}
      <div class="card body empty">Pick an endpoint on the left.</div>
    {/if}
  </div>
</div>

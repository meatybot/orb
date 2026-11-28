<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { normalizeUrl, probe, savedConnections, saveConnections, type Connection } from "../lib/api";

  let { onconnect }: { onconnect: (c: Connection) => void } = $props();

  const params = new URLSearchParams(location.search);
  let saved = $state(savedConnections());
  let name = $state(params.get("name") ?? "local");
  let url = $state(params.get("endpoint") ?? (location.port === "5173" ? "" : `${location.protocol}//${location.host}`));
  let token = $state(params.get("token") ?? "");
  let error = $state<string | null>(null);
  let busy = $state(false);

  async function connect(c?: Connection) {
    error = null;
    busy = true;
    const target = c ?? { name: name.trim() || "orb", url: normalizeUrl(url), token: token.trim() };
    try {
      await probe(target.url, target.token);
      saved = [...savedConnections().filter((x) => x.name !== target.name), target];
      saveConnections(saved);
      history.replaceState(null, "", location.pathname + location.hash);
      onconnect(target);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  function forget(n: string) {
    saved = saved.filter((x) => x.name !== n);
    saveConnections(saved);
  }

  if (params.get("token")) connect();
</script>

<div style="min-height:100%;display:grid;place-items:center;padding:24px">
  <div class="card" style="width:min(460px,100%)">
    <header>
      <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="13" fill="var(--accent)" /><circle cx="12" cy="12" r="4" fill="#fff" opacity=".7" /></svg>
      <h1>Connect to orb</h1>
    </header>
    <form class="body stack" onsubmit={(e) => { e.preventDefault(); connect(); }}>
      <label class="field">Endpoint
        <input bind:value={url} placeholder="http://host:8740" aria-label="Endpoint" data-testid="endpoint-input" />
        <span class="hint">Host and port of an <code>orb serve</code> instance. Leave empty for this origin.</span>
      </label>
      <label class="field">Token
        <input type="password" bind:value={token} autocomplete="off" aria-label="Token" data-testid="token-input" />
        <span class="hint">Run <code>orb serve --print-token</code> on the host.</span>
      </label>
      <label class="field">Name
        <input bind:value={name} aria-label="Connection name" />
      </label>
      {#if error}<div class="toast error" role="alert" data-testid="connect-error">{error}</div>{/if}
      <button class="btn primary" type="submit" disabled={busy} data-testid="connect">
        {#if busy}<span class="spinner"></span>{/if}Connect
      </button>
    </form>
    {#if saved.length}
      <div class="body" style="border-top:1px solid var(--border)">
        <h3 style="margin-bottom:8px">Saved endpoints</h3>
        <div class="stack" style="gap:6px">
          {#each saved as c (c.name)}
            <div class="row">
              <button class="btn sm grow" style="justify-content:flex-start" onclick={() => connect(c)}>
                <strong>{c.name}</strong><span class="muted">{c.url || "this origin"}</span>
              </button>
              <button class="btn sm ghost" aria-label="Forget {c.name}" onclick={() => forget(c.name)}>✕</button>
            </div>
          {/each}
        </div>
      </div>
    {/if}
  </div>
</div>

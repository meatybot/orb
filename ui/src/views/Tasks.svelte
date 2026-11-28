<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { datetime } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import Badge from "../components/Badge.svelte";

  let open = $state<string | null>(null);
  let status = $state("all");
  const rows = $derived(live.tasks.filter((t) => status === "all" || t.status === status));
</script>

<div class="page-head"><h1>Tasks</h1><span class="muted">Long-running operations, live from the server event stream.</span></div>

<div class="card">
  <header class="row"><select bind:value={status} aria-label="Status filter">
    <option value="all">All</option><option value="running">Running</option><option value="success">Succeeded</option><option value="failure">Failed</option>
  </select></header>
  <div class="body flush">
    <table class="data" data-testid="tasks-table">
      <thead><tr><th>Operation</th><th>Target</th><th>Status</th><th>Started</th><th class="num">Duration</th><th>Last message</th></tr></thead>
      <tbody>
        {#each rows as t (t.id)}
          <tr onclick={() => (open = open === t.id ? null : t.id)} style="cursor:pointer" data-task={t.op}>
            <td class="mono">{t.op}</td><td>{t.target}</td>
            <td><Badge state={t.status === "running" ? "busy" : t.status} label={t.status} /></td>
            <td class="small">{datetime(t.created)}</td>
            <td class="num">{t.finished ? `${(t.finished - t.created).toFixed(1)}s` : "…"}</td>
            <td class="small muted">{t.error ?? t.log.at(-1)?.message ?? ""}</td>
          </tr>
          {#if open === t.id}
            <tr><td colspan="6">
              <pre class="logpane" style="height:auto;max-height:300px">{[...t.log.map((l) => `${new Date(l.time * 1000).toLocaleTimeString()}  ${l.message}`),
                t.error ? `ERROR: ${t.error}` : "", t.result ? `result: ${JSON.stringify(t.result, null, 2)}` : ""].filter(Boolean).join("\n")}</pre>
            </td></tr>
          {/if}
        {:else}<tr><td colspan="6" class="empty">No tasks yet.</td></tr>{/each}
      </tbody>
    </table>
  </div>
</div>

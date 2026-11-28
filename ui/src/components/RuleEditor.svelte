<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import type { FwCounter, FwRule } from "../lib/types";

  // Editable rule table shared by the per-instance Firewall tab and the firewall groups editor.
  let { rules = $bindable<FwRule[]>([]), counters = {}, source = "instance", readonly = false, testid }: {
    rules?: FwRule[]; counters?: Record<string, FwCounter>; source?: string; readonly?: boolean; testid?: string;
  } = $props();

  function blank(direction: "in" | "out"): FwRule {
    return { id: crypto.randomUUID().slice(0, 8), direction, action: "accept", protocol: "tcp", ports: "",
      remote: "", comment: "", enabled: true };
  }

  function move(i: number, d: number) {
    const j = i + d;
    if (j < 0 || j >= rules.length) return;
    const next = [...rules];
    [next[i], next[j]] = [next[j], next[i]];
    rules = next;
  }

  const hits = (r: FwRule) => counters[`${source}:${r.id}`];
</script>

<div class="table-wrap">
  <table class="data rules" data-testid={testid}>
    <thead>
      <tr>
        <th style="width:44px"><span class="sr-only">Enabled</span></th>
        <th style="width:110px">Direction</th><th style="width:110px">Action</th><th style="width:100px">Protocol</th>
        <th>Ports</th><th>Remote address</th><th>Comment</th>
        {#if Object.keys(counters).length}<th class="num">Hits</th>{/if}
        {#if !readonly}<th><span class="sr-only">Order</span></th>{/if}
      </tr>
    </thead>
    <tbody>
      {#each rules as r, i (r.id)}
        <tr class:disabled={!r.enabled} data-rule={i}>
          <td><input type="checkbox" bind:checked={r.enabled} disabled={readonly} aria-label="Rule {i + 1} enabled" /></td>
          <td><select bind:value={r.direction} disabled={readonly} aria-label="Rule {i + 1} direction">
            <option value="in">Inbound</option><option value="out">Outbound</option></select></td>
          <td><select bind:value={r.action} disabled={readonly} aria-label="Rule {i + 1} action" class="act-{r.action}">
            <option value="accept">Allow</option><option value="drop">Drop</option><option value="reject">Reject</option></select></td>
          <td><select bind:value={r.protocol} disabled={readonly} aria-label="Rule {i + 1} protocol"
            onchange={() => { if (r.protocol !== "tcp" && r.protocol !== "udp") r.ports = ""; }}>
            <option value="tcp">TCP</option><option value="udp">UDP</option><option value="icmp">ICMP</option><option value="any">Any</option></select></td>
          <td><input bind:value={r.ports} disabled={readonly || (r.protocol !== "tcp" && r.protocol !== "udp")}
            placeholder={r.protocol === "tcp" || r.protocol === "udp" ? "all, or 22 / 80,443 / 8000-8100" : "–"}
            aria-label="Rule {i + 1} ports" class="mono" style="width:100%" /></td>
          <td><input bind:value={r.remote} disabled={readonly} placeholder="anywhere, or 10.0.0.0/8"
            aria-label="Rule {i + 1} remote" class="mono" style="width:100%" /></td>
          <td><input bind:value={r.comment} disabled={readonly} aria-label="Rule {i + 1} comment" style="width:100%" /></td>
          {#if Object.keys(counters).length}<td class="num small">{hits(r)?.packets ?? 0}</td>{/if}
          {#if !readonly}
            <td class="actions">
              <button type="button" class="btn sm ghost icon" onclick={() => move(i, -1)} disabled={i === 0} aria-label="Move rule {i + 1} up">↑</button>
              <button type="button" class="btn sm ghost icon" onclick={() => move(i, 1)} disabled={i === rules.length - 1} aria-label="Move rule {i + 1} down">↓</button>
              <button type="button" class="btn sm ghost icon danger" onclick={() => (rules = rules.filter((_, k) => k !== i))} aria-label="Remove rule {i + 1}">✕</button>
            </td>
          {/if}
        </tr>
      {:else}
        <tr><td colspan="9" class="empty">No rules.</td></tr>
      {/each}
    </tbody>
  </table>
</div>
{#if !readonly}
  <div class="row" style="padding:10px 12px">
    <button type="button" class="btn sm" onclick={() => (rules = [...rules, blank("in")])} data-testid="add-in-rule">+ Inbound rule</button>
    <button type="button" class="btn sm" onclick={() => (rules = [...rules, blank("out")])} data-testid="add-out-rule">+ Outbound rule</button>
    <span class="muted small">Rules match top to bottom; the first match decides. Replies to allowed connections always pass.</span>
  </div>
{/if}

<style>
  .rules td { padding: 6px 8px; }
  .rules select, .rules input:not([type="checkbox"]) { height: 30px; }
  tr.disabled td { opacity: .55; }
  .act-accept { color: var(--success); }
  .act-drop, .act-reject { color: var(--error); }
</style>

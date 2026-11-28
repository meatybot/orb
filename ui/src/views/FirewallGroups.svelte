<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { api, del, enc, get, post } from "../lib/api";
  import { attempt } from "../lib/live.svelte";
  import { href } from "../lib/router.svelte";
  import type { FwGroup, FwRule } from "../lib/types";
  import { confirm } from "../components/Confirm.svelte";
  import Modal from "../components/Modal.svelte";
  import RuleEditor from "../components/RuleEditor.svelte";

  let groups = $state<FwGroup[]>([]);
  let selected = $state<string | null>(null);
  let description = $state("");
  let rules = $state<FwRule[]>([]);
  let createOpen = $state(false), newName = $state(""), newDesc = $state("");
  let saving = $state(false);

  async function load(keep = selected) {
    const out = await attempt(() => get<FwGroup[]>("/firewall/groups"));
    if (!out) return;
    groups = out;
    pick(out.find((g) => g.name === keep)?.name ?? out[0]?.name ?? null);
  }

  function pick(name: string | null) {
    selected = name;
    const g = groups.find((x) => x.name === name);
    description = g?.description ?? "";
    rules = g ? g.rules.map((r) => ({ ...r })) : [];
  }

  $effect(() => {
    load();
  });

  const current = $derived(groups.find((g) => g.name === selected));
  const dirty = $derived(!!current && JSON.stringify({ d: description, r: rules }) !== JSON.stringify({ d: current.description, r: current.rules }));

  async function save() {
    if (!current) return;
    saving = true;
    const ok = await attempt(() => api("PUT", `/firewall/groups/${enc(current.name)}`, { description, rules }),
      `Saved group ${current.name}${current.used_by.length ? `, re-applied to ${current.used_by.length} instance(s)` : ""}`);
    saving = false;
    if (ok) load(current.name);
  }

  async function create() {
    const ok = await attempt(() => post("/firewall/groups", { name: newName, description: newDesc, rules: [] }), `Created group ${newName}`);
    if (ok) {
      createOpen = false;
      await load(newName);
    }
  }

  async function duplicate() {
    if (!current) return;
    const name = `${current.name}-copy`;
    const ok = await attempt(() => post("/firewall/groups", { name, description: current.description,
      rules: current.rules.map(({ id: _id, ...r }) => r) }), `Created group ${name}`);
    if (ok) await load(name);
  }

  async function remove() {
    if (!current) return;
    if (!(await confirm({ title: `Delete group ${current.name}?`, danger: true, action: "Delete",
      body: "The preset is removed. Instances must not use it." }))) return;
    if (await attempt(() => del(`/firewall/groups/${enc(current.name)}`), `Deleted ${current.name}`)) load(null);
  }
</script>

<div class="grid" style="grid-template-columns:minmax(220px,280px) 1fr" data-testid="fw-group-editor">
  <div class="card">
    <header><h2 class="grow">Groups</h2>
      <button class="btn sm primary" onclick={() => { newName = ""; newDesc = ""; createOpen = true; }} data-testid="fw-group-new">+ New</button></header>
    <div class="body flush">
      {#each groups as g (g.name)}
        <button class="grouprow" class:active={g.name === selected} onclick={() => pick(g.name)} data-group={g.name}>
          <span><strong>{g.name}</strong>{#if g.builtin}<span class="tag" style="margin-left:6px">preset</span>{/if}</span>
          <span class="muted small">{g.rules.length} rule{g.rules.length === 1 ? "" : "s"} · {g.used_by.length} instance{g.used_by.length === 1 ? "" : "s"}</span>
        </button>
      {:else}<div class="empty">No groups yet.</div>{/each}
    </div>
  </div>

  {#if current}
    <div class="stack">
      <div class="card">
        <header class="row wrap"><h2 class="grow">{current.name}</h2>
          <button class="btn sm" onclick={duplicate}>Duplicate</button>
          <button class="btn sm danger" disabled={current.used_by.length > 0} onclick={remove}
            title={current.used_by.length ? "In use" : ""}>Delete</button></header>
        <div class="body stack">
          <label class="field">Description <input bind:value={description} aria-label="Group description" /></label>
          <div class="small muted">Used by:
            {#each current.used_by as u (u)}<a href="{href('instances', u)}?tab=firewall">{u}</a> {:else}no instances{/each}</div>
        </div>
      </div>
      <div class="card">
        <header><h2>Rules</h2></header>
        <div class="body flush"><RuleEditor bind:rules source={current.name} testid="fw-group-rules" /></div>
      </div>
      <div class="row" style="justify-content:flex-end">
        <button class="btn" disabled={!dirty || saving} onclick={() => pick(current.name)}>Discard</button>
        <button class="btn primary" disabled={!dirty || saving} onclick={save} data-testid="fw-group-save">
          {#if saving}<span class="spinner"></span>{/if}Save group</button>
      </div>
    </div>
  {:else}
    <div class="card body empty">Select or create a group.</div>
  {/if}
</div>

<Modal bind:open={createOpen} title="New firewall group" submitLabel="Create" onsubmit={create}>
  <label class="field">Name <input bind:value={newName} placeholder="e.g. postgres" aria-label="Group name" data-testid="fw-group-name" /></label>
  <label class="field">Description <input bind:value={newDesc} aria-label="New group description" /></label>
  <span class="muted small">Add rules after creating it. Instances pick groups on their Firewall tab.</span>
</Modal>

<style>
  .grouprow { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; width: 100%; padding: 10px 14px;
    border: 0; border-bottom: 1px solid var(--border); background: none; color: var(--text); font: inherit; text-align: left; cursor: pointer; }
  .grouprow:hover { background: var(--surface-2); }
  .grouprow.active { background: var(--accent-soft); box-shadow: inset 3px 0 0 var(--accent); }
</style>

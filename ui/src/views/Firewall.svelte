<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { api, enc, get } from "../lib/api";
  import { attempt } from "../lib/live.svelte";
  import { href } from "../lib/router.svelte";
  import type { FwAction, FwGroup, FwPolicy, FwRule } from "../lib/types";
  import RuleEditor from "../components/RuleEditor.svelte";

  let { instance }: { instance: string } = $props();

  const path = $derived(`/instances/${enc(instance)}/firewall`);
  let policy = $state<FwPolicy | null>(null);
  let groups = $state<FwGroup[]>([]);
  let error = $state<string | null>(null);
  let saving = $state(false);

  // Draft copy edited in the form; compared against `policy` to show unsaved changes.
  let enabled = $state(false);
  let defaultIn = $state<FwAction>("drop");
  let defaultOut = $state<FwAction>("accept");
  let chosen = $state<string[]>([]);
  let rules = $state<FwRule[]>([]);

  async function load(reset = true) {
    try {
      const [p, g] = await Promise.all([get<FwPolicy>(path), get<FwGroup[]>("/firewall/groups")]);
      policy = p;
      groups = g;
      if (reset) {
        enabled = p.enabled;
        defaultIn = p.default_in;
        defaultOut = p.default_out;
        chosen = [...p.groups];
        rules = p.rules.map((r) => ({ ...r }));
      }
      error = null;
    } catch (e) {
      error = (e as Error).message;
    }
  }

  $effect(() => {
    void path;
    load();
    // Counters move with traffic; refresh them without discarding the draft.
    const id = setInterval(() => load(false), 5000);
    return () => clearInterval(id);
  });

  const dirty = $derived(!!policy && JSON.stringify({ enabled, defaultIn, defaultOut, chosen, rules }) !==
    JSON.stringify({ enabled: policy.enabled, defaultIn: policy.default_in, defaultOut: policy.default_out,
      chosen: policy.groups, rules: policy.rules }));

  async function save() {
    saving = true;
    const out = await attempt(() => api<FwPolicy>("PUT", path, { enabled, default_in: defaultIn, default_out: defaultOut,
      groups: chosen, rules }), "Firewall applied");
    saving = false;
    if (out) await load();
  }

  function toggleGroup(name: string) {
    chosen = chosen.includes(name) ? chosen.filter((g) => g !== name) : [...chosen, name];
  }

  const groupHits = (g: FwGroup) => g.rules.reduce((n, r) => n + (policy?.counters[`${g.name}:${r.id}`]?.packets ?? 0), 0);
  const label = { accept: "Allow", drop: "Drop", reject: "Reject" } as const;
</script>

{#if error}<div class="card body empty">{error}</div>{/if}
{#if policy}
  <div class="stack" data-testid="firewall">
    <div class="card">
      <header class="row wrap">
        <h2 class="grow">Firewall</h2>
        <label class="switch" data-testid="fw-enabled">
          <input type="checkbox" bind:checked={enabled} aria-label="Firewall enabled" />
          <span>{enabled ? "Enabled" : "Disabled"}</span>
        </label>
      </header>
      <div class="body form-grid">
        <label class="field">Inbound default
          <select bind:value={defaultIn} aria-label="Inbound default" data-testid="fw-default-in">
            <option value="drop">Drop</option><option value="reject">Reject</option><option value="accept">Allow</option></select>
          <span class="hint">New connections to the instance that match no rule. {policy.counters["in:default"]?.packets ?? 0} hits.</span>
        </label>
        <label class="field">Outbound default
          <select bind:value={defaultOut} aria-label="Outbound default" data-testid="fw-default-out">
            <option value="accept">Allow</option><option value="drop">Drop</option><option value="reject">Reject</option></select>
          <span class="hint">New connections from the instance that match no rule. {policy.counters["out:default"]?.packets ?? 0} hits.</span>
        </label>
        <div class="muted small" style="align-self:end">
          Enforced on the host with nftables, for traffic from other instances, the host and the internet.
          Traffic between processes inside the guest is not filtered.
        </div>
      </div>
    </div>

    <div class="card">
      <header><h2 class="grow">Groups</h2><a class="btn sm" href="{href('settings')}?section=firewall">Manage groups</a></header>
      <div class="body flush">
        <table class="data" data-testid="fw-groups">
          <tbody>
            {#each groups as g (g.name)}
              <tr data-group={g.name}>
                <td style="width:44px"><input type="checkbox" checked={chosen.includes(g.name)} onchange={() => toggleGroup(g.name)}
                  aria-label="Use group {g.name}" /></td>
                <td><strong>{g.name}</strong><div class="muted small">{g.description}</div></td>
                <td class="small">{#each g.rules as r (r.id)}
                  <span class="tag">{r.direction === "in" ? "↓" : "↑"} {label[r.action]} {r.protocol}{r.ports ? `:${r.ports}` : ""}{r.remote ? ` ${r.remote}` : ""}</span> {/each}</td>
                <td class="num small">{chosen.includes(g.name) ? `${groupHits(g)} hits` : ""}</td>
              </tr>
            {:else}<tr><td class="empty">No groups. Create presets under Settings.</td></tr>{/each}
          </tbody>
        </table>
      </div>
      <div class="body muted small">Groups apply after this instance's own rules, in the order listed here.</div>
    </div>

    <div class="card">
      <header><h2 class="grow">Instance rules</h2></header>
      <div class="body flush"><RuleEditor bind:rules counters={policy.counters} testid="fw-rules" /></div>
    </div>

    <div class="row" style="justify-content:flex-end">
      <span class="grow muted small">{dirty ? "Unsaved changes. Nothing is enforced until you apply." : "The firewall matches what is shown."}</span>
      <button class="btn" disabled={!dirty || saving} onclick={() => load()}>Discard</button>
      <button class="btn primary" disabled={!dirty || saving} onclick={save} data-testid="fw-save">
        {#if saving}<span class="spinner"></span>{/if}Apply</button>
    </div>
    {#if dirty}
      <div class="savebar" role="status">
        <span class="grow">Unsaved firewall changes</span>
        <button class="btn" disabled={saving} onclick={() => load()}>Discard</button>
        <button class="btn primary" disabled={saving} onclick={save}>Apply</button>
      </div>
    {/if}
  </div>
{:else if !error}
  <div class="empty"><span class="spinner"></span> Loading…</div>
{/if}

<style>
  .switch { display: inline-flex; gap: 8px; align-items: center; cursor: pointer; font-weight: 600; }
  .switch input { width: 36px; height: 20px; appearance: none; border-radius: 10px; background: var(--border);
    position: relative; cursor: pointer; transition: background .15s; margin: 0; }
  .switch input::after { content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px;
    border-radius: 50%; background: var(--surface); transition: left .15s; box-shadow: 0 1px 2px rgb(0 0 0 / .25); }
  .switch input:checked { background: var(--success); }
  .switch input:checked::after { left: 18px; }
  /* Floats over the page only while there are unsaved changes, so long rule lists never hide it. */
  .savebar { position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%); z-index: 50; display: flex; gap: 8px;
    align-items: center; padding: 10px 12px 10px 18px; min-width: min(520px, 90vw); background: var(--surface);
    border: 1px solid var(--accent); border-radius: 12px; box-shadow: 0 8px 28px rgb(16 15 15 / .22); }
</style>

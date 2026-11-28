<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { del, enc, get, post } from "../lib/api";
  import { attempt } from "../lib/live.svelte";
  import { resource } from "../lib/resource.svelte";
  import { href } from "../lib/router.svelte";
  import type { Bridge, Network } from "../lib/types";
  import Badge from "../components/Badge.svelte";
  import { confirm } from "../components/Confirm.svelte";
  import Modal from "../components/Modal.svelte";

  const nets = resource(() => get<Network[]>("/networks"));
  const bridges = resource(() => get<Bridge[]>("/bridges"));
  let open = $state(false), nName = $state(""), nSubnet = $state("10.89.0.0/24"), nGw = $state(""), nBridge = $state(""),
    nMtu = $state(1500), nMasq = $state(true);
  let showConf = $state<string | null>(null);

  async function create() {
    if (await attempt(() => post("/networks", { name: nName, subnet: nSubnet, gateway: nGw || undefined,
      bridge: nBridge || undefined, mtu: nMtu, masquerade: nMasq }), `Created network ${nName}`)) open = false;
    nets.load();
  }
  async function remove(n: Network) {
    if (!(await confirm({ title: `Delete network ${n.name}?`, danger: true, action: "Delete", body: `${n.file} is removed from the CNI config directory.` }))) return;
    await attempt(() => del(`/networks/${enc(n.name)}`), `Deleted ${n.name}`);
    nets.load();
  }
</script>

<div class="page-head">
  <h1>Networks</h1>
  <span class="grow"></span>
  <button class="btn primary" onclick={() => { nName = ""; open = true; }} data-testid="network-create">+ Create network</button>
</div>

<div class="card" style="margin-bottom:16px">
  <header><h2 class="grow">CNI networks</h2><span class="muted small">Pick one per instance at launch. Bridge plugin with host-local IPAM.</span></header>
  <div class="body flush">
    <table class="data" data-testid="networks-table">
      <thead><tr><th>Name</th><th>Bridge</th><th>Subnet</th><th>Gateway</th><th>NAT</th><th class="num">MTU</th><th>Instances</th><th></th></tr></thead>
      <tbody>
        {#each nets.data ?? [] as n (n.name)}
          <tr data-row={n.name}><td><strong>{n.name}</strong><div class="muted small mono">{n.file}</div></td><td class="mono">{n.bridge}</td>
            <td class="mono">{n.subnet}</td><td class="mono">{n.gateway}</td><td>{n.masquerade ? "yes" : "no"}</td><td class="num">{n.mtu}</td>
            <td>{#each n.instances as i (i)}<a href={href("instances", i)}>{i}</a> {:else}<span class="muted">–</span>{/each}</td>
            <td class="actions"><button class="btn sm" onclick={() => (showConf = showConf === n.name ? null : n.name)}>Config</button>
              <button class="btn sm danger" disabled={n.instances.length > 0 || !n.file.startsWith("50-orb-")} onclick={() => remove(n)}
                title={n.file.startsWith("50-orb-") ? "" : "Created outside orb"}>Delete</button></td></tr>
          {#if showConf === n.name}<tr><td colspan="8"><pre class="logpane" style="height:auto">{JSON.stringify(n.config, null, 2)}</pre></td></tr>{/if}
        {/each}
      </tbody>
    </table>
  </div>
</div>

<div class="card">
  <header><h2 class="grow">Host bridges</h2><span class="muted small">Usable for bridge mode (TAP on bridge, DHCP from your LAN).</span></header>
  <div class="body flush">
    <table class="data">
      <thead><tr><th>Device</th><th>State</th><th>Addresses</th><th>MAC</th><th class="num">MTU</th></tr></thead>
      <tbody>
        {#each bridges.data ?? [] as b (b.name)}
          <tr><td class="mono">{b.name}</td><td><Badge state={b.state === "UP" ? "running" : "stopped"} label={b.state} /></td>
            <td class="mono small">{b.addresses.join(", ") || "–"}</td><td class="mono small">{b.mac}</td><td class="num">{b.mtu}</td></tr>
        {/each}
      </tbody>
    </table>
  </div>
</div>

<Modal bind:open title="Create network" submitLabel="Create" onsubmit={create}>
  <div class="form-grid">
    <label class="field">Name <input bind:value={nName} aria-label="Network name" data-testid="network-name" /></label>
    <label class="field">Subnet <input bind:value={nSubnet} aria-label="Subnet" data-testid="network-subnet" /></label>
    <label class="field">Gateway <input bind:value={nGw} placeholder="first address" aria-label="Gateway" /></label>
    <label class="field">Bridge device <input bind:value={nBridge} placeholder="orb-<name>" aria-label="Bridge device" /></label>
    <label class="field">MTU <input type="number" bind:value={nMtu} aria-label="MTU" /></label>
  </div>
  <label class="check"><input type="checkbox" bind:checked={nMasq} /> Masquerade (NAT to the host's uplink)</label>
</Modal>

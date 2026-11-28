<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { del, enc, get, post } from "../lib/api";
  import { ago, bytes } from "../lib/format";
  import { attempt } from "../lib/live.svelte";
  import { resource } from "../lib/resource.svelte";
  import { href } from "../lib/router.svelte";
  import type { Column, HostInfo, Share, Volume } from "../lib/types";
  import Badge from "../components/Badge.svelte";
  import { confirm } from "../components/Confirm.svelte";
  import DataTable from "../components/DataTable.svelte";
  import Modal from "../components/Modal.svelte";

  const vols = resource(() => get<Volume[]>("/volumes"));
  const shares = resource(() => get<Share[]>("/shares"), 10000);
  const info = resource(() => get<HostInfo>("/info"));

  let createOpen = $state(false), vName = $state(""), vSize = $state("10G"), vFs = $state("ext4");
  let resizeOpen = $state(false), rName = $state(""), rSize = $state("");
  let cloneOpen = $state(false), cFrom = $state(""), cName = $state("");

  const columns: Column<Volume>[] = [
    { key: "name", label: "Volume", sort: (r) => r.name },
    { key: "size", label: "Size", num: true, sort: (r) => r.size },
    { key: "used", label: "Allocated", num: true, sort: (r) => r.allocated },
    { key: "fs", label: "Filesystem", sort: (r) => r.fstype },
    { key: "attached", label: "Attached to" },
    { key: "modified", label: "Modified", sort: (r) => r.modified },
  ];

  async function create() {
    if (await attempt(() => post("/volumes", { name: vName, size: vSize, fstype: vFs }), `Created volume ${vName}`)) createOpen = false;
    vols.load();
  }
  async function resize() {
    if (await attempt(() => post(`/volumes/${enc(rName)}/resize`, { size: rSize }), `Resized ${rName}`)) resizeOpen = false;
    vols.load();
  }
  async function clone() {
    if (await attempt(() => post(`/volumes/${enc(cFrom)}/clone`, { name: cName }), `Cloned ${cFrom} → ${cName}`)) cloneOpen = false;
    vols.load();
  }
  async function remove(v: Volume) {
    if (!(await confirm({ title: `Delete volume ${v.name}?`, danger: true, action: "Delete", typed: v.name,
      body: "The disk file and all data on it are deleted." }))) return;
    await attempt(() => del(`/volumes/${enc(v.name)}`), `Deleted ${v.name}`);
    vols.load();
  }
  async function detachShare(s: Share) {
    await attempt(() => del(`/instances/${enc(s.vm)}/shares/${enc(s.tag)}`), `Detached ${s.tag}`);
    shares.load();
  }

  const pool = $derived(info.data?.disk.cocoon);
</script>

<div class="page-head">
  <h1>Storage</h1>
  <span class="grow"></span>
  <button class="btn primary" onclick={() => { vName = ""; createOpen = true; }} data-testid="volume-create">+ Create volume</button>
</div>

{#if pool}
  <div class="card stat" style="margin-bottom:16px">
    <div class="row"><div class="grow"><div class="label">Cocoon pool</div><div class="mono">{pool.path}</div></div>
      <div class="value small">{bytes(pool.total - pool.free)} / {bytes(pool.total)}</div></div>
    <div class="meter" style="margin-top:8px"><i style:width="{100 * (1 - pool.free / pool.total)}%"></i></div>
    <div class="sub">Instance disks, snapshots and images live here. Clones share unchanged blocks (reflink).</div>
  </div>
{/if}

<div class="card" style="margin-bottom:16px">
  <header><h2 class="grow">Volumes</h2><span class="muted small">Raw disk files in /var/lib/orb-volumes/disks, hot-attachable to running instances.</span></header>
  <div class="body flush">
    <DataTable rows={vols.data ?? []} {columns} rowKey={(r) => r.name} testid="volumes-table" empty="No volumes.">
      {#snippet cell(r, key)}
        {#if key === "name"}<strong>{r.name}</strong>
        {:else if key === "size"}{bytes(r.size)}
        {:else if key === "used"}{bytes(r.allocated)}
        {:else if key === "fs"}{r.fstype || "raw"}
        {:else if key === "attached"}
          {#each r.attached_to as a (a.vm)}<a href={href("instances", a.vm)}>{a.vm}</a> <span class="muted small">(virtio-{a.name})</span>{:else}<span class="muted">–</span>{/each}
        {:else if key === "modified"}{ago(r.modified)}{/if}
      {/snippet}
      {#snippet actions(r)}
        <button class="btn sm" disabled={r.attached_to.length > 0} onclick={() => { rName = r.name; rSize = ""; resizeOpen = true; }}>Resize</button>
        <button class="btn sm" onclick={() => { cFrom = r.name; cName = `${r.name}-copy`; cloneOpen = true; }}>Clone</button>
        <button class="btn sm danger" disabled={r.attached_to.length > 0} onclick={() => remove(r)}>Delete</button>
      {/snippet}
    </DataTable>
  </div>
</div>

<div class="card">
  <header><h2 class="grow">Host directory shares</h2><span class="muted small">virtiofsd per share. Attach from an instance's Storage tab.</span></header>
  <div class="body flush">
    <table class="data" data-testid="shares-table">
      <thead><tr><th>Instance</th><th>Tag</th><th>Host path</th><th>Guest mount</th><th>Mode</th><th>virtiofsd</th><th></th></tr></thead>
      <tbody>
        {#each shares.data ?? [] as s (s.vm + s.tag)}
          <tr><td><a href={href("instances", s.vm)}>{s.vm}</a></td><td class="mono">{s.tag}</td><td class="mono small">{s.host_path}</td>
            <td class="mono small">{s.mount ?? "–"}</td><td>{s.readonly ? "ro" : "rw"}</td>
            <td><Badge state={s.running ? "running" : "error"} label={s.running ? `pid ${s.pid}` : "down"} /></td>
            <td class="actions"><button class="btn sm danger" onclick={() => detachShare(s)}>Detach</button></td></tr>
        {:else}<tr><td colspan="7" class="empty">No shares.</td></tr>{/each}
      </tbody>
    </table>
  </div>
</div>

<Modal bind:open={createOpen} title="Create volume" submitLabel="Create" onsubmit={create}>
  <div class="form-grid">
    <label class="field">Name <input bind:value={vName} aria-label="Volume name" data-testid="volume-name" /></label>
    <label class="field">Size <input bind:value={vSize} aria-label="Volume size" data-testid="volume-size" /></label>
    <label class="field">Filesystem
      <select bind:value={vFs} aria-label="Volume filesystem"><option value="ext4">ext4</option><option value="xfs">xfs</option><option value="none">none (raw)</option></select></label>
  </div>
  <span class="muted small">Sparse file: only written blocks take space.</span>
</Modal>

<Modal bind:open={resizeOpen} title="Resize {rName}" submitLabel="Resize" onsubmit={resize}>
  <label class="field">New size <input bind:value={rSize} placeholder="20G" aria-label="New size" /></label>
  <span class="muted small">Grows the file and an ext4 filesystem on it. Shrinking is not supported.</span>
</Modal>

<Modal bind:open={cloneOpen} title="Clone {cFrom}" submitLabel="Clone" onsubmit={clone}>
  <label class="field">New volume name <input bind:value={cName} aria-label="Clone name" /></label>
</Modal>

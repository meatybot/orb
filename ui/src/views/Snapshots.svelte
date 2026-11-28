<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { del, enc, get } from "../lib/api";
  import { ago, bytes } from "../lib/format";
  import { attempt, live } from "../lib/live.svelte";
  import { resource } from "../lib/resource.svelte";
  import type { Column, Snapshot, Task } from "../lib/types";
  import { confirm } from "../components/Confirm.svelte";
  import DataTable from "../components/DataTable.svelte";
  import Modal from "../components/Modal.svelte";
  import LaunchDialog from "./LaunchDialog.svelte";

  const list = resource(() => get<Snapshot[]>("/snapshots"));
  let filter = $state("");
  let kind = $state("all");
  let exportOpen = $state(false), exportSnap = $state(""), exportDest = $state(""), exportGzip = $state(true), exportDir = $state(false);
  let importOpen = $state(false), importPath = $state(""), importName = $state("");
  let gcOpen = $state(false), gcSnap = $state(false), gcKeep = $state(""), gcAge = $state(""), gcSize = $state(""), gcDry = $state(true);
  let gcLog = $state<string[] | null>(null);
  let launchOpen = $state(false), preset = $state<{ snapshot?: string }>({});
  let inspectOpen = $state(false), inspectData = $state("");

  const rows = $derived((list.data ?? []).filter((s) => kind === "all" || s.kind === kind));
  const columns: Column<Snapshot>[] = [
    { key: "name", label: "Name", sort: (r) => r.name },
    { key: "kind", label: "Kind", sort: (r) => r.kind },
    { key: "shape", label: "Shape", sort: (r) => r.memory },
    { key: "image", label: "Image", sort: (r) => r.image },
    { key: "created", label: "Created", sort: (r) => r.created_at },
  ];

  async function remove(s: Snapshot) {
    if (!(await confirm({ title: `Delete ${s.name}?`, danger: true, action: "Delete",
      body: s.kind === "template" ? "This is an orb template; deleting it removes it from the template list." : "The snapshot is removed." }))) return;
    await attempt(() => del(`/snapshots/${enc(s.name)}`), `Deleted ${s.name}`);
    list.load();
  }
  async function doExport() {
    exportOpen = false;
    await live.run("/snapshots/export", { snapshot: exportSnap, dest: exportDest, gzip: exportGzip, to_dir: exportDir }, `Export ${exportSnap}`).catch(() => {});
  }
  async function doImport() {
    importOpen = false;
    await live.run("/snapshots/import", { path: importPath, name: importName || undefined }, "Import snapshot").catch(() => {});
    list.load();
  }
  async function doGc() {
    const t: Task | null = await live.run("/gc", { snapshot: gcSnap, keep: gcKeep ? Number(gcKeep) : undefined,
      age: gcAge || undefined, size: gcSize || undefined, dry_run: gcDry }, gcDry ? "GC dry run" : "Garbage collect").catch(() => null);
    gcLog = (t?.result as { log?: string[] } | null)?.log ?? [];
    list.load();
  }
  async function inspect(s: Snapshot) {
    const r = await attempt(() => get(`/snapshots/${enc(s.name)}/inspect`));
    if (r) { inspectData = JSON.stringify(r, null, 2); inspectOpen = true; }
  }
</script>

<div class="page-head">
  <h1>Snapshots</h1>
  <span class="grow"></span>
  <button class="btn" onclick={() => { gcLog = null; gcOpen = true; }} data-testid="gc">Garbage collect</button>
  <button class="btn" onclick={() => (importOpen = true)}>Import</button>
</div>

<div class="card">
  <header class="row">
    <input type="search" bind:value={filter} placeholder="Filter snapshots" aria-label="Filter snapshots" style="width:260px" />
    <select bind:value={kind} aria-label="Kind filter">
      <option value="all">All kinds</option><option value="template">Templates</option><option value="checkpoint">Checkpoints</option>
      <option value="pause">Pause state</option><option value="snapshot">Other</option>
    </select>
  </header>
  <div class="body flush">
    <DataTable {rows} {columns} {filter} rowKey={(r) => r.id} match={(r) => `${r.name} ${r.description}`} testid="snapshots-table">
      {#snippet cell(r, key)}
        {#if key === "name"}<span class="mono">{r.name}</span>
        {:else if key === "kind"}<span class="tag">{r.kind}</span>
        {:else if key === "shape"}<span class="nowrap">{r.cpu} vCPU · {bytes(r.memory, 0)} · {bytes(r.storage, 0)}</span>
        {:else if key === "image"}<span class="small muted">{r.image}</span>
        {:else if key === "created"}{ago(r.created_at)}{/if}
      {/snippet}
      {#snippet actions(r)}
        {#if r.kind !== "pause"}
          <button class="btn sm primary" onclick={() => { preset = { snapshot: r.name }; launchOpen = true; }}>Clone</button>
        {/if}
        <button class="btn sm" onclick={() => { exportSnap = r.name; exportDest = `/var/tmp/${r.name.replaceAll("/", "_")}.tar.gz`; exportOpen = true; }}>Export</button>
        <button class="btn sm" onclick={() => inspect(r)}>Inspect</button>
        <button class="btn sm danger" onclick={() => remove(r)}>Delete</button>
      {/snippet}
    </DataTable>
  </div>
</div>

<Modal bind:open={exportOpen} title="Export {exportSnap}" submitLabel="Export" onsubmit={doExport}>
  <label class="check"><input type="checkbox" bind:checked={exportDir} /> Directory envelope (for <code>vm clone --from-dir</code>, NFS or rsync)</label>
  <label class="field">Destination on the host <input bind:value={exportDest} aria-label="Export destination" /></label>
  {#if !exportDir}<label class="check"><input type="checkbox" bind:checked={exportGzip} /> gzip</label>{/if}
</Modal>

<Modal bind:open={importOpen} title="Import snapshot" submitLabel="Import" onsubmit={doImport}>
  <label class="field">Archive path on the host <input bind:value={importPath} placeholder="/var/tmp/snap.tar.gz" aria-label="Archive path" /></label>
  <label class="field">Name (optional) <input bind:value={importName} placeholder="tpl/name to import as a template" aria-label="Import name" /></label>
</Modal>

<Modal bind:open={gcOpen} title="Garbage collection" submitLabel={gcDry ? "Dry run" : "Collect"} danger={!gcDry} onsubmit={doGc}>
  <p class="muted" style="margin:0">Removes unreferenced blobs and stale VM dirs. Optionally LRU-evicts snapshots.</p>
  <label class="check"><input type="checkbox" bind:checked={gcSnap} /> Evict snapshots</label>
  {#if gcSnap}
    <div class="form-grid">
      <label class="field">Keep newest N <input bind:value={gcKeep} aria-label="Keep" /></label>
      <label class="field">Older than <input bind:value={gcAge} placeholder="720h" aria-label="Age" /></label>
      <label class="field">Until total ≤ <input bind:value={gcSize} placeholder="100GB" aria-label="Size" /></label>
    </div>
    <p class="small" style="margin:0;color:var(--warning)">Bare eviction (no limits) targets <strong>all</strong> snapshots, templates included.</p>
  {/if}
  <label class="check"><input type="checkbox" bind:checked={gcDry} /> Dry run (report only)</label>
  {#if gcLog}<pre class="logpane" style="height:auto;max-height:240px" data-testid="gc-log">{gcLog.join("\n") || "nothing reported"}</pre>{/if}
</Modal>

<Modal bind:open={inspectOpen} title="Snapshot details" wide>
  <pre class="logpane" style="height:auto;max-height:60vh">{inspectData}</pre>
</Modal>

<LaunchDialog bind:open={launchOpen} {preset} />

<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { del, enc, get } from "../lib/api";
  import { ago, bytes, shortId } from "../lib/format";
  import { attempt, live } from "../lib/live.svelte";
  import { resource } from "../lib/resource.svelte";
  import type { Column, Image } from "../lib/types";
  import { confirm } from "../components/Confirm.svelte";
  import DataTable from "../components/DataTable.svelte";
  import Modal from "../components/Modal.svelte";
  import LaunchDialog from "./LaunchDialog.svelte";

  const list = resource(() => get<Image[]>("/images"));
  let filter = $state("");
  let pullOpen = $state(false), pullRef = $state("ghcr.io/cocoonstack/cocoon/ubuntu:24.04"), pullForce = $state(false);
  let importOpen = $state(false), importName = $state(""), importPath = $state("");
  let launchOpen = $state(false), preset = $state<{ image?: string }>({});
  let inspectOpen = $state(false), inspectData = $state("");

  const columns: Column<Image>[] = [
    { key: "name", label: "Image", sort: (r) => r.name },
    { key: "type", label: "Type", sort: (r) => r.type },
    { key: "size", label: "Size", num: true, sort: (r) => r.size },
    { key: "id", label: "Digest" },
    { key: "created", label: "Pulled", sort: (r) => r.created_at },
  ];

  async function pull() {
    pullOpen = false;
    await live.run("/images", { ref: pullRef, force: pullForce }, `Pull ${pullRef}`).catch(() => {});
    list.load();
  }
  async function doImport() {
    importOpen = false;
    await live.run("/images/import", { name: importName, path: importPath }, `Import ${importName}`).catch(() => {});
    list.load();
  }
  async function remove(i: Image) {
    if (!(await confirm({ title: `Delete ${i.name}?`, danger: true, action: "Delete",
      body: "Cocoon refuses while VMs or snapshots still reference the image's blobs." }))) return;
    await attempt(() => del(`/images/${enc(i.name)}`), `Deleted ${i.name}`);
    list.load();
  }
  async function inspect(i: Image) {
    const r = await attempt(() => get(`/images/${enc(i.name)}/inspect`));
    if (r) { inspectData = JSON.stringify(r, null, 2); inspectOpen = true; }
  }
</script>

<div class="page-head">
  <h1>Images</h1>
  <span class="grow"></span>
  <button class="btn" onclick={() => (importOpen = true)}>Import file</button>
  <button class="btn primary" onclick={() => (pullOpen = true)} data-testid="pull">Pull image</button>
</div>

<div class="card">
  <header><input type="search" bind:value={filter} placeholder="Filter images" aria-label="Filter images" style="width:260px" /></header>
  <div class="body flush">
    <DataTable rows={list.data ?? []} {columns} {filter} rowKey={(r) => r.id} match={(r) => r.name} testid="images-table"
      empty="No images. Pull an OCI image or a cloud image URL.">
      {#snippet cell(r, key)}
        {#if key === "name"}<strong>{r.name}</strong>
        {:else if key === "type"}<span class="tag">{r.type}</span>
        {:else if key === "size"}{bytes(r.size)}
        {:else if key === "id"}<span class="mono small" title={r.id}>{shortId(r.id.replace("sha256:", ""), 12)}</span>
        {:else if key === "created"}{ago(r.created_at)}{/if}
      {/snippet}
      {#snippet actions(r)}
        <button class="btn sm primary" onclick={() => { preset = { image: r.name }; launchOpen = true; }}>Launch</button>
        <button class="btn sm" onclick={() => inspect(r)}>Inspect</button>
        <button class="btn sm danger" onclick={() => remove(r)}>Delete</button>
      {/snippet}
    </DataTable>
  </div>
</div>

<Modal bind:open={pullOpen} title="Pull image" submitLabel="Pull" onsubmit={pull}>
  <label class="field">Reference or URL
    <input bind:value={pullRef} aria-label="Image reference" data-testid="pull-ref" />
    <span class="hint">OCI ref (ghcr.io/cocoonstack/cocoon/ubuntu:24.04) or a cloud image URL (qcow2, converted automatically).</span>
  </label>
  <label class="check"><input type="checkbox" bind:checked={pullForce} /> Re-download a cloud image whose URL content changed</label>
</Modal>

<Modal bind:open={importOpen} title="Import image" submitLabel="Import" onsubmit={doImport}>
  <label class="field">Name <input bind:value={importName} aria-label="Image name" /></label>
  <label class="field">Host path <input bind:value={importPath} placeholder="/srv/images/disk.qcow2" aria-label="Host path" />
    <span class="hint">A qcow2 or tar file already on the orb host; detected by magic bytes.</span></label>
</Modal>

<Modal bind:open={inspectOpen} title="Image details" wide>
  <pre class="logpane" style="height:auto;max-height:60vh">{inspectData}</pre>
</Modal>

<LaunchDialog bind:open={launchOpen} {preset} />

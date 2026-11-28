<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { apiUrl, del, enc, get, post } from "../lib/api";
  import { ago, bytes } from "../lib/format";
  import { attempt } from "../lib/live.svelte";
  import type { FileEntry } from "../lib/types";
  import { confirm } from "../components/Confirm.svelte";

  let { instance }: { instance: string } = $props();

  let path = $state("/root");
  let entries = $state<FileEntry[]>([]);
  let error = $state<string | null>(null);
  let loading = $state(false);
  let picker: HTMLInputElement | undefined = $state();
  const base = $derived(`/instances/${enc(instance)}/files`);

  async function load(p = path) {
    loading = true;
    try {
      const r = await get<{ path: string; entries: FileEntry[] }>(base, { path: p });
      path = r.path;
      entries = r.entries;
      error = null;
    } catch (e) {
      error = (e as Error).message;
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    load("/root");
  });

  function join(name: string) {
    return path.endsWith("/") ? path + name : `${path}/${name}`;
  }

  function up() {
    const parts = path.split("/").filter(Boolean);
    parts.pop();
    load("/" + parts.join("/"));
  }

  async function upload() {
    const files = picker?.files;
    if (!files?.length) return;
    const fd = new FormData();
    for (const f of files) fd.append("file", f, f.name);
    await attempt(() => post(`${base}/upload`, fd, { path }), `Uploaded ${files.length} file(s) to ${path}`);
    if (picker) picker.value = "";
    load();
  }

  async function mkdir() {
    const name = prompt("New directory name");
    if (!name) return;
    await attempt(() => post(`${base}/mkdir`, { path: join(name) }));
    load();
  }

  async function remove(e: FileEntry) {
    if (!(await confirm({ title: `Delete ${e.name}?`, danger: true, action: "Delete", body: `${join(e.name)} is removed recursively.` }))) return;
    await attempt(() => del(base, { path: join(e.name) }), `Deleted ${e.name}`);
    load();
  }

  const crumbs = $derived(path.split("/").filter(Boolean));
</script>

<div class="card">
  <header class="row wrap">
    <button class="btn sm" onclick={up} disabled={path === "/"} aria-label="Parent directory">↑</button>
    <form class="row grow" onsubmit={(e) => { e.preventDefault(); load(); }}>
      <input class="grow mono" bind:value={path} aria-label="Path" data-testid="files-path" />
      <button class="btn sm">Go</button>
    </form>
    <button class="btn sm" onclick={mkdir}>New folder</button>
    <label class="btn sm">Upload<input type="file" multiple bind:this={picker} onchange={upload} class="sr-only" data-testid="files-upload" /></label>
    <a class="btn sm" href={apiUrl(`${base}/download`, { path }, true)} download>Download folder</a>
    <button class="btn sm" onclick={() => load()} aria-label="Refresh">⟳</button>
  </header>
  <div class="body small muted" style="padding:6px 16px">
    <a href="#/" onclick={(e) => { e.preventDefault(); load("/"); }}>/</a>
    {#each crumbs as c, idx (idx)}
      <a href="#/" onclick={(e) => { e.preventDefault(); load("/" + crumbs.slice(0, idx + 1).join("/")); }}>{c}</a>/
    {/each}
    {#if loading}<span class="spinner"></span>{/if}
  </div>
  <div class="body flush">
    {#if error}<div class="empty">{error}</div>{:else}
      <table class="data" data-testid="files-table">
        <thead><tr><th>Name</th><th class="num">Size</th><th>Mode</th><th>Owner</th><th>Modified</th><th></th></tr></thead>
        <tbody>
          {#each entries as e (e.name)}
            <tr data-file={e.name}>
              <td>
                {#if e.type === "dir"}<a href="#/" onclick={(ev) => { ev.preventDefault(); load(join(e.name)); }}>📁 {e.name}</a>
                {:else if e.type === "link"}🔗 {e.name} <span class="muted">→ {e.target}</span>
                {:else}📄 {e.name}{/if}
              </td>
              <td class="num">{e.type === "dir" ? "" : bytes(e.size)}</td>
              <td class="mono small">{e.mode}</td><td>{e.owner}</td><td class="small">{ago(e.mtime)}</td>
              <td class="actions">
                <a class="btn sm" href={apiUrl(`${base}/download`, { path: join(e.name) }, true)} download>Download</a>
                <button class="btn sm danger" onclick={() => remove(e)} aria-label="Delete {e.name}">Delete</button>
              </td>
            </tr>
          {:else}<tr><td colspan="6" class="empty">Empty directory.</td></tr>{/each}
        </tbody>
      </table>
    {/if}
  </div>
</div>
<p class="muted small">Files move through cocoon-agent (no network needed). Large uploads are buffered on the server; use <code>orb push</code> for big trees.</p>

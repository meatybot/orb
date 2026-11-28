<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { del, enc, get } from "../lib/api";
  import { ago, bytes } from "../lib/format";
  import { attempt } from "../lib/live.svelte";
  import { resource } from "../lib/resource.svelte";
  import { href } from "../lib/router.svelte";
  import type { Column, Instance, Template } from "../lib/types";
  import { confirm } from "../components/Confirm.svelte";
  import DataTable from "../components/DataTable.svelte";
  import LaunchDialog from "./LaunchDialog.svelte";

  const list = resource(() => get<Template[]>("/templates"));
  const inst = resource(() => get<Instance[]>("/instances"));
  let filter = $state("");
  let launchOpen = $state(false);
  let preset = $state<{ template?: string }>({});

  const usage = $derived.by(() => {
    const m: Record<string, number> = {};
    for (const i of inst.data ?? []) if (i.template) m[i.template] = (m[i.template] ?? 0) + 1;
    return m;
  });

  const columns: Column<Template>[] = [
    { key: "name", label: "Template", sort: (r) => r.name },
    { key: "shape", label: "Shape", sort: (r) => r.memory },
    { key: "from", label: "Built from", sort: (r) => r.from_session ?? "" },
    { key: "used", label: "Instances", num: true, sort: (r) => usage[r.name] ?? 0 },
    { key: "created", label: "Created", sort: (r) => r.created },
  ];

  async function remove(t: Template) {
    if (!(await confirm({ title: `Delete template ${t.name}?`, danger: true, action: "Delete",
      body: "Existing instances keep running; new clones of this template become impossible." }))) return;
    await attempt(() => del(`/templates/${enc(t.name)}`), `Deleted template ${t.name}`);
    list.load();
  }
</script>

<div class="page-head">
  <h1>Templates</h1>
  <span class="muted">Saved running instances. Clones start in about a second with their processes already running.</span>
</div>

<div class="card">
  <header class="row"><input type="search" bind:value={filter} placeholder="Filter templates" aria-label="Filter templates" style="width:260px" />
    <span class="grow"></span><span class="muted small">Create one from any running instance: <em>Save as template</em>.</span></header>
  <div class="body flush">
    <DataTable rows={list.data ?? []} {columns} {filter} rowKey={(r) => r.name} match={(r) => `${r.name} ${r.note}`}
      testid="templates-table" empty="No templates yet. Open a running instance and choose Save as template.">
      {#snippet cell(r, key)}
        {#if key === "name"}<strong>{r.name}</strong>{#if r.note}<div class="muted small">{r.note}</div>{/if}
        {:else if key === "shape"}<span class="nowrap">{r.cpu} vCPU · {bytes(r.memory, 0)} · {bytes(r.storage, 0)}</span>
        {:else if key === "from"}{r.from_session ?? "–"}<div class="muted small">{r.image}</div>
        {:else if key === "used"}{usage[r.name] ?? 0}
        {:else if key === "created"}<span title={r.created}>{ago(r.created)}</span>{/if}
      {/snippet}
      {#snippet actions(r)}
        <button class="btn sm primary" onclick={() => { preset = { template: r.name }; launchOpen = true; }} data-testid="tpl-launch-{r.name}">Launch</button>
        <a class="btn sm" href="{href('instances')}">Instances</a>
        <button class="btn sm danger" onclick={() => remove(r)}>Delete</button>
      {/snippet}
    </DataTable>
  </div>
</div>

<LaunchDialog bind:open={launchOpen} {preset} />

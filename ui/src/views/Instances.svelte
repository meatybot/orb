<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { enc, get } from "../lib/api";
  import { ago, bytes, pct } from "../lib/format";
  import { attempt, live } from "../lib/live.svelte";
  import { resource } from "../lib/resource.svelte";
  import { href, router } from "../lib/router.svelte";
  import type { Column, Instance } from "../lib/types";
  import Badge from "../components/Badge.svelte";
  import { confirm } from "../components/Confirm.svelte";
  import DataTable from "../components/DataTable.svelte";
  import LaunchDialog from "./LaunchDialog.svelte";

  const list = resource(() => get<Instance[]>("/instances"));
  let filter = $state("");
  let stateFilter = $state("all");
  let selected = $state<string[]>([]);
  let launchOpen = $state(router.query.launch !== undefined);

  const rows = $derived((list.data ?? []).filter((i) => stateFilter === "all" || i.state === stateFilter));

  const columns: Column<Instance>[] = [
    { key: "name", label: "Name", sort: (r) => r.name },
    { key: "state", label: "State", sort: (r) => r.state, width: "100px" },
    { key: "ip", label: "IPv4", sort: (r) => r.ip ?? "" },
    { key: "source", label: "Source", sort: (r) => r.template ?? r.image ?? "" },
    { key: "size", label: "Size", sort: (r) => r.memory },
    { key: "cpu", label: "CPU", num: true, sort: (r) => cpuOf(r) },
    { key: "mem", label: "RSS", num: true, sort: (r) => rssOf(r) },
    { key: "owner", label: "Owner", sort: (r) => r.owner ?? "" },
    { key: "created", label: "Created", sort: (r) => r.created ?? "" },
  ];

  function cpuOf(r: Instance) {
    return live.vms[r.id]?.at(-1)?.cpu ?? -1;
  }
  function rssOf(r: Instance) {
    return live.vms[r.id]?.at(-1)?.rss ?? -1;
  }

  async function act(verb: string, names: string[]) {
    if (verb === "delete") {
      const ok = await confirm({ title: `Delete ${names.length} instance(s)?`, danger: true, action: "Delete",
        body: `${names.join(", ")} will be destroyed together with their checkpoints. This cannot be undone.` });
      if (!ok) return;
      await Promise.allSettled(names.map((n) => live.runDelete(`/instances/${enc(n)}`, `Delete ${n}`)));
    } else {
      await Promise.allSettled(names.map((n) => live.run(`/instances/${enc(n)}/${verb}`, {}, `${verb} ${n}`)));
    }
    selected = [];
    list.load();
  }
</script>

<div class="page-head">
  <h1>Instances</h1>
  <span class="muted">{list.data?.length ?? 0} total</span>
  <span class="grow"></span>
  <button class="btn primary" onclick={() => (launchOpen = true)} data-testid="launch">+ Launch instance</button>
</div>

<div class="card">
  <header class="row wrap">
    <input type="search" placeholder="Filter by name, IP, source, owner…" bind:value={filter} style="width:280px"
      aria-label="Filter instances" data-testid="instance-filter" />
    <select bind:value={stateFilter} aria-label="State filter">
      <option value="all">All states</option><option value="running">Running</option><option value="paused">Paused</option>
      <option value="stopped">Stopped</option><option value="error">Error</option>
    </select>
    <span class="grow"></span>
    {#if selected.length}
      <span class="muted">{selected.length} selected</span>
      <div class="btngroup">
        <button class="btn sm" onclick={() => act("start", selected)}>Start</button>
        <button class="btn sm" onclick={() => act("stop", selected)}>Stop</button>
        <button class="btn sm" onclick={() => act("pause", selected)}>Pause</button>
        <button class="btn sm" onclick={() => act("resume", selected)}>Resume</button>
        <button class="btn sm danger" onclick={() => act("delete", selected)}>Delete</button>
      </div>
    {/if}
    <button class="btn sm" onclick={() => list.load()} aria-label="Refresh">⟳</button>
  </header>
  <div class="body flush">
    {#if list.error}<div class="empty">{list.error}</div>{/if}
    <DataTable {rows} {columns} {filter} selectable bind:selected rowKey={(r) => r.name} testid="instances-table"
      match={(r) => `${r.name} ${r.ip} ${r.template} ${r.image} ${r.owner} ${r.note}`}
      empty="No instances. Launch one from a template or an image.">
      {#snippet cell(r, key)}
        {#if key === "name"}
          <a href={href("instances", r.name)} data-testid="instance-link">{r.name}</a>
          {#if r.note}<div class="muted small">{r.note}</div>{/if}
          {#if !r.managed}<span class="tag" title="Created outside orb">cocoon</span>{/if}
        {:else if key === "state"}<Badge state={r.state} />
        {:else if key === "ip"}<span class="mono">{r.ip ?? "–"}</span>
        {:else if key === "source"}
          {#if r.template}<a href={href("templates")}>{r.template}</a>
          {:else if r.forked_from}<span class="muted">fork of</span> <a href={href("instances", r.forked_from)}>{r.forked_from}</a>
          {:else}<span class="muted small">{r.image}</span>{/if}
        {:else if key === "size"}<span class="nowrap">{r.cpu} vCPU · {bytes(r.memory, 0)}</span>
        {:else if key === "cpu"}{r.state === "running" ? pct(live.vms[r.id]?.at(-1)?.cpu) : "–"}
        {:else if key === "mem"}{r.state === "running" ? bytes(live.vms[r.id]?.at(-1)?.rss) : "–"}
        {:else if key === "owner"}{r.owner ?? "–"}
        {:else if key === "created"}<span title={r.created}>{ago(r.created)}</span>
        {/if}
      {/snippet}
      {#snippet actions(r)}
        <div class="btngroup">
          {#if r.state === "running"}
            <button class="btn sm" onclick={() => act("pause", [r.name])} title="Hibernate">Pause</button>
            <button class="btn sm" onclick={() => act("stop", [r.name])}>Stop</button>
          {:else}
            <button class="btn sm" onclick={() => act(r.state === "paused" ? "resume" : "start", [r.name])}>
              {r.state === "paused" ? "Resume" : "Start"}</button>
          {/if}
          <a class="btn sm" href="{href('instances', r.name)}?tab=terminal">Shell</a>
          <button class="btn sm danger" onclick={() => act("delete", [r.name])} aria-label="Delete {r.name}">Delete</button>
        </div>
      {/snippet}
    </DataTable>
  </div>
</div>

<LaunchDialog bind:open={launchOpen} onlaunched={() => list.load()} />

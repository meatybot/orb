<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { activeConnection, setActive, useConnection, type Connection } from "./lib/api";
  import { live } from "./lib/live.svelte";
  import { href, router } from "./lib/router.svelte";
  import Confirm from "./components/Confirm.svelte";
  import Connect from "./views/Connect.svelte";
  import Dashboard from "./views/Dashboard.svelte";
  import Instances from "./views/Instances.svelte";
  import InstanceDetail from "./views/InstanceDetail.svelte";
  import Templates from "./views/Templates.svelte";
  import Images from "./views/Images.svelte";
  import Snapshots from "./views/Snapshots.svelte";
  import Storage from "./views/Storage.svelte";
  import Networks from "./views/Networks.svelte";
  import Devices from "./views/Devices.svelte";
  import Tasks from "./views/Tasks.svelte";
  import Explorer from "./views/Explorer.svelte";
  import Settings from "./views/Settings.svelte";

  let conn = $state<Connection | null>(activeConnection());

  function connected(c: Connection) {
    setActive(c.name);
    useConnection(c);
    conn = c;
  }

  function disconnect() {
    live.stop();
    setActive(null);
    useConnection(null);
    conn = null;
  }

  $effect(() => {
    if (conn) live.start();
    return () => live.stop();
  });

  const nav = [
    { group: "Overview", items: [["dashboard", "Dashboard", "◷"], ["tasks", "Tasks", "☰"]] },
    { group: "Compute", items: [["instances", "Instances", "▣"], ["templates", "Templates", "❖"], ["images", "Images", "◎"],
      ["snapshots", "Snapshots", "◫"]] },
    { group: "Infrastructure", items: [["storage", "Storage", "⛁"], ["networks", "Networks", "⇄"], ["devices", "Devices", "⌁"]] },
    { group: "Admin", items: [["api", "API explorer", "{}"], ["settings", "Settings", "⚙"]] },
  ] as const;

  const busy = $derived(live.running.length);
</script>

{#if !conn}
  <Connect onconnect={connected} />
{:else}
  <div class="shell">
    <header class="topbar">
      <a class="brand" href={href("dashboard")}>
        <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="13" fill="var(--accent)" /><circle cx="12" cy="12" r="4" fill="#fff" opacity=".7" /></svg>
        orb
      </a>
      <span class="muted small" data-testid="endpoint">{conn.name} · {conn.url || location.host}</span>
      <span class="grow"></span>
      {#if busy}
        <a href={href("tasks")} class="badge busy" data-testid="busy-tasks"><span class="spinner"></span> {busy} running</a>
      {/if}
      <span class="badge {live.connected ? 'running' : 'error'}" data-testid="live-status"
        title="Server event stream">{live.connected ? "live" : "offline"}</span>
      <button class="btn sm" onclick={disconnect} data-testid="disconnect">Disconnect</button>
    </header>
    <nav class="sidebar" aria-label="Main">
      {#each nav as g (g.group)}
        <div class="group">{g.group}</div>
        {#each g.items as [key, label, icon] (key)}
          <a href={href(key)} class:active={router.section === key} data-nav={key}>
            <span aria-hidden="true" style="width:18px;text-align:center">{icon}</span>{label}
          </a>
        {/each}
      {/each}
    </nav>
    <main class="main">
      {#key conn.name}
        {#if router.section === "dashboard"}<Dashboard />
        {:else if router.section === "instances" && router.path[1]}<InstanceDetail name={router.path[1]} />
        {:else if router.section === "instances"}<Instances />
        {:else if router.section === "templates"}<Templates />
        {:else if router.section === "images"}<Images />
        {:else if router.section === "snapshots"}<Snapshots />
        {:else if router.section === "storage"}<Storage />
        {:else if router.section === "networks"}<Networks />
        {:else if router.section === "devices"}<Devices />
        {:else if router.section === "tasks"}<Tasks />
        {:else if router.section === "api"}<Explorer />
        {:else if router.section === "settings"}<Settings ondisconnect={disconnect} />
        {:else}<div class="empty">Unknown page. <a href={href("dashboard")}>Go to the dashboard</a>.</div>
        {/if}
      {/key}
    </main>
  </div>
{/if}

<div class="toasts" aria-live="polite">
  {#each live.toasts as t (t.id)}
    <div class="toast {t.kind}" role={t.kind === "error" ? "alert" : "status"}>{t.text}</div>
  {/each}
</div>
<Confirm />

<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { currentConnection, get, savedConnections, saveConnections, type Connection } from "../lib/api";
  import { attempt } from "../lib/live.svelte";
  import { href, router } from "../lib/router.svelte";
  import { applyTheme, themeChoice, type ThemeChoice } from "../lib/theme";
  import Badge from "../components/Badge.svelte";
  import FirewallGroups from "./FirewallGroups.svelte";

  let { ondisconnect }: { ondisconnect: () => void } = $props();

  let conns = $state<Connection[]>(savedConnections());
  let theme = $state<ThemeChoice>(themeChoice());
  let doctor = $state<{ ok: boolean; checks: { level: string; message: string }[] } | null>(null);
  let running = $state(false);
  let showToken = $state(false);
  const cur = currentConnection();
  const section = $derived(router.query.section === "firewall" ? "firewall" : "general");

  $effect(() => {
    applyTheme(theme);
  });

  function forget(name: string) {
    conns = conns.filter((c) => c.name !== name);
    saveConnections(conns);
    if (cur?.name === name) ondisconnect();
  }

  async function runDoctor() {
    running = true;
    doctor = (await attempt(() => get<{ ok: boolean; checks: { level: string; message: string }[] }>("/doctor"))) ?? null;
    running = false;
  }
</script>

<div class="page-head"><h1>Settings</h1></div>

<nav class="tabs" aria-label="Settings sections">
  <a href="{href('settings')}?section=general" class:active={section === "general"} data-tab="general">General</a>
  <a href="{href('settings')}?section=firewall" class:active={section === "firewall"} data-tab="firewall-groups">Firewall groups</a>
</nav>

{#if section === "firewall"}
  <p class="muted" style="margin-top:0">Groups are reusable rule presets. Pick them per instance on its Firewall tab; editing a group
    re-applies it everywhere it is used.</p>
  <FirewallGroups />
{:else}

<div class="grid cols-2">
  <div class="card">
    <header><h2>Endpoints</h2></header>
    <div class="body flush">
      <table class="data"><tbody>
        {#each conns as c (c.name)}
          <tr><td><strong>{c.name}</strong> {#if cur?.name === c.name}<Badge state="running" label="active" />{/if}</td>
            <td class="mono small">{c.url || "this origin"}</td>
            <td class="actions"><button class="btn sm danger" onclick={() => forget(c.name)}>Forget</button></td></tr>
        {/each}
      </tbody></table>
    </div>
    <div class="body stack">
      {#if cur}
        <div class="row"><span class="muted">Token</span><code class="grow">{showToken ? cur.token : "•".repeat(16)}</code>
          <button class="btn sm" onclick={() => (showToken = !showToken)}>{showToken ? "Hide" : "Show"}</button></div>
      {/if}
      <button class="btn" onclick={ondisconnect}>Switch endpoint</button>
      <p class="muted small" style="margin:0">Endpoints and tokens are stored in this browser's localStorage only.</p>
    </div>
  </div>

  <div class="card">
    <header><h2>Appearance</h2></header>
    <div class="body row">
      <label class="check"><input type="radio" bind:group={theme} value="system" /> System</label>
      <label class="check"><input type="radio" bind:group={theme} value="light" /> Light</label>
      <label class="check"><input type="radio" bind:group={theme} value="dark" /> Dark</label>
    </div>
  </div>
</div>

<div class="card" style="margin-top:16px">
  <header><h2 class="grow">Host health (cocoon-check)</h2>
    <button class="btn" onclick={runDoctor} disabled={running} data-testid="doctor">{#if running}<span class="spinner"></span>{/if}Run checks</button></header>
  <div class="body flush">
    {#if doctor}
      <table class="data" data-testid="doctor-table"><tbody>
        {#each doctor.checks as ch, i (i)}
          {#if ch.level === "SECTION"}<tr><th colspan="2">{ch.message}</th></tr>
          {:else}<tr><td style="width:90px"><Badge state={ch.level} /></td><td>{ch.message}</td></tr>{/if}
        {/each}
      </tbody></table>
    {:else}<div class="empty">Checks binaries, firmware, KVM, directories, sysctl, iptables and CNI.</div>{/if}
  </div>
</div>
{/if}

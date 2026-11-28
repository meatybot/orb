<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { get } from "../lib/api";
  import { bytes, duration, pct } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import { resource } from "../lib/resource.svelte";
  import { href } from "../lib/router.svelte";
  import type { HostInfo, Instance, Template } from "../lib/types";
  import Badge from "../components/Badge.svelte";
  import Chart from "../components/Chart.svelte";

  const info = resource(() => get<HostInfo>("/info"), 15000);
  const inst = resource(() => get<Instance[]>("/instances"));
  const tpls = resource(() => get<Template[]>("/templates"));

  const counts = $derived.by(() => {
    const out: Record<string, number> = { running: 0, paused: 0, stopped: 0, other: 0 };
    for (const i of inst.data ?? []) out[i.state in out ? i.state : "other"]++;
    return out;
  });
  const times = $derived(live.host.map((p) => p.t));
  const last = $derived(live.host.at(-1));
  const memPct = $derived(last ? (100 * last.mem_used) / last.mem_total : 0);
  const cocoonDisk = $derived(info.data ? 100 * (1 - info.data.disk.cocoon.free / info.data.disk.cocoon.total) : 0);
  const recent = $derived(live.tasks.slice(0, 6));

  function level(p: number) {
    return p > 90 ? "crit" : p > 75 ? "warn" : "";
  }
</script>

<div class="page-head"><h1>Dashboard</h1>
  {#if info.data}<span class="muted">{info.data.hostname} · {info.data.cpus} CPUs · up {duration(info.data.uptime)}</span>{/if}
</div>

<div class="grid cols-4" style="margin-bottom:16px">
  <a class="card stat" href={href("instances")} data-testid="stat-instances" style="color:inherit;text-decoration:none">
    <div class="label">Instances</div>
    <div class="value">{inst.data?.length ?? "–"}</div>
    <div class="sub">{counts.running} running · {counts.paused} paused · {counts.stopped} stopped</div>
  </a>
  <div class="card stat">
    <div class="label">Host CPU</div>
    <div class="value">{pct(last?.cpu)}</div>
    <div class="meter {level(last?.cpu ?? 0)}"><i style:width="{last?.cpu ?? 0}%"></i></div>
    <div class="sub">load {last?.load?.toFixed(2) ?? "–"}</div>
  </div>
  <div class="card stat">
    <div class="label">Host memory</div>
    <div class="value">{pct(memPct)}</div>
    <div class="meter {level(memPct)}"><i style:width="{memPct}%"></i></div>
    <div class="sub">{bytes(last?.mem_used)} of {bytes(last?.mem_total)}</div>
  </div>
  <div class="card stat">
    <div class="label">Cocoon storage</div>
    <div class="value">{pct(cocoonDisk)}</div>
    <div class="meter {level(cocoonDisk)}"><i style:width="{cocoonDisk}%"></i></div>
    <div class="sub">{bytes(info.data?.disk.cocoon.free)} free on {info.data?.disk.cocoon.path ?? "–"}</div>
  </div>
</div>

<div class="grid cols-2" style="margin-bottom:16px">
  <Chart title="Host CPU %" {times} series={[{ label: "CPU", values: live.host.map((p) => p.cpu) }]}
    format={(v) => `${v.toFixed(0)}%`} />
  <Chart title="Host memory" {times} series={[{ label: "Used", values: live.host.map((p) => p.mem_used) }]}
    format={(v) => bytes(v, 0)} />
</div>

<div class="grid cols-2">
  <div class="card">
    <header><h2 class="grow">Instances</h2><a class="btn sm" href={href("instances")}>All instances</a></header>
    <div class="body flush">
      <table class="data">
        <tbody>
          {#each (inst.data ?? []).slice(0, 8) as i (i.name)}
            <tr>
              <td><a href={href("instances", i.name)}>{i.name}</a></td>
              <td><Badge state={i.state} /></td>
              <td class="mono muted">{i.ip ?? ""}</td>
              <td class="muted small">{i.template ?? i.image}</td>
            </tr>
          {:else}
            <tr><td class="empty">No instances. <a href={href("instances")}>Launch one</a>.</td></tr>
          {/each}
        </tbody>
      </table>
    </div>
  </div>
  <div class="stack">
    <div class="card">
      <header><h2 class="grow">Recent tasks</h2><a class="btn sm" href={href("tasks")}>All tasks</a></header>
      <div class="body flush">
        <table class="data">
          <tbody>
            {#each recent as t (t.id)}
              <tr><td class="mono small">{t.op}</td><td>{t.target}</td><td><Badge state={t.status} /></td></tr>
            {:else}
              <tr><td class="empty">No tasks yet.</td></tr>
            {/each}
          </tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <header><h2>Host</h2></header>
      <div class="body">
        {#if info.data}
          <dl class="kv">
            <dt>orb</dt><dd>{info.data.orb}</dd>
            <dt>cocoon</dt><dd>{info.data.cocoon.version ?? "?"}</dd>
            <dt>Hypervisor</dt><dd>{info.data.cloud_hypervisor}</dd>
            <dt>Kernel</dt><dd>{info.data.kernel}</dd>
            <dt>KVM</dt><dd>{info.data.kvm ? "available" : "missing"}</dd>
            <dt>virtiofsd</dt><dd>{info.data.virtiofsd ? "installed (shares available)" : "not installed"}</dd>
            <dt>Templates</dt><dd>{tpls.data?.length ?? "–"}</dd>
          </dl>
        {:else if info.error}<p class="muted">{info.error}</p>{/if}
      </div>
    </div>
  </div>
</div>

<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { get } from "../lib/api";
  import { resource } from "../lib/resource.svelte";
  import type { PciDevice } from "../lib/types";
  import Badge from "../components/Badge.svelte";

  const devs = resource(() => get<PciDevice[]>("/devices"));
  let filter = $state("");
  let onlyVfio = $state(false);
  const rows = $derived((devs.data ?? []).filter((d) => (!onlyVfio || d.vfio_ready) &&
    `${d.bdf} ${d.description} ${d.driver}`.toLowerCase().includes(filter.toLowerCase())));
</script>

<div class="page-head"><h1>Devices</h1><span class="muted">Host PCI devices available for VFIO passthrough.</span></div>

<div class="card">
  <header class="row">
    <input type="search" bind:value={filter} placeholder="Filter devices" aria-label="Filter devices" style="width:260px" />
    <label class="check"><input type="checkbox" bind:checked={onlyVfio} /> vfio-pci only</label>
    <span class="grow"></span><span class="muted small">{rows.length} devices</span>
  </header>
  <div class="body flush">
    <table class="data" data-testid="devices-table">
      <thead><tr><th>BDF</th><th>Device</th><th>Driver</th><th>IOMMU group</th><th>Passthrough</th></tr></thead>
      <tbody>
        {#each rows as d (d.bdf)}
          <tr><td class="mono">{d.bdf}</td><td>{d.description || `${d.vendor}:${d.device}`}<div class="muted small mono">{d.vendor}:{d.device} class {d.class}</div></td>
            <td class="mono">{d.driver || "–"}</td><td>{d.iommu_group || "–"}</td>
            <td><Badge state={d.vfio_ready ? "running" : "stopped"} label={d.vfio_ready ? "ready" : "bind vfio-pci first"} /></td></tr>
        {/each}
      </tbody>
    </table>
  </div>
</div>

<div class="card body" style="margin-top:16px">
  <h3>Preparing a device</h3>
  <p class="muted">Passthrough needs IOMMU enabled (<code>intel_iommu=on</code> / <code>amd_iommu=on</code>) and the device bound to
    <code>vfio-pci</code>, for example: <code>echo vfio-pci | sudo tee /sys/bus/pci/devices/&lt;bdf&gt;/driver_override</code> then rebind.
    Attach from an instance's Devices tab. Instances with passthrough devices cannot be snapshotted or paused.</p>
</div>

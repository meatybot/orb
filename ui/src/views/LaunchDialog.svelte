<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { get } from "../lib/api";
  import { bytes } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import { go } from "../lib/router.svelte";
  import type { Bridge, Image, Network, Snapshot, Template } from "../lib/types";
  import Modal from "../components/Modal.svelte";

  let { open = $bindable(false), preset, onlaunched }: {
    open?: boolean; preset?: { template?: string; image?: string; snapshot?: string }; onlaunched?: () => void;
  } = $props();

  let source = $state<"template" | "image" | "snapshot">("template");
  let template = $state("");
  let image = $state("");
  let snapshot = $state("");
  let name = $state("");
  let note = $state("");
  let cpu = $state(2);
  let memory = $state("4G");
  let storage = $state("30G");
  let disks = $state<{ size: string; name: string; fstype: string; mount: string }[]>([]);
  let netMode = $state<"cni" | "bridge">("cni");
  let network = $state("");
  let bridge = $state("");
  let nics = $state(1);
  let backend = $state<"ch" | "fc">("ch");
  let advanced = $state({
    sharedMemory: false, hugepages: false, mergeable: false, noBalloon: true, noDirectIo: false, noWatchdog: false,
    cpuWeight: "", cpuQuota: "", cpuPeriod: "", cpuBurst: "", cpuset: "", queueSize: "", diskQueueSize: "",
    restoreMode: "", windows: false, user: "", password: "",
  });
  let busy = $state(false);

  let templates = $state<Template[]>([]);
  let images = $state<Image[]>([]);
  let snapshots = $state<Snapshot[]>([]);
  let networks = $state<Network[]>([]);
  let bridges = $state<Bridge[]>([]);

  $effect(() => {
    if (!open) return;
    Promise.all([get<Template[]>("/templates"), get<Image[]>("/images"), get<Snapshot[]>("/snapshots"),
      get<Network[]>("/networks"), get<Bridge[]>("/bridges")]).then(([t, i, s, n, b]) => {
      templates = t; images = i; snapshots = s.filter((x) => x.kind !== "pause"); networks = n; bridges = b;
      if (preset?.template) { source = "template"; template = preset.template; }
      else if (preset?.image) { source = "image"; image = preset.image; }
      else if (preset?.snapshot) { source = "snapshot"; snapshot = preset.snapshot; }
      else if (!t.length) source = "image";
      template ||= t[0]?.name ?? "";
      image ||= i[0]?.name ?? "";
      snapshot ||= snapshots[0]?.name ?? "";
    }).catch((e) => live.toast("error", e.message));
  });

  const isClone = $derived(source !== "image");

  function options() {
    const o: Record<string, string | number | boolean> = {};
    const a = advanced;
    const put = (k: string, v: string | number | boolean) => { if (v !== "" && v !== false) o[k] = v; };
    if (netMode === "bridge" && bridge) put("bridge", bridge);
    else put("network", network);
    put("cpu-weight", a.cpuWeight); put("cpu-quota-us", a.cpuQuota); put("cpu-period-us", a.cpuPeriod);
    put("cpu-burst-us", a.cpuBurst); put("cpuset-cpus", a.cpuset); put("queue-size", a.queueSize);
    put("disk-queue-size", a.diskQueueSize); put("no-direct-io", a.noDirectIo);
    if (isClone) {
      if (nics !== 1) put("nics", nics);
      put("restore-mode", a.restoreMode);
    } else {
      put("nics", nics !== 1 ? nics : "");
      put("fc", backend === "fc"); put("shared-memory", a.sharedMemory); put("hugepages", a.hugepages);
      put("mergeable", a.mergeable); put("no-balloon", a.noBalloon); put("no-watchdog", a.noWatchdog);
      put("windows", a.windows); put("user", a.user); put("password", a.password);
    }
    return o;
  }

  async function launch() {
    busy = true;
    const body: Record<string, unknown> = { name: name || undefined, note, options: options(),
      data_disks: disks.filter((d) => d.size).map((d) => [`size=${d.size}`, d.name && `name=${d.name}`,
        d.fstype && `fstype=${d.fstype}`, d.mount && `mount=${d.mount}`].filter(Boolean).join(",")) };
    if (source === "template") body.template = template;
    else if (source === "snapshot") body.snapshot = snapshot;
    else Object.assign(body, { image, cpu, memory, storage });
    try {
      const t = await live.run("/instances", body, `Launch ${name || source}`);
      const created = (t.result as { name?: string } | null)?.name;
      open = false;
      onlaunched?.();
      if (created) go("instances", created);
    } catch {
      // toast already shown
    } finally {
      busy = false;
    }
  }

  const tpl = $derived(templates.find((t) => t.name === template));
</script>

<Modal bind:open title="Launch instance" wide {busy} submitLabel="Launch" onsubmit={launch}>
  <div class="row" role="radiogroup" aria-label="Source">
    <label class="check"><input type="radio" bind:group={source} value="template" data-testid="src-template" /> Template</label>
    <label class="check"><input type="radio" bind:group={source} value="image" data-testid="src-image" /> Image (cold boot)</label>
    <label class="check"><input type="radio" bind:group={source} value="snapshot" /> Any snapshot</label>
  </div>

  <div class="form-grid">
    {#if source === "template"}
      <label class="field">Template
        <select bind:value={template} aria-label="Template" data-testid="launch-template">
          {#each templates as t (t.name)}<option value={t.name}>{t.name}</option>{/each}
        </select>
        {#if tpl}<span class="hint">{tpl.cpu} vCPU · {bytes(tpl.memory, 0)} RAM · {bytes(tpl.storage, 0)} disk. {tpl.note}</span>{/if}
      </label>
    {:else if source === "snapshot"}
      <label class="field">Snapshot
        <select bind:value={snapshot} aria-label="Snapshot">
          {#each snapshots as s (s.id)}<option value={s.name}>{s.name} ({s.kind})</option>{/each}
        </select>
      </label>
    {:else}
      <label class="field">Image
        <input list="img-list" bind:value={image} aria-label="Image" data-testid="launch-image" />
        <datalist id="img-list">{#each images as i (i.id)}<option value={i.name}></option>{/each}</datalist>
        <span class="hint">Local image, registry ref or cloud-image URL (pulled on demand).</span>
      </label>
    {/if}
    <label class="field">Name <input bind:value={name} placeholder="auto" aria-label="Instance name" data-testid="launch-name" /></label>
    <label class="field">Note <input bind:value={note} placeholder="what is it for?" aria-label="Note" /></label>
  </div>

  {#if !isClone}
    <fieldset>
      <legend>Resources</legend>
      <div class="form-grid">
        <label class="field">vCPUs <input type="number" min="1" bind:value={cpu} aria-label="vCPUs" data-testid="launch-cpu" /></label>
        <label class="field">Memory <input bind:value={memory} aria-label="Memory" data-testid="launch-memory" /></label>
        <label class="field">Root disk <input bind:value={storage} aria-label="Root disk" data-testid="launch-storage" /></label>
        <label class="field">Hypervisor
          <select bind:value={backend} aria-label="Hypervisor">
            <option value="ch">Cloud Hypervisor</option><option value="fc">Firecracker (OCI only)</option>
          </select>
        </label>
      </div>
    </fieldset>
  {:else}
    <p class="muted small" style="margin:0">CPU, memory and disk come from the snapshot. Clones restore memory copy-on-write.</p>
  {/if}

  <fieldset>
    <legend>Network</legend>
    <div class="form-grid">
      <label class="field">Mode
        <select bind:value={netMode} aria-label="Network mode">
          <option value="cni">CNI network (NAT)</option><option value="bridge">Host bridge (DHCP)</option>
        </select>
      </label>
      {#if netMode === "cni"}
        <label class="field">Network
          <select bind:value={network} aria-label="CNI network">
            <option value="">default / inherit</option>
            {#each networks as n (n.name)}<option value={n.name}>{n.name} ({n.subnet})</option>{/each}
          </select>
        </label>
      {:else}
        <label class="field">Bridge
          <select bind:value={bridge} aria-label="Bridge">
            {#each bridges as b (b.name)}<option value={b.name}>{b.name} {b.addresses.join(" ")}</option>{/each}
          </select>
        </label>
      {/if}
      <label class="field">NICs <input type="number" min="0" max="8" bind:value={nics} aria-label="NIC count" /></label>
    </div>
  </fieldset>

  <fieldset>
    <legend>Data disks</legend>
    {#each disks as d, i (i)}
      <div class="row wrap" style="margin-bottom:6px">
        <input placeholder="size e.g. 20G" bind:value={d.size} style="width:120px" aria-label="Disk size" />
        <input placeholder="name" bind:value={d.name} style="width:120px" aria-label="Disk name" />
        <select bind:value={d.fstype} aria-label="Filesystem"><option value="ext4">ext4</option><option value="none">none</option></select>
        <input placeholder="mount (cloudimg)" bind:value={d.mount} style="width:160px" aria-label="Mount point" />
        <button type="button" class="btn sm ghost" onclick={() => disks.splice(i, 1)} aria-label="Remove disk">✕</button>
      </div>
    {/each}
    <button type="button" class="btn sm" onclick={() => disks.push({ size: "20G", name: "", fstype: "ext4", mount: "" })}>
      + Add disk</button>
    <span class="hint muted small"> Docker inside a guest needs a data disk at /var/lib/docker (the root fs is overlayfs).</span>
  </fieldset>

  <details>
    <summary style="cursor:pointer;font-weight:600">Advanced: CPU limits, memory, devices</summary>
    <div class="stack" style="margin-top:10px">
      <div class="form-grid">
        <label class="field">CPU weight <input bind:value={advanced.cpuWeight} placeholder="1..10000" aria-label="CPU weight" /></label>
        <label class="field">CPU quota µs <input bind:value={advanced.cpuQuota} placeholder="per period" aria-label="CPU quota" /></label>
        <label class="field">CPU period µs <input bind:value={advanced.cpuPeriod} placeholder="100000" aria-label="CPU period" /></label>
        <label class="field">CPU burst µs <input bind:value={advanced.cpuBurst} placeholder="-1 = none" aria-label="CPU burst" /></label>
        <label class="field">Pin to host CPUs <input bind:value={advanced.cpuset} placeholder="0-3 or auto" aria-label="cpuset" /></label>
        <label class="field">NIC queue depth <input bind:value={advanced.queueSize} placeholder="512" aria-label="NIC queue" /></label>
        <label class="field">Disk queue depth <input bind:value={advanced.diskQueueSize} placeholder="512" aria-label="Disk queue" /></label>
        {#if isClone}
          <label class="field">Memory restore
            <select bind:value={advanced.restoreMode} aria-label="Restore mode">
              <option value="">default (mmap CoW)</option><option value="copy">copy</option><option value="ondemand">ondemand (UFFD)</option>
            </select>
          </label>
        {/if}
      </div>
      {#if !isClone}
        <div class="row wrap" style="gap:16px">
          <label class="check"><input type="checkbox" bind:checked={advanced.sharedMemory} data-testid="opt-shared" /> Shared memory (enables host shares)</label>
          <label class="check"><input type="checkbox" bind:checked={advanced.noBalloon} /> No balloon</label>
          <label class="check"><input type="checkbox" bind:checked={advanced.hugepages} /> Hugepages</label>
          <label class="check"><input type="checkbox" bind:checked={advanced.mergeable} /> KSM mergeable</label>
          <label class="check"><input type="checkbox" bind:checked={advanced.noDirectIo} /> No O_DIRECT</label>
          <label class="check"><input type="checkbox" bind:checked={advanced.noWatchdog} /> No watchdog</label>
          <label class="check"><input type="checkbox" bind:checked={advanced.windows} /> Windows guest</label>
        </div>
        <div class="form-grid">
          <label class="field">cloud-init user <input bind:value={advanced.user} placeholder="root" aria-label="cloud-init user" /></label>
          <label class="field">cloud-init password <input bind:value={advanced.password} placeholder="cocoon" aria-label="cloud-init password" /></label>
        </div>
      {/if}
    </div>
  </details>
</Modal>

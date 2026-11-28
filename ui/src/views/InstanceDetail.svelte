<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { apiUrl, del, enc, get, patch, post } from "../lib/api";
  import { ago, bytes, datetime, pct, rate } from "../lib/format";
  import { attempt, live } from "../lib/live.svelte";
  import { resource } from "../lib/resource.svelte";
  import { go, href, router, setQuery } from "../lib/router.svelte";
  import type { InstanceDetail, Network, PciDevice, Snapshot, Volume } from "../lib/types";
  import Badge from "../components/Badge.svelte";
  import Chart from "../components/Chart.svelte";
  import { confirm } from "../components/Confirm.svelte";
  import Modal from "../components/Modal.svelte";
  import Terminal from "../components/Terminal.svelte";
  import Files from "./Files.svelte";
  import Firewall from "./Firewall.svelte";
  import Logs from "./Logs.svelte";

  let { name }: { name: string } = $props();

  const inst = resource(() => get<InstanceDetail>(`/instances/${enc(name)}`));
  const tabs = ["overview", "metrics", "terminal", "console", "logs", "files", "snapshots", "storage", "network", "firewall", "devices", "config"];
  const tab = $derived(tabs.includes(router.query.tab) ? router.query.tab : "overview");
  const i = $derived(inst.data);
  const running = $derived(i?.state === "running");
  const points = $derived(i ? live.vms[i.id] ?? [] : []);
  const now = $derived(points.at(-1));
  const base = $derived(`/instances/${enc(name)}`);

  async function lifecycle(verb: string, body: Record<string, unknown> = {}) {
    await live.run(`${base}/${verb}`, body, `${verb} ${name}`).catch(() => {});
    inst.load();
  }

  async function remove() {
    if (!(await confirm({ title: `Delete ${name}?`, danger: true, action: "Delete", typed: name,
      body: "The VM, its disk and all its checkpoints are destroyed. Attached volumes are kept." }))) return;
    await live.runDelete(base, `Delete ${name}`).then(() => go("instances")).catch(() => {});
  }

  // --- dialogs ---
  let forkOpen = $state(false), forkName = $state(""), forkNote = $state("");
  let tplOpen = $state(false), tplName = $state(""), tplNote = $state(""), tplForce = $state(false);
  let cpOpen = $state(false), cpLabel = $state("");
  let noteOpen = $state(false), noteText = $state("");
  let execCmd = $state("uname -a && uptime"), execOut = $state<string | null>(null), execBusy = $state(false);

  async function doFork() {
    const t = await live.run(`${base}/fork`, { name: forkName || undefined, note: forkNote || undefined }, `Fork ${name}`).catch(() => null);
    forkOpen = false;
    const created = (t?.result as { name?: string } | null)?.name;
    if (created) go("instances", created);
  }
  async function doTemplate() {
    await live.run(`${base}/template`, { template: tplName, note: tplNote, force: tplForce }, `Save template ${tplName}`).catch(() => {});
    tplOpen = false;
  }
  async function doCheckpoint() {
    await live.run(`${base}/checkpoints`, { label: cpLabel }, `Checkpoint ${cpLabel}`).catch(() => {});
    cpOpen = false;
    inst.load();
  }
  async function rollback(label: string) {
    if (!(await confirm({ title: `Roll back to ${label}?`, danger: true, action: "Roll back",
      body: "Memory and disk return to the checkpoint. Everything since then is lost." }))) return;
    await live.run(`${base}/checkpoints/${enc(label)}/rollback`, {}, `Rollback to ${label}`).catch(() => {});
    inst.load();
  }
  async function dropCheckpoint(label: string) {
    if (!(await confirm({ title: `Delete checkpoint ${label}?`, danger: true, action: "Delete", body: "The checkpoint snapshot is removed." }))) return;
    await attempt(() => del(`${base}/checkpoints/${enc(label)}`), `Deleted checkpoint ${label}`);
    inst.load();
  }
  async function saveNote() {
    await attempt(() => patch(base, { note: noteText }), "Note saved");
    noteOpen = false;
    inst.load();
  }
  async function runExec(e: SubmitEvent) {
    e.preventDefault();
    execBusy = true;
    const r = await attempt(() => post<{ exit_code: number; stdout: string; stderr: string; duration: number }>(`${base}/exec`, { command: execCmd }));
    execBusy = false;
    if (r) execOut = `$ ${execCmd}\n${r.stdout}${r.stderr ? `\n[stderr]\n${r.stderr}` : ""}\n[exit ${r.exit_code} · ${r.duration}s]`;
  }

  // --- snapshots tab ---
  const allSnaps = resource(() => get<Snapshot[]>("/snapshots"));
  const mySnaps = $derived((allSnaps.data ?? []).filter((s) => s.name.startsWith(`ses/${name}/`) || s.name === `ses/${name}`));
  let snapName = $state("");
  async function restoreSnap(s: string) {
    if (!(await confirm({ title: `Restore ${s}?`, danger: true, action: "Restore", body: "The instance is reverted to that snapshot." }))) return;
    await live.run(`${base}/restore`, { snapshot: s }, `Restore ${s}`).catch(() => {});
  }

  // --- storage tab ---
  const vols = resource(() => get<Volume[]>("/volumes"));
  let attachVol = $state(""), attachRo = $state(false), attachPath = $state(""), attachName = $state("");
  let shareHost = $state(""), shareTag = $state(""), shareMount = $state(""), shareRo = $state(false);
  async function attachDisk() {
    await attempt(() => post(`${base}/disks`, { volume: attachVol || undefined, path: attachPath || undefined,
      name: attachName || undefined, readonly: attachRo }), "Disk attached");
    attachPath = attachName = "";
    inst.load(); vols.load();
  }
  async function detachDisk(disk: string) {
    await attempt(() => del(`${base}/disks/${enc(disk)}`), `Detached ${disk}`);
    inst.load(); vols.load();
  }
  async function addShare() {
    await live.run(`${base}/shares`, { host_path: shareHost, tag: shareTag || undefined, mount: shareMount || undefined,
      readonly: shareRo }, `Share ${shareHost}`).catch(() => {});
    inst.load();
  }
  async function dropShare(tag: string) {
    await attempt(() => del(`${base}/shares/${enc(tag)}`), `Share ${tag} detached`);
    inst.load();
  }

  // --- network tab ---
  const nets = resource(() => get<Network[]>("/networks"));
  let nicBusy = $state(false);
  async function addNic() {
    nicBusy = true;
    await live.run(`${base}/nics`, {}, "Add network interface").catch(() => {});
    nicBusy = false;
    inst.load();
  }
  async function removeNic(tap: string) {
    if (!(await confirm({ title: `Remove ${tap}?`, danger: true, action: "Remove",
      body: "The interface is unplugged from the guest and its address is released." }))) return;
    nicBusy = true;
    await live.runDelete(`${base}/nics/${enc(tap)}`, `Remove ${tap}`).catch(() => {});
    nicBusy = false;
    inst.load();
  }

  // --- devices tab ---
  const pci = resource(() => get<PciDevice[]>("/devices"));
  let pciBdf = $state(""), pciId = $state("");
  async function attachPci() {
    await attempt(() => post(`${base}/devices`, { pci: pciBdf, id: pciId || undefined }), `Attached ${pciBdf}`);
    inst.load();
  }
  async function detachPci(id: string) {
    await attempt(() => del(`${base}/devices/${enc(id)}`), `Detached ${id}`);
    inst.load();
  }
  async function reseed(machineId: boolean) {
    await attempt(() => post(`${base}/reseed`, { machine_id: machineId }), "Entropy reseeded");
  }

  const times = $derived(points.map((p) => p.t));
</script>

<div class="page-head">
  <span class="crumbs"><a href={href("instances")}>Instances</a> /</span>
  <h1 data-testid="instance-title">{name}</h1>
  {#if i}<Badge state={i.state} />{/if}
  <span class="grow"></span>
  {#if i}
    <div class="btngroup">
      {#if running}
        <button class="btn" onclick={() => lifecycle("pause")} data-testid="act-pause" title="Hibernate: keep memory, free RAM">Pause</button>
        <button class="btn" onclick={() => lifecycle("restart")}>Restart</button>
        <button class="btn" onclick={() => lifecycle("stop")} data-testid="act-stop">Stop</button>
        <button class="btn" onclick={() => lifecycle("stop", { force: true })} title="Immediate SIGKILL">Force stop</button>
      {:else}
        <button class="btn primary" onclick={() => lifecycle(i!.state === "paused" ? "resume" : "start")} data-testid="act-start">
          {i.state === "paused" ? "Resume" : "Start"}</button>
      {/if}
    </div>
    <div class="btngroup">
      <button class="btn" disabled={!running} onclick={() => { cpLabel = `cp-${new Date().toISOString().slice(11, 19).replaceAll(":", "")}`; cpOpen = true; }} data-testid="act-checkpoint">Checkpoint</button>
      <button class="btn" disabled={!running} onclick={() => { forkName = ""; forkOpen = true; }} data-testid="act-fork">Fork</button>
      <button class="btn" disabled={!running} onclick={() => { tplName = name.replace(/-[0-9a-f]{4}$/, ""); tplOpen = true; }} data-testid="act-template">Save as template</button>
    </div>
    <button class="btn danger" onclick={remove} data-testid="act-delete">Delete</button>
  {/if}
</div>

{#if inst.error}<div class="card body empty" data-testid="instance-error">{inst.error}</div>{/if}

{#if i}
  <nav class="tabs" aria-label="Instance sections">
    {#each tabs as t (t)}
      <a href="{href('instances', name)}?tab={t}" class:active={tab === t} data-tab={t}>{t[0].toUpperCase() + t.slice(1)}</a>
    {/each}
  </nav>

  {#if tab === "overview"}
    <div class="grid cols-2">
      <div class="card">
        <header><h2 class="grow">Summary</h2><button class="btn sm" onclick={() => { noteText = i!.note; noteOpen = true; }}>Edit note</button></header>
        <div class="body">
          <dl class="kv" data-testid="summary">
            <dt>State</dt><dd><Badge state={i.state} /></dd>
            <dt>IPv4</dt><dd class="mono">{i.ip ?? "–"}</dd>
            <dt>Source</dt><dd>{#if i.template}template <a href={href("templates")}>{i.template}</a>{:else if i.forked_from}fork of <a href={href("instances", i.forked_from)}>{i.forked_from}</a>{:else}{i.image}{/if}</dd>
            <dt>Resources</dt><dd>{i.cpu} vCPU · {bytes(i.memory, 0)} RAM · {bytes(i.storage, 0)} disk</dd>
            <dt>Hypervisor</dt><dd>{i.hypervisor} · pid {i.raw.pid || "–"}</dd>
            <dt>Owner</dt><dd>{i.owner ?? "–"}</dd>
            <dt>Note</dt><dd>{i.note || "–"}</dd>
            <dt>Created</dt><dd title={i.created}>{datetime(i.created)} ({ago(i.created)})</dd>
            <dt>Started</dt><dd>{i.started_at ? datetime(i.started_at) : "–"}</dd>
            <dt>ID</dt><dd class="mono small">{i.id}</dd>
            <dt>Checkpoints</dt><dd>{i.checkpoints.join(", ") || "none"}</dd>
          </dl>
        </div>
      </div>
      <div class="stack">
        <div class="grid cols-4">
          <div class="card stat"><div class="label">CPU</div><div class="value">{running ? pct(now?.cpu) : "–"}</div><div class="sub">of one host core</div></div>
          <div class="card stat"><div class="label">RSS</div><div class="value">{running ? bytes(now?.rss) : "–"}</div><div class="sub">VMM resident memory</div></div>
          <div class="card stat"><div class="label">Disk</div><div class="value small">{rate(now?.disk_r)} / {rate(now?.disk_w)}</div><div class="sub">read / write</div></div>
          <div class="card stat"><div class="label">Network</div><div class="value small">{rate(now?.net_rx)} / {rate(now?.net_tx)}</div><div class="sub">rx / tx</div></div>
        </div>
        <div class="card">
          <header><h2>Run a command</h2></header>
          <form class="body stack" onsubmit={runExec}>
            <div class="row">
              <input class="grow mono" bind:value={execCmd} aria-label="Command" data-testid="exec-input" disabled={!running} />
              <button class="btn primary" disabled={!running || execBusy} data-testid="exec-run">{#if execBusy}<span class="spinner"></span>{/if}Run</button>
            </div>
            {#if execOut !== null}<pre class="logpane" style="height:auto;max-height:260px" data-testid="exec-output">{execOut}</pre>{/if}
          </form>
        </div>
      </div>
    </div>
  {:else if tab === "metrics"}
    <div class="grid cols-2">
      <Chart title="CPU % (of one core)" {times} series={[{ label: "CPU", values: points.map((p) => p.cpu) }]} format={(v) => `${v.toFixed(0)}%`} />
      <Chart title="Memory (VMM RSS)" {times} series={[{ label: "RSS", values: points.map((p) => p.rss) }]} format={(v) => bytes(v, 0)} />
      <Chart title="Disk I/O" {times} series={[{ label: "read", values: points.map((p) => p.disk_r) }, { label: "write", values: points.map((p) => p.disk_w) }]} format={(v) => rate(v)} />
      <Chart title="Network" {times} series={[{ label: "rx", values: points.map((p) => p.net_rx) }, { label: "tx", values: points.map((p) => p.net_tx) }]} format={(v) => rate(v)} />
    </div>
    {#if !running}<p class="muted">Metrics are sampled while the instance runs.</p>{/if}
  {:else if tab === "terminal"}
    {#if running}<Terminal instance={name} kind="terminal" />{:else}<div class="card body empty">Start the instance to open a shell.</div>{/if}
  {:else if tab === "console"}
    {#if running}<Terminal instance={name} kind="console" />{:else}<div class="card body empty">Start the instance to attach the console.</div>{/if}
  {:else if tab === "logs"}
    <Logs instance={name} />
  {:else if tab === "files"}
    {#if running}<Files instance={name} />{:else}<div class="card body empty">Start the instance to browse its files.</div>{/if}
  {:else if tab === "snapshots"}
    <div class="grid cols-2">
      <div class="card">
        <header><h2 class="grow">Checkpoints</h2><button class="btn sm primary" disabled={!running} onclick={() => { cpLabel = ""; cpOpen = true; }}>+ Checkpoint</button></header>
        <div class="body flush">
          <table class="data" data-testid="checkpoints">
            <tbody>
              {#each i.checkpoints as cp (cp)}
                <tr><td class="mono">{cp}</td><td class="actions">
                  <button class="btn sm" onclick={() => rollback(cp)} data-testid="rollback-{cp}">Roll back</button>
                  <button class="btn sm danger" onclick={() => dropCheckpoint(cp)}>Delete</button></td></tr>
              {:else}<tr><td class="empty">No checkpoints.</td></tr>{/each}
            </tbody>
          </table>
        </div>
      </div>
      <div class="card">
        <header><h2>Snapshot tools</h2></header>
        <div class="body stack">
          <form class="row" onsubmit={async (e) => { e.preventDefault(); await live.run("/snapshots", { instance: name, name: snapName }, `Snapshot ${snapName}`).catch(() => {}); allSnaps.load(); }}>
            <input class="grow" bind:value={snapName} placeholder="snapshot name, e.g. golden/v1" aria-label="Snapshot name" disabled={!running} />
            <button class="btn" disabled={!running || !snapName}>Save snapshot</button>
          </form>
          <p class="muted small" style="margin:0">Snapshots made here are plain cocoon snapshots; clone or export them from the Snapshots page.</p>
          <h3>Restore from a snapshot of this instance</h3>
          {#each mySnaps as s (s.id)}
            <div class="row"><span class="mono grow">{s.name}</span><button class="btn sm" onclick={() => restoreSnap(s.name)}>Restore</button></div>
          {:else}<p class="muted">None.</p>{/each}
        </div>
      </div>
    </div>
  {:else if tab === "storage"}
    <div class="grid cols-2">
      <div class="card">
        <header><h2>Disks</h2></header>
        <div class="body flush">
          <table class="data">
            <thead><tr><th>Role</th><th>Serial</th><th>Path</th><th></th></tr></thead>
            <tbody>
              {#each i.raw.storage_configs ?? [] as s (s.serial)}
                <tr><td>{s.role}{s.ro ? " (ro)" : ""}</td><td class="mono small">{s.serial}</td><td class="mono small muted path">{s.path}</td><td></td></tr>
              {/each}
              {#each i.attached.disks ?? [] as d (d.id)}
                <tr data-testid="attached-disk"><td>hot-plugged</td><td class="mono small">virtio-{d.name}</td><td class="mono small muted path">{d.path}</td>
                  <td class="actions"><button class="btn sm danger" onclick={() => detachDisk(d.name)}>Detach</button></td></tr>
              {/each}
            </tbody>
          </table>
        </div>
        <div class="body stack" style="border-top:1px solid var(--border)">
          <h3>Attach a volume</h3>
          <div class="row wrap">
            <select bind:value={attachVol} aria-label="Volume" data-testid="attach-volume">
              <option value="">— raw file path —</option>
              {#each (vols.data ?? []).filter((v) => !v.attached_to.length) as v (v.name)}<option value={v.name}>{v.name} ({bytes(v.size, 0)})</option>{/each}
            </select>
            {#if !attachVol}<input bind:value={attachPath} placeholder="/abs/path/disk.raw" aria-label="Disk path" />{/if}
            <input bind:value={attachName} placeholder="guest name (optional)" aria-label="Guest disk name" style="width:160px" />
            <label class="check"><input type="checkbox" bind:checked={attachRo} /> read-only</label>
            <button class="btn" disabled={!running || (!attachVol && !attachPath)} onclick={attachDisk} data-testid="attach-disk">Attach</button>
          </div>
          <p class="muted small" style="margin:0">Shows up in the guest as <code>/dev/disk/by-id/virtio-&lt;name&gt;</code>. Hot-plugged disks block snapshots, pause and fork until detached.</p>
        </div>
      </div>
      <div class="card">
        <header><h2>Host directory shares (virtiofs)</h2></header>
        <div class="body flush">
          <table class="data">
            <tbody>
              {#each i.shares as s (s.tag)}
                <tr data-testid="share-row"><td class="mono">{s.tag}</td><td class="mono small path">{s.host_path}</td><td>{s.mount ?? "not mounted"}</td>
                  <td><Badge state={s.running ? "running" : "error"} label={s.running ? "virtiofsd up" : "virtiofsd down"} /></td>
                  <td class="actions"><button class="btn sm danger" onclick={() => dropShare(s.tag)}>Detach</button></td></tr>
              {:else}<tr><td class="empty">No shares.</td></tr>{/each}
            </tbody>
          </table>
        </div>
        <div class="body stack" style="border-top:1px solid var(--border)">
          {#if !i.raw.config.shared_memory}
            <p class="muted" style="margin:0">This instance was created without <strong>shared memory</strong>, which virtiofs requires. Launch from an image with that option enabled.</p>
          {:else}
            <div class="row wrap">
              <input bind:value={shareHost} placeholder="/host/dir" aria-label="Host directory" data-testid="share-host" />
              <input bind:value={shareTag} placeholder="tag" aria-label="Share tag" style="width:110px" />
              <input bind:value={shareMount} placeholder="guest mount, e.g. /mnt/src" aria-label="Guest mount" />
              <label class="check"><input type="checkbox" bind:checked={shareRo} /> read-only</label>
              <button class="btn" disabled={!running || !shareHost} onclick={addShare} data-testid="share-add">Share</button>
            </div>
          {/if}
        </div>
      </div>
    </div>
  {:else if tab === "network"}
    <div class="card">
      <header><h2 class="grow">Interfaces</h2>
        <button class="btn sm primary" disabled={!running || nicBusy || (i.raw.network_configs?.length ?? 0) >= 8}
          onclick={addNic} data-testid="nic-add">{#if nicBusy}<span class="spinner"></span>{/if}+ Add interface</button>
      </header>
      <div class="body flush">
        <table class="data" data-testid="nics">
          <thead><tr><th>Interface</th><th>MAC</th><th>IPv4</th><th>Gateway</th><th>Host TAP</th><th class="num">Queues</th><th class="num">MTU</th><th></th></tr></thead>
          <tbody>
            {#each i.raw.network_configs ?? [] as n, idx (n.tap)}
              {@const last = idx === (i.raw.network_configs?.length ?? 0) - 1}
              <tr data-nic={n.tap}>
                <td><strong>NIC {idx + 1}</strong>{#if idx === 0}<span class="tag" style="margin-left:6px">default route</span>{/if}</td>
                <td class="mono">{n.mac}</td>
                <td class="mono" data-testid="nic-ip">{n.network ? `${n.network.ip}/${n.network.prefix}` : "DHCP"}</td>
                <td class="mono">{idx === 0 ? n.network?.gateway ?? "–" : "–"}</td>
                <td class="mono small muted">{n.tap}</td>
                <td class="num">{n.num_queues}×{n.queue_size}</td><td class="num">{n.mtu}</td>
                <td class="actions">
                  <button class="btn sm danger" disabled={!running || nicBusy || !last}
                    title={last ? "Unplug this interface" : "Cocoon unplugs interfaces from the end; remove the last one first"}
                    onclick={() => removeNic(n.tap)} aria-label="Remove {n.tap}">Remove</button>
                </td>
              </tr>
            {:else}<tr><td class="empty" colspan="8">No network interfaces.</td></tr>{/each}
          </tbody>
        </table>
      </div>
      <div class="body muted small">Network <strong>{String(i.raw.config.network ?? "default")}</strong>
        {(nets.data ?? []).find((n) => n.name === i!.raw.config.network)?.subnet ?? ""}. Each interface gets its own address
        from the network and orb configures it inside the guest. Only NIC 1 carries the default route. Interfaces are removed
        from the end.</div>
    </div>
  {:else if tab === "firewall"}
    <Firewall instance={name} />
  {:else if tab === "devices"}
    <div class="grid cols-2">
      <div class="card">
        <header><h2>PCI passthrough (VFIO)</h2></header>
        <div class="body flush">
          <table class="data"><tbody>
            {#each i.attached.devices ?? [] as d (d.id)}
              <tr><td class="mono">{d.id}</td><td class="mono small">{d.bdf ?? d.path ?? ""}</td>
                <td class="actions"><button class="btn sm danger" onclick={() => detachPci(d.id)}>Detach</button></td></tr>
            {:else}<tr><td class="empty">No passthrough devices.</td></tr>{/each}
          </tbody></table>
        </div>
        <div class="body row wrap" style="border-top:1px solid var(--border)">
          <select bind:value={pciBdf} aria-label="PCI device">
            <option value="">select a vfio-pci device…</option>
            {#each (pci.data ?? []).filter((d) => d.vfio_ready) as d (d.bdf)}<option value={d.bdf}>{d.bdf} {d.description}</option>{/each}
          </select>
          <input bind:value={pciId} placeholder="id (optional)" aria-label="Device id" style="width:130px" />
          <button class="btn" disabled={!running || !pciBdf} onclick={attachPci}>Attach</button>
          <span class="muted small">Only devices bound to <code>vfio-pci</code> are listed. See the Devices page.</span>
        </div>
      </div>
      <div class="card">
        <header><h2>Guest identity</h2></header>
        <div class="body stack">
          <p class="muted" style="margin:0">Clones share the template's entropy pool and machine-id. Reseeding runs automatically after clone; repeat it here if needed.</p>
          <div class="row"><button class="btn" disabled={!running} onclick={() => reseed(false)}>Reseed entropy</button>
            <button class="btn" disabled={!running} onclick={() => reseed(true)}>Reseed + new machine-id</button></div>
        </div>
      </div>
    </div>
  {:else if tab === "config"}
    <div class="card"><header><h2 class="grow">Cocoon record</h2>
      <a class="btn sm" href={apiUrl(`/instances/${enc(name)}`, undefined, true)} target="_blank" rel="noreferrer">Open JSON</a></header>
      <div class="body"><pre class="logpane" style="height:auto;max-height:640px" data-testid="raw-config">{JSON.stringify(i.raw, null, 2)}</pre></div></div>
  {/if}
{:else if !inst.error}
  <div class="empty"><span class="spinner"></span> Loading…</div>
{/if}

<Modal bind:open={forkOpen} title="Fork {name}" submitLabel="Fork" onsubmit={doFork}>
  <p class="muted" style="margin:0">Snapshot the running instance and clone it, memory and processes included, into a new instance.</p>
  <label class="field">New name <input bind:value={forkName} placeholder="auto" aria-label="Fork name" data-testid="fork-name" /></label>
  <label class="field">Note <input bind:value={forkNote} aria-label="Fork note" /></label>
</Modal>

<Modal bind:open={tplOpen} title="Save {name} as template" submitLabel="Save template" onsubmit={doTemplate}>
  <p class="muted" style="margin:0">The instance keeps running. Every clone inherits its CPU, memory and disk size, and starts with its running processes.</p>
  <label class="field">Template name <input bind:value={tplName} aria-label="Template name" data-testid="tpl-name" /></label>
  <label class="field">Note <input bind:value={tplNote} placeholder="what is inside, versions" aria-label="Template note" /></label>
  <label class="check"><input type="checkbox" bind:checked={tplForce} /> Replace an existing template with that name</label>
</Modal>

<Modal bind:open={cpOpen} title="Checkpoint {name}" submitLabel="Checkpoint" onsubmit={doCheckpoint}>
  <label class="field">Label <input bind:value={cpLabel} aria-label="Checkpoint label" data-testid="cp-label" /></label>
  <span class="muted small">Saves memory and disk in place. Roll back from the Snapshots tab.</span>
</Modal>

<Modal bind:open={noteOpen} title="Edit note" onsubmit={saveNote}>
  <label class="field">Note <input bind:value={noteText} aria-label="Note text" /></label>
</Modal>

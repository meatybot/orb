<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

# orb

orb turns [cocoon](https://cocoonstack.github.io/cocoon/) microVMs into disposable work sessions.
A template is a saved running VM, memory included. Cloning it takes about a second, and the clone
starts with the template's processes already running. orb has three front ends over one
implementation:

- `orb`, a CLI for agents and scripts
- `orb serve`, an HTTP API with server-sent events and WebSockets
- an admin UI served by `orb serve`, in the style of the Incus or Proxmox web UIs

## Layout

| Path | Contents |
|---|---|
| `orb/cocoon.py` | `sudo -n cocoon` wrapper and error mapping |
| `orb/core.py` | Sessions, templates, checkpoints, fork, pause and resume |
| `orb/host.py` | Images, snapshots, volumes, virtiofs shares, CNI networks, PCI devices, GC, host info |
| `orb/sampler.py` | Root-side metrics sampler (cgroup CPU, VMM RSS, Cloud Hypervisor disk and net counters) |
| `orb/server.py` | aiohttp API server, task runner, event hub, terminal and console relays |
| `orb/cli.py` | Command-line interface |
| `ui/` | Svelte 5 + Vite admin UI and its Playwright tests |
| `bin/orb` | Launcher that uses `.venv` when present |

## Requirements

- Linux with KVM, cocoon 0.7.2 and its dependencies (`sudo cocoon-check --upgrade`)
- Passwordless `sudo` for the user that runs orb. orb runs `sudo -n cocoon …` and a few host tools.
- Python 3.11 or newer
- Node.js 20.19 or newer, to build the UI
- Optional: `virtiofsd` for host directory shares (`apt install virtiofsd`)
- Recommended: a reflink-capable filesystem (XFS, Btrfs) for `/var/lib/cocoon`. On ext4 every clone
  copies its whole disk.

## Install

```bash
git clone https://github.com/meatybot/orb.git && cd orb
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
(cd ui && npm ci && npm run build)
ln -sf "$PWD/bin/orb" ~/.local/bin/orb
```

## Run the server and UI

```bash
orb serve                      # http://127.0.0.1:8740
orb serve --print-token        # token for the UI and API clients
```

Open `http://127.0.0.1:8740`, enter the endpoint and the token, and connect. The connect screen
accepts any `host:port` running `orb serve` and remembers endpoints in the browser's localStorage.
`http://host:8740/?token=<token>` connects straight away.

To run it as a service, see `contrib/orb.service` (systemd user unit).

### Security

The API controls VMs through root-equivalent `sudo cocoon`, so the token is effectively root on the
host.

- The server binds to `127.0.0.1` by default.
- The token is generated on first start in `~/.config/orb/token` (mode 0600), or comes from
  `$ORB_TOKEN`.
- Every `/api/` route requires the token except `/api/v1/ping`.
- There is no TLS. For remote access, put a TLS reverse proxy in front, or use an SSH tunnel
  (`ssh -L 8740:127.0.0.1:8740 host`).
- CORS is off unless you pass `--allow-origin`, which a UI served from another origin needs.

## What the UI covers

| Page | Functions |
|---|---|
| Dashboard | Instance counts, host CPU, memory and storage meters, live charts, recent tasks, versions |
| Instances | Filterable, sortable list with live CPU and RSS, bulk start, stop, pause, resume and delete, and a launch wizard |
| Instance | Lifecycle actions, checkpoint, rollback, fork, save as template and command runner. Tabs for metrics charts, a web terminal (guest PTY), the serial console, the live hypervisor log, a file browser (upload, download, delete), snapshots, storage (hot-plug disks, virtiofs shares), network (add and remove interfaces), firewall (enable, defaults, groups, own rules, hit counters), devices (VFIO passthrough, entropy reseed) and the raw cocoon record |
| Templates | List, usage count, launch and delete |
| Images | Pull OCI refs or cloud-image URLs, import host files, inspect, delete, launch |
| Snapshots | Every cocoon snapshot by kind, with clone, export (tar, gzip or directory envelope), import, inspect, delete and garbage collection (LRU eviction, dry run) |
| Storage | Cocoon pool usage. Volumes (create, resize, reflink clone, delete, where attached) and all virtiofs shares |
| Networks | CNI networks (create, delete, config, which instances use them) and host bridges for bridge mode |
| Devices | Host PCI devices with driver, IOMMU group and VFIO readiness |
| Tasks | Every long operation with its progress log, result and errors |
| API explorer | Every endpoint, a request builder, the response and a matching `curl` line |
| Settings | Saved endpoints, token, theme and `cocoon-check` results. Firewall groups: reusable rule presets, used by instances' firewall tabs |

The launch wizard exposes cocoon's create and clone flags: source (template, image or any
snapshot), vCPUs, memory, disk, Cloud Hypervisor or Firecracker, CNI network or host bridge, NIC
count, data disks, cgroup CPU weight, quota, period, burst and pinning, queue depths, memory restore
mode, shared memory, hugepages, KSM, balloon, O_DIRECT, watchdog, Windows guests and cloud-init
credentials.

## API

`GET /api/v1/schema` returns the route table, which the API explorer renders. Mutating operations
that take more than a moment return `202 {"task": {...}}`. Follow such a task with
`GET /api/v1/tasks/<id>` or the `task` events on `GET /api/v1/events`.

```bash
T=$(orb serve --print-token); A="Authorization: Bearer $T"; B=http://127.0.0.1:8740/api/v1
curl -s -H "$A" $B/instances
curl -s -H "$A" -H 'Content-Type: application/json' -X POST $B/instances \
  -d '{"template":"<template>","name":"work1"}'
curl -s -H "$A" -H 'Content-Type: application/json' -X POST $B/instances/work1/exec -d '{"command":"uptime"}'
```

Streams use `?token=` because browsers cannot set headers on them:

| Stream | Kind |
|---|---|
| `/api/v1/events` | SSE: `task`, `inventory`, `metrics` |
| `/api/v1/instances/<name>/terminal` | WebSocket guest shell. Text frames are keystrokes, `{"resize":[cols,rows]}` resizes |
| `/api/v1/instances/<name>/console` | WebSocket serial console |
| `/api/v1/instances/<name>/logs/follow` | SSE hypervisor log |

## How some pieces work

- **Terminal.** `cocoon vm exec -i` runs `script(1)` inside the guest, which allocates a real PTY.
  Resizing sets the guest PTY size with `stty` and sends SIGWINCH, so full-screen programs redraw.
- **Metrics.** One root sampler process reads each VM's cgroup `cpu.stat`, the VMM's RSS and
  Cloud Hypervisor's `vm.counters` every 2 s. The server keeps 10 minutes of history and streams
  new points. Disk and net figures are guest-visible virtio traffic.
- **Volumes** are sparse raw files in `/var/lib/orb-volumes/disks`. Cocoon refuses to attach files
  under its own directories, so orb keeps volumes outside them.
- **Shares** start one `virtiofsd --sandbox=chroot` per share, hot-plug it with `cocoon vm fs attach`
  and optionally mount it in the guest. They need an instance created with shared memory. Deleting
  an instance reaps its virtiofsd processes.
- **Clones** keep the template's guest network config. After every clone and fork, orb rewrites
  the systemd-networkd units for the new MACs and IPs and sets a resolvable hostname.
- **Extra interfaces** each get their own address from the network. Every NIC sits on the same
  subnet, so orb gives NIC 1 the subnet and default route and gives every other NIC a source-routed
  table (`ip rule from <addr> lookup 100+n`). It also sets `arp_ignore=1` and `arp_announce=2` and
  sends a gratuitous ARP per address. Without that, the guest answers ARP for every address on every
  NIC, peers cache the wrong MAC, and connections to NIC 1 break once another NIC is unplugged.
  Cocoon unplugs interfaces from the end, so only the last one can be removed.
- **Firewall** rules live in one nftables table, `inet orb_fw`, replaced atomically on every change
  and re-applied when the server starts (nftables is empty after a host reboot). Each instance with
  the firewall enabled gets an inbound and an outbound chain, dispatched by its addresses from the
  `forward` hook (traffic from other instances and the internet) and the `output` hook (traffic
  from the host). Established and related connections always pass, so rules apply to new
  connections. An instance's own rules match first, then its groups in order, then the default.
  Forks and clones inherit the policy, deleting an instance removes it. State is in
  `~/.local/state/orb/firewall.json`. Traffic between processes inside one guest is not filtered.
- **Theme** is [Flexoki](https://stephango.com/flexoki) by Steph Ango (MIT), warm paper and ink in
  both modes. Muted text and the light orange are one ramp step darker (light) or lighter (dark) than
  Flexoki's own, so that all text, status and accent colours measure at least 4.5:1 (WCAG AA) on
  every surface. The terminal uses Flexoki's official dark ANSI palette.

## Limits

- Hot-plugged disks, shares and PCI devices block snapshot, pause, checkpoint and fork until
  detached. Cocoon enforces this.
- A template fixes CPU, memory and disk size for every clone.
- Networks created by orb are bridge CNI conflists named `50-orb-<name>.conflist`. orb never deletes
  conflists it did not create.
- After a host reboot, cocoon's iptables and `br_netfilter` setup may be gone. The Settings page
  shows this as failed checks, and `sudo cocoon-check --upgrade` restores it.
- The firewall filters IPv4 only. Instances on the default CNI network have no IPv6 address.
- Removing an interface other than the last is not possible, because cocoon resizes NICs by count.

## Tests

The Playwright suite drives the real UI against a live `orb serve`, and it boots real microVMs:

```bash
orb serve &                   # or the systemd unit
cd ui && npx playwright install chromium && npm test
```

It covers connect and auth, the launch wizard, filtering, the command runner, the web terminal,
file upload, download and delete, checkpoint and rollback, volume hot-plug, virtiofs shares,
pause and resume with process survival, fork isolation, typed-confirmation delete, volume and
network management, the API explorer, GC dry run and host health. It also covers adding and
removing interfaces (unique addresses, one default route, reachability of every address from
another instance) and the firewall, enforced end to end: a second instance and the host probe a
real listener while defaults, groups and source-scoped rules change. Each run creates and removes
its own resources (prefix `pw-`). The 30 tests take about a minute, both locally and in CI
(`.github/workflows/ci.yml`, on a GitHub-hosted runner with KVM).

## License

orb is licensed under the GNU Affero General Public License, version 3 or (at your option) any
later version (`AGPL-3.0-or-later`). See [LICENSE](LICENSE).

The repository follows the [REUSE](https://reuse.software/) specification: every file carries an
SPDX header, or is covered by `REUSE.toml` when its format has no comments. Check with
`reuse lint`.

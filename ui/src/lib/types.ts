// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

// Shapes returned by the orb API (see orb/server.py). The server is the only producer.

export interface Task {
  id: string;
  op: string;
  target: string;
  status: "running" | "success" | "failure";
  created: number;
  finished: number | null;
  log: { time: number; message: string }[];
  result: unknown;
  error: string | null;
}

export interface Instance {
  name: string;
  id: string;
  state: "running" | "stopped" | "paused" | "error" | "creating" | string;
  hypervisor: string;
  ip: string | null;
  cpu: number;
  memory: number;
  storage: number;
  image: string;
  template: string | null;
  forked_from: string | null;
  owner: string | null;
  note: string;
  created: string;
  started_at: string | null;
  checkpoints: string[];
  managed: boolean;
}

export interface AttachedDisk { id: string; name: string; path: string }
export interface AttachedFs { id: string; tag: string; socket: string }
export interface AttachedPci { id: string; bdf?: string; path?: string }

export interface NetworkConfig {
  tap: string;
  mac: string;
  num_queues: number;
  queue_size: number;
  mtu: number;
  backend: string;
  network: { ip: string; gateway: string; prefix: number } | null;
}

export interface StorageConfig { path: string; ro: boolean; serial: string; role: string }

export interface RawVm {
  id: string;
  state: string;
  pid: number;
  config: Record<string, unknown> & { name: string; cpu: number; memory: number; storage: number; image: string };
  network_configs: NetworkConfig[];
  storage_configs: StorageConfig[];
  socket_path: string;
  console_path: string;
  netns_path: string;
  attached_devices?: { disks?: AttachedDisk[]; fs?: AttachedFs[]; devices?: AttachedPci[] } | null;
  [key: string]: unknown;
}

export interface InstanceDetail extends Instance {
  raw: RawVm;
  attached: { disks?: AttachedDisk[]; fs?: AttachedFs[]; devices?: AttachedPci[] };
  shares: Share[];
}

export interface Template {
  name: string;
  snapshot_id: string;
  cpu: number;
  memory: number;
  storage: number;
  image: string;
  created: string;
  from_session: string | null;
  note: string;
}

export interface Image { id: string; name: string; type: string; size: number; created_at: string }

export interface Snapshot {
  id: string;
  name: string;
  kind: "template" | "checkpoint" | "pause" | "snapshot";
  cpu: number;
  memory: number;
  storage: number;
  image: string;
  hypervisor: string;
  description: string;
  created_at: string;
  nics: number;
  meta: Record<string, unknown>;
}

export interface Volume {
  name: string;
  path: string;
  size: number;
  allocated: number;
  modified: number;
  fstype: string;
  attached_to: { vm: string; name: string }[];
}

export interface Share {
  vm: string;
  tag: string;
  host_path: string;
  socket: string;
  pid: number;
  readonly: boolean;
  mount: string | null;
  running: boolean;
}

export interface Network {
  name: string;
  file: string;
  type: string;
  bridge: string;
  subnet: string;
  gateway: string;
  mtu: number;
  masquerade: boolean;
  plugins: string[];
  instances: string[];
  config: unknown;
}

export interface Bridge { name: string; state: string; mac: string; mtu: number; addresses: string[] }

export interface PciDevice {
  bdf: string;
  vendor: string;
  device: string;
  class: string;
  driver: string;
  iommu_group: string;
  description: string;
  vfio_ready: boolean;
}

export interface HostInfo {
  hostname: string;
  kernel: string;
  cpus: number;
  load: [number, number, number];
  memory: { total: number; available: number };
  disk: { root: { total: number; free: number }; cocoon: { total: number; free: number; path: string } };
  cocoon: Record<string, string>;
  cloud_hypervisor: string;
  kvm: boolean;
  virtiofsd: boolean;
  uptime: number;
  orb: string;
}

export interface HostPoint { t: number; cpu: number; mem_used: number; mem_total: number; load: number }
export interface VmPoint {
  t: number;
  cpu: number | null;
  rss: number | null;
  disk_r: number | null;
  disk_w: number | null;
  net_rx: number | null;
  net_tx: number | null;
}

export interface MetricsHistory { interval: number; host: HostPoint[]; vms: Record<string, VmPoint[]> }

export interface FileEntry {
  name: string;
  type: "dir" | "file" | "link" | string;
  size: number;
  mtime: number;
  mode: string;
  owner: string;
  target: string;
}

export interface Param { type: string; required: boolean; description: string }
export interface RouteSpec {
  method: string;
  path: string;
  summary: string;
  group: string;
  task: boolean;
  kind: "json" | "download" | "upload" | "sse" | "websocket";
  body: Record<string, Param>;
  query: Record<string, Param>;
}

export interface ExecResult { exit_code: number; stdout: string; stderr: string; duration: number }

export interface ServerEvent<T = unknown> { type: string; time: number; data: T }

/** A DataTable column. `sort` returns the key to sort by; omit it for unsortable columns. */
export interface Column<R> {
  key: string;
  label: string;
  sort?: (r: R) => string | number;
  num?: boolean;
  width?: string;
}

export type FwAction = "accept" | "drop" | "reject";
export type FwProtocol = "any" | "tcp" | "udp" | "icmp";

export interface FwRule {
  id: string;
  direction: "in" | "out";
  action: FwAction;
  protocol: FwProtocol;
  ports: string;
  remote: string;
  comment: string;
  enabled: boolean;
}

export interface FwGroup { name: string; description: string; rules: FwRule[]; builtin: boolean; used_by: string[] }

export interface FwCounter { packets: number; bytes: number }

export interface FwPolicy {
  enabled: boolean;
  default_in: FwAction;
  default_out: FwAction;
  groups: string[];
  rules: FwRule[];
  effective: (FwRule & { source: string })[];
  counters: Record<string, FwCounter>;
}

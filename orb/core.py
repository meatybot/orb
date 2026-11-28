# SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Session and template semantics on top of cocoon.

Templates are cocoon snapshots named tpl/<name>. Sessions are cocoon VMs.
Per-session snapshots are named ses/<session>/<label>: `paused` holds hibernate state,
every other label is a checkpoint.
"""

import ipaddress
import json
import os
import re
import secrets
import shlex
import time
from pathlib import Path

from . import cocoon as c
from .cocoon import Conflict, NotFound, OrbError

DEFAULT_IMAGE = "ghcr.io/cocoonstack/cocoon/ubuntu:24.04"
TPL = "tpl/"
SES = "ses/"
PAUSED = "paused"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
LABEL_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,30}$")
STATE_DIR = Path(os.environ.get("ORB_STATE_DIR", Path.home() / ".local/state/orb/sessions"))


def _noop(_msg):
    pass


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def owner():
    return os.environ.get("ORB_OWNER") or os.environ.get("USER") or "unknown"


# ---- metadata ---------------------------------------------------------------

def meta_path(name):
    return STATE_DIR / f"{name}.json"


def read_meta(name):
    try:
        return json.loads(meta_path(name).read_text())
    except (FileNotFoundError, ValueError):
        return {}


def write_meta(name, meta):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = meta_path(name).with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, indent=2))
    tmp.replace(meta_path(name))


def update_meta(name, **fields):
    meta = read_meta(name) or {"name": name}
    meta.update({k: v for k, v in fields.items() if v is not None})
    write_meta(name, meta)
    return meta


# ---- validation -------------------------------------------------------------

def check_name(name):
    if not NAME_RE.match(name or ""):
        raise OrbError(f"invalid name {name!r}: lowercase letters, digits and '-', max 40 chars")


def check_label(label):
    if not LABEL_RE.match(label or ""):
        raise OrbError(f"invalid label {label!r}: letters, digits, '.', '_', '-', max 31 chars")


def tpl_snap(template):
    check_label(template)
    return TPL + template


def ses_snap(name, label):
    return f"{SES}{name}/{label}"


def new_name(base, existing=None):
    stem = re.sub(r"[^a-z0-9-]+", "-", (base or "orb").lower()).strip("-")[:30] or "orb"
    existing = existing if existing is not None else c.vms()
    while True:
        name = f"{stem}-{secrets.token_hex(2)}"
        if name not in existing:
            return name


# ---- guest setup ------------------------------------------------------------

def hostname_script(name):
    """Set the hostname and make it resolvable; sudo and many tools stall without it."""
    q = shlex.quote(name)
    return [f"hostnamectl set-hostname {q} 2>/dev/null || hostname {q}",
            "sed -i '/# orb-hostname$/d' /etc/hosts",
            f"printf '127.0.1.1\\t%s # orb-hostname\\n' {q} >> /etc/hosts"]


def nic_units(record):
    """systemd-networkd units for every NIC in a cocoon record, keyed by MAC.

    Each NIC gets the address cocoon allocated for it. Every NIC usually sits on the same CNI
    subnet, and two interfaces with the same connected route make the guest answer a peer through
    whichever one it learned the peer's MAC on. That reply leaves through a different TAP than the
    request arrived on, and the bridge drops it (measured: probes from another instance to NIC 1
    failed once a second NIC existed). So only the first NIC owns the subnet route and the default
    route. The others add their address without a prefix route and use a per-NIC routing table,
    selected by source address, so traffic to or from their own address stays on their own link.
    NICs without an IP (bridge mode) use DHCP.
    """
    units = []
    primary = True
    for idx, nic in enumerate(record.get("network_configs") or []):
        net = nic.get("network") or {}
        body = f"[Match]\nMACAddress={nic['mac']}\n\n[Network]\n"
        if not net.get("ip"):
            body += "DHCP=ipv4\n"
        elif primary:
            body += f"Address={net['ip']}/{net['prefix']}\n"
            if net.get("gateway"):
                body += f"Gateway={net['gateway']}\n"
            primary = False
        else:
            table = 100 + idx
            subnet = ipaddress.ip_interface(f"{net['ip']}/{net['prefix']}").network
            body += ("\n[Address]\n"
                     f"Address={net['ip']}/{net['prefix']}\nAddPrefixRoute=no\n"
                     f"\n[Route]\nDestination={subnet}\nScope=link\nTable={table}\n")
            if net.get("gateway"):
                body += f"\n[Route]\nGateway={net['gateway']}\nTable={table}\n"
            body += f"\n[RoutingPolicyRule]\nFrom={net['ip']}/32\nTable={table}\nPriority={1000 + idx}\n"
        units.append((nic["mac"].replace(":", ""), body))
    return units


def network_script(record, extra=()):
    """Shell that replaces the guest's per-NIC units with `record`'s and waits for the routes."""
    units = nic_units(record)
    script = ["set -e", "rm -f /etc/systemd/network/10-*.network", *extra]
    # Linux answers ARP for any local address on any interface (ARP flux). With several NICs on one
    # subnet, peers then cache NIC 2's MAC for NIC 1's address, and that MAC goes dead when NIC 2 is
    # unplugged (measured: connections to NIC 1 timed out after removing NIC 2). arp_ignore=1 answers
    # only on the interface that owns the address; arp_announce=2 uses that address as ARP source.
    script.append("printf 'net.ipv4.conf.all.arp_ignore=1\\nnet.ipv4.conf.all.arp_announce=2\\n"
                  "net.ipv4.conf.default.arp_ignore=1\\nnet.ipv4.conf.default.arp_announce=2\\n' "
                  "> /etc/sysctl.d/60-orb-multinic.conf")
    script.append("for f in /proc/sys/net/ipv4/conf/*/arp_ignore; do echo 1 > $f; done; "
                  "for f in /proc/sys/net/ipv4/conf/*/arp_announce; do echo 2 > $f; done")
    for key, body in units:
        script.append(f"printf %s {shlex.quote(body)} > /etc/systemd/network/10-{key}.network")
    # Make sure no catch-all DHCP unit claims NICs that have a static address.
    script.append("sed -i 's/^Name=e\\* v\\*$/Name=e*\\nDriver=virtio_net/' /etc/systemd/network/20-wired.network 2>/dev/null || true")
    script.append("systemctl restart systemd-networkd")
    addrs = [n["network"]["ip"] for n in record.get("network_configs") or [] if (n.get("network") or {}).get("ip")]
    # Once the addresses are up, announce each from its own interface (gratuitous ARP) so peers
    # replace a stale mapping now instead of after their neighbour cache times out.
    announce = ("for d in /sys/class/net/e*; do i=${d##*/}; for a in $(ip -4 -o addr show dev $i | awk '{print $4}' | cut -d/ -f1); do "
                "arping -c1 -U -I $i $a >/dev/null 2>&1 || true; done; done")
    if addrs:
        wanted = " ".join(addrs)
        script.append(
            f"for _ in $(seq 75); do ok=1; for a in {wanted}; do ip -4 -o addr | grep -qw \"$a\" || ok=0; done; "
            f"[ $ok = 1 ] && ip -4 route show default | grep -q . && {{ {announce}; exit 0; }}; sleep 0.2; done; "
            "echo 'guest did not bring up every address and the default route' >&2; exit 1")
    return "\n".join(script)


def fixup_network(name, record):
    """A clone keeps the template's guest IP config; rewrite it for the NICs cocoon hot-swapped in."""
    script = network_script(record, extra=["echo 3 > /proc/sys/vm/drop_caches || true", *hostname_script(name)])
    c.guest(name, script, timeout=60)


def sync_network(name):
    """Re-render the guest's NIC config from cocoon's current record (after NICs were added or removed)."""
    record = c.vm(name)
    c.guest(name, network_script(record), timeout=60)
    return record


def wait_for_agent(name, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if c.run("vm", "exec", name, "--", "true", check=False, timeout=15).returncode == 0:
            return
        time.sleep(1)
    raise OrbError(f"{name}: guest agent did not answer within {timeout}s")


# ---- read models ------------------------------------------------------------

def parse_desc(desc):
    try:
        info = json.loads(desc or "{}")
        return info if isinstance(info, dict) else {}
    except ValueError:
        return {}


def snapshot_kind(name):
    if name.startswith(TPL):
        return "template"
    if name.startswith(SES):
        return "pause" if name.endswith("/" + PAUSED) else "checkpoint"
    return "snapshot"


def instance_view(vm, snaps, meta=None):
    name = vm["config"]["name"]
    meta = meta if meta is not None else read_meta(name)
    paused = ses_snap(name, PAUSED) in snaps
    checkpoints = sorted(s.split("/", 2)[2] for s in snaps
                         if s.startswith(f"{SES}{name}/") and s != ses_snap(name, PAUSED))
    state = "paused" if paused and vm["state"] == "stopped" else vm["state"]
    cfg = vm["config"]
    return {
        "name": name, "id": vm["id"], "state": state, "hypervisor": vm.get("hypervisor"),
        "ip": c.ip_of(vm), "cpu": cfg.get("cpu"), "memory": cfg.get("memory"), "storage": cfg.get("storage"),
        "image": cfg.get("image"), "template": meta.get("template"), "forked_from": meta.get("forked_from"),
        "owner": meta.get("owner"), "note": meta.get("note", ""),
        "created": meta.get("created") or vm.get("created_at"), "started_at": vm.get("started_at"),
        "checkpoints": checkpoints, "managed": bool(meta),
    }


def instances():
    snaps = c.snapshots()
    return [instance_view(vm, snaps) for _, vm in sorted(c.vms().items())]


def instance(name):
    vm = c.vm(name)
    view = instance_view(vm, c.snapshots())
    view["raw"] = vm
    return view


def templates():
    rows = []
    for name, s in sorted(c.snapshots().items()):
        if not name.startswith(TPL):
            continue
        info = parse_desc(s.get("description"))
        rows.append({"name": name[len(TPL):], "snapshot_id": s["id"], "cpu": s["cpu"], "memory": s["memory"],
                     "storage": s["storage"], "image": s.get("image"), "created": s["created_at"],
                     "from_session": info.get("from"), "note": info.get("note", "")})
    return rows


# ---- templates --------------------------------------------------------------

def template_save(session, template, note="", force=False, progress=_noop):
    snap = tpl_snap(template)
    vm = c.vm(session)
    if vm["state"] != "running":
        raise Conflict(f"{session} is {vm['state']}; templates are saved from running instances")
    if snap in c.snapshots():
        if not force:
            raise Conflict(f"template {template!r} exists; set force to replace it")
        c.run("snapshot", "rm", snap)
    progress("flushing guest page cache")
    c.guest(session, "sync; echo 3 > /proc/sys/vm/drop_caches", timeout=120)
    desc = json.dumps({"orb": "template", "from": session, "note": note or ""}, separators=(",", ":"))
    progress("saving snapshot")
    c.run("snapshot", "save", "--name", snap, "--description", desc, session)
    return {"template": template, "from_session": session}


def template_rm(template):
    c.run("snapshot", "rm", tpl_snap(template))
    return {"removed": template}


# ---- instances --------------------------------------------------------------

def create(template=None, image=None, name=None, note="", cpu=2, memory="4G", storage="30G",
           data_disks=(), options=None, progress=_noop):
    """Start an instance by cloning a template, or by booting an image.

    `options` holds extra cocoon flags as {flag: value}; True means a bare flag.
    """
    if template and image:
        raise OrbError("pass either a template or an image, not both")
    existing = c.vms()
    name = name or new_name(template or (image or DEFAULT_IMAGE).rsplit("/", 1)[-1].split(":")[0], existing)
    check_name(name)
    if name in existing:
        raise Conflict(f"instance {name!r} already exists")
    flags = _flags(options or {})
    meta = {"name": name, "owner": owner(), "note": note or "", "created": now()}
    if template:
        snap = tpl_snap(template)
        if snap not in c.snapshots():
            raise NotFound(f"no template {template!r}")
        progress(f"cloning {snap}")
        disks = [f for spec in data_disks for f in ("--data-disk", spec)]
        record = c.run_json("vm", "clone", snap, "--name", name, "-o", "json", *disks, *flags)
        progress("reconfiguring guest network")
        try:
            fixup_network(name, record)
        except OrbError:
            c.run("vm", "rm", "--force", name, check=False)
            raise
        meta.update(template=template, ip=c.ip_of(record))
    else:
        image = image or DEFAULT_IMAGE
        disks = [f for spec in data_disks for f in ("--data-disk", spec)]
        progress(f"booting {image}")
        c.run("vm", "run", "--name", name, "--cpu", str(cpu), "--memory", str(memory), "--storage", str(storage),
              *disks, *flags, image)
        progress("waiting for guest agent")
        wait_for_agent(name)
        c.guest(name, "\n".join(["set -e", *hostname_script(name)]), timeout=60)
        meta.update(image=image, ip=c.ip_of(c.vm(name)))
    write_meta(name, meta)
    return meta


def _flags(options):
    out = []
    for flag, value in options.items():
        if not re.fullmatch(r"[a-z][a-z0-9-]*", flag):
            raise OrbError(f"invalid option {flag!r}")
        if value is True:
            out.append(f"--{flag}")
        elif value not in (None, False, ""):
            out += [f"--{flag}", str(value)]
    return out


def remove(name):
    snaps = c.snapshots()
    c.run("vm", "rm", "--force", name)
    owned = [s for s in snaps if s.startswith(f"{SES}{name}/")]
    if owned:
        c.run("snapshot", "rm", *owned)
    meta_path(name).unlink(missing_ok=True)
    return {"removed": name}


def start(name):
    vm = c.vm(name)
    if ses_snap(name, PAUSED) in c.snapshots():
        return resume(name)
    if vm["state"] == "running":
        return {"name": name, "state": "running"}
    c.run("vm", "start", name)
    return {"name": name, "state": "running"}


def stop(name, force=False, timeout=None):
    args = ["vm", "stop", name]
    if force:
        args.append("--force")
    if timeout:
        args += ["--timeout", str(int(timeout))]
    c.run(*args)
    return {"name": name, "state": "stopped"}


def restart(name, force=False):
    stop(name, force=force)
    return start(name)


def pause(name):
    vm = c.vm(name)
    if vm["state"] != "running":
        raise Conflict(f"{name} is {vm['state']}, not running")
    snap = ses_snap(name, PAUSED)
    if snap in c.snapshots():
        c.run("snapshot", "rm", snap)
    c.run("vm", "hibernate", "--name", snap, name)
    return {"name": name, "state": "paused"}


def resume(name):
    vm = c.vm(name)
    snap = ses_snap(name, PAUSED)
    if snap not in c.snapshots():
        if vm["state"] == "running":
            return {"name": name, "state": "running", "memory_restored": False}
        c.run("vm", "start", name)
        wait_for_agent(name)
        return {"name": name, "state": "running", "memory_restored": False}
    c.run("vm", "restore", name, snap)
    c.run("snapshot", "rm", snap)
    return {"name": name, "state": "running", "memory_restored": True}


def checkpoint(name, label, force=False):
    check_label(label)
    if label == PAUSED:
        raise OrbError(f"{PAUSED!r} is reserved for pause state")
    c.vm(name)
    snap = ses_snap(name, label)
    if snap in c.snapshots():
        if not force:
            raise Conflict(f"checkpoint {label!r} exists; set force to overwrite")
        c.run("snapshot", "rm", snap)
    c.run("snapshot", "save", "--name", snap, name)
    return {"name": name, "checkpoint": label}


def rollback(name, label):
    snap = ses_snap(name, label)
    if snap not in c.snapshots():
        raise NotFound(f"{name} has no checkpoint {label!r}")
    c.run("vm", "restore", name, snap)
    return {"name": name, "rolled_back_to": label}


def checkpoint_rm(name, label):
    snap = ses_snap(name, label)
    if snap not in c.snapshots():
        raise NotFound(f"{name} has no checkpoint {label!r}")
    c.run("snapshot", "rm", snap)
    return {"name": name, "removed": label}


def fork(name, new=None, note=None, progress=_noop):
    src = c.vm(name)
    if src["state"] != "running":
        raise Conflict(f"{name} is {src['state']}; fork a running instance")
    new = new or new_name(name.rsplit("-", 1)[0])
    check_name(new)
    snap = ses_snap(name, f"fork-{secrets.token_hex(3)}")
    progress("snapshotting source")
    c.run("snapshot", "save", "--name", snap, name)
    try:
        progress("cloning")
        record = c.run_json("vm", "clone", snap, "--name", new, "-o", "json")
    finally:
        # The clone links the snapshot's files into its own run dir, so the snapshot is disposable.
        c.run("snapshot", "rm", snap, check=False)
    progress("reconfiguring guest network")
    try:
        fixup_network(new, record)
    except OrbError:
        c.run("vm", "rm", "--force", new, check=False)
        raise
    parent = read_meta(name)
    meta = {"name": new, "owner": owner(), "note": note or f"fork of {name}", "created": now(),
            "forked_from": name, "template": parent.get("template"), "image": parent.get("image"),
            "ip": c.ip_of(record)}
    write_meta(new, meta)
    return meta


def clone_snapshot(snapshot, name=None, note="", options=None, progress=_noop):
    """Clone any snapshot (not only templates) into a managed instance."""
    existing = c.vms()
    name = name or new_name(snapshot.replace("/", "-"), existing)
    check_name(name)
    if name in existing:
        raise Conflict(f"instance {name!r} already exists")
    progress(f"cloning {snapshot}")
    record = c.run_json("vm", "clone", snapshot, "--name", name, "-o", "json", *_flags(options or {}))
    progress("reconfiguring guest network")
    try:
        fixup_network(name, record)
    except OrbError:
        c.run("vm", "rm", "--force", name, check=False)
        raise
    meta = {"name": name, "owner": owner(), "note": note or f"clone of {snapshot}", "created": now(),
            "snapshot": snapshot, "ip": c.ip_of(record)}
    write_meta(name, meta)
    return meta


def restore_snapshot(name, snapshot):
    c.vm(name)
    c.run("vm", "restore", name, snapshot)
    return {"name": name, "restored": snapshot}

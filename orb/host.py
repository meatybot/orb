# SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Host-level administration: images, snapshots, volumes, shares, networks, PCI devices, GC, host info.

Volumes are raw disk files under VOLUME_DIR/disks, attached with `cocoon vm disk attach`.
Shares are host directories exported by a virtiofsd process per share and attached with
`cocoon vm fs attach` (the VM must be created with --shared-memory).
"""

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
from pathlib import Path

from . import cocoon as c
from .cocoon import Conflict, NotFound, OrbError

VOLUME_DIR = Path(os.environ.get("ORB_VOLUME_DIR", "/var/lib/orb-volumes"))
DISKS = VOLUME_DIR / "disks"
SHARES = VOLUME_DIR / "shares.json"
SOCKETS = Path(os.environ.get("ORB_SOCKET_DIR", "/run/orb"))
VIRTIOFSD = os.environ.get("ORB_VIRTIOFSD", "/usr/libexec/virtiofsd")
CNI_DIR = Path(os.environ.get("COCOON_CNI_CONF_DIR", "/etc/cni/net.d"))
COCOON_ROOT = Path(os.environ.get("COCOON_ROOT_DIR", "/var/lib/cocoon"))
VOL_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,30}$")
SIZE_RE = re.compile(r"^\d+(\.\d+)?\s*([KMGT]i?B?)?$", re.I)


# ---- images -----------------------------------------------------------------

def images():
    return c.images()


def image_inspect(ref):
    return c.run_json("image", "inspect", ref)


def image_pull(ref, force=False, progress=lambda _m: None):
    args = ["image", "pull", ref]
    if force:
        args.insert(2, "--force")
    proc = c.popen(*args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    last = ""
    for line in proc.stdout:
        msg = _log_message(line)
        if msg:
            last = msg
            progress(msg)
    if proc.wait() != 0:
        raise OrbError(f"image pull {ref}: {last or 'failed'}")
    return {"pulled": ref}


def image_import(name, path):
    if not Path(path).is_file():
        raise NotFound(f"{path} is not a file")
    c.run("image", "import", name, str(path))
    return {"imported": name}


def image_rm(ref):
    c.run("image", "rm", ref)
    return {"removed": ref}


def _log_message(line):
    line = line.strip()
    if not line:
        return ""
    try:
        rec = json.loads(line)
        return rec.get("message", line) if isinstance(rec, dict) else line
    except ValueError:
        return line


# ---- snapshots --------------------------------------------------------------

def snapshots():
    from .core import parse_desc, snapshot_kind
    rows = []
    for name, s in sorted(c.snapshots().items()):
        rows.append({**s, "kind": snapshot_kind(name), "meta": parse_desc(s.get("description"))})
    return rows


def snapshot_inspect(ref):
    return c.run_json("snapshot", "inspect", ref)


def snapshot_save(vm, name, description=""):
    args = ["snapshot", "save", "--name", name]
    if description:
        args += ["--description", description]
    c.run(*args, vm)
    return {"snapshot": name, "vm": vm}


def snapshot_rm(ref):
    c.run("snapshot", "rm", ref)
    return {"removed": ref}


def snapshot_export(ref, dest, gzip=False, to_dir=False):
    """Export to a host path. `to_dir` writes a directory envelope usable by `vm clone --from-dir`."""
    dest = Path(dest)
    if not dest.is_absolute():
        raise OrbError("export destination must be an absolute host path")
    args = ["snapshot", "export", ref]
    if to_dir:
        args += ["--to-dir", str(dest)]
    else:
        args += ["-o", str(dest)]
        if gzip:
            args.append("--gzip")
    c.run(*args)
    return {"exported": ref, "to": str(dest)}


def snapshot_import(path, name=None, description=None):
    args = ["snapshot", "import", str(path)]
    if name:
        args += ["--name", name]
    if description:
        args += ["--description", description]
    c.run(*args)
    return {"imported": str(path), "name": name}


def gc(snapshot=False, keep=None, age=None, size=None, dry_run=False):
    args = ["gc"]
    if snapshot or keep or age or size:
        args.append("--snapshot")
        if keep is not None:
            args += ["--snapshot-keep", str(int(keep))]
        if age:
            args += ["--snapshot-age", str(age)]
        if size:
            args += ["--snapshot-size", str(size)]
        if dry_run:
            args.append("--snapshot-dry-run")
    proc = c.run(*args)
    return {"log": [m for m in (_log_message(l) for l in proc.stderr.splitlines()) if m]}


# ---- VM-level cocoon operations --------------------------------------------

def vm_inspect(name):
    return c.run_json("vm", "inspect", name)


def vm_logs(name, tail=200):
    proc = c.run("vm", "logs", "--tail", str(int(tail)), name, check=False)
    return {"name": name, "lines": (proc.stdout or "").splitlines()}


def nic_add(name, progress=lambda _m: None):
    """Hot-plug one more NIC and configure it in the guest with the address cocoon allocated for it."""
    from .core import sync_network
    current = len(c.vm(name).get("network_configs") or [])
    if current >= 8:
        raise Conflict(f"{name} already has {current} interfaces (max 8)")
    progress("hot-plugging interface")
    c.run("vm", "net", name, "--nics", str(current + 1), "-o", "json")
    progress("configuring guest network")
    record = sync_network(name)
    nic = record["network_configs"][-1]
    return {"name": name, "added": {"tap": nic["tap"], "mac": nic["mac"], "ip": (nic.get("network") or {}).get("ip")}}


def nic_remove(name, tap, progress=lambda _m: None):
    """Unplug the last NIC. Cocoon resizes by count, so only the newest interface can be removed."""
    from .core import sync_network
    nics = c.vm(name).get("network_configs") or []
    if not nics or nics[-1]["tap"] != tap:
        if not any(n["tap"] == tap for n in nics):
            raise NotFound(f"{name} has no interface {tap!r}")
        raise Conflict(f"only the last interface ({nics[-1]['tap']}) can be removed; cocoon unplugs NICs from the end")
    progress("unplugging interface")
    c.run("vm", "net", name, "--nics", str(len(nics) - 1), "-o", "json")
    progress("configuring guest network")
    sync_network(name)
    return {"name": name, "removed": tap}


def vm_reseed(name, machine_id=False):
    args = ["vm", "reseed", name]
    if machine_id:
        args.append("--machine-id")
    c.run(*args)
    return {"name": name, "reseeded": True}


def attached(name):
    return (vm_inspect(name) or {}).get("attached_devices") or {}


# ---- volumes (raw disk files) ------------------------------------------------

def _check_vol(name):
    if not VOL_RE.match(name or ""):
        raise OrbError(f"invalid volume name {name!r}: letters, digits, '_', '-', max 31 chars")


def _size_ok(size):
    if not SIZE_RE.match(str(size)):
        raise OrbError(f"invalid size {size!r}: use e.g. 512M, 10G")


def _attachments():
    """volume path -> [(vm, disk name)] across all VMs."""
    out = {}
    for name in c.vms():
        for d in attached(name).get("disks") or []:
            out.setdefault(d["path"], []).append({"vm": name, "name": d["name"]})
    return out


def volumes():
    c.root("mkdir", "-p", str(DISKS))
    proc = c.root("find", str(DISKS), "-maxdepth", "1", "-type", "f", "-name", "*.raw", "-printf", "%f\t%s\t%b\t%T@\n")
    links = _attachments()
    fstypes = _blkid_types()
    rows = []
    for line in proc.stdout.splitlines():
        fname, size, blocks, mtime = line.split("\t")
        path = str(DISKS / fname)
        rows.append({"name": fname[:-4], "path": path, "size": int(size), "allocated": int(blocks) * 512,
                     "modified": float(mtime), "fstype": fstypes.get(path, ""), "attached_to": links.get(path, [])})
    return sorted(rows, key=lambda r: r["name"])


def _blkid_types():
    proc = c.root("sh", "-c", f"/usr/sbin/blkid -o export {shlex.quote(str(DISKS))}/*.raw 2>/dev/null || true")
    types, cur = {}, None
    for line in proc.stdout.splitlines():
        if line.startswith("DEVNAME="):
            cur = line.split("=", 1)[1]
        elif line.startswith("TYPE=") and cur:
            types[cur] = line.split("=", 1)[1]
    return types


def volume_create(name, size, fstype="ext4"):
    _check_vol(name)
    _size_ok(size)
    path = DISKS / f"{name}.raw"
    c.root("mkdir", "-p", str(DISKS))
    if c.root("test", "-e", str(path), check=False).returncode == 0:
        raise Conflict(f"volume {name!r} exists")
    c.root("truncate", "-s", str(size), str(path))
    if fstype and fstype != "none":
        if fstype not in ("ext4", "xfs"):
            c.root("rm", "-f", str(path))
            raise OrbError("fstype must be ext4, xfs or none")
        c.root(f"/usr/sbin/mkfs.{fstype}", "-q", *(["-F"] if fstype == "ext4" else ["-f"]), "-L", name[:12], str(path))
    return {"volume": name, "path": str(path), "size": size, "fstype": fstype}


def volume_resize(name, size):
    _check_vol(name)
    _size_ok(size)
    path = DISKS / f"{name}.raw"
    if _attachments().get(str(path)):
        raise Conflict(f"volume {name!r} is attached; detach it before resizing")
    c.root("truncate", "-s", str(size), str(path))
    if _blkid_types().get(str(path)) == "ext4":
        c.root("/usr/sbin/e2fsck", "-fy", str(path), check=False)
        c.root("/usr/sbin/resize2fs", str(path))
    return {"volume": name, "size": size}


def volume_clone(name, new):
    _check_vol(name)
    _check_vol(new)
    src, dst = DISKS / f"{name}.raw", DISKS / f"{new}.raw"
    if c.root("test", "-e", str(dst), check=False).returncode == 0:
        raise Conflict(f"volume {new!r} exists")
    c.root("cp", "--reflink=auto", "--sparse=always", str(src), str(dst))
    return {"volume": new, "from": name}


def volume_rm(name):
    _check_vol(name)
    path = DISKS / f"{name}.raw"
    if _attachments().get(str(path)):
        raise Conflict(f"volume {name!r} is attached; detach it first")
    c.root("rm", "-f", str(path))
    return {"removed": name}


def disk_attach(vm, volume=None, path=None, name=None, readonly=False, directio="auto"):
    """Hot-attach a volume or an absolute raw disk file outside cocoon's own directories."""
    if volume:
        _check_vol(volume)
        path = str(DISKS / f"{volume}.raw")
    if not path or not os.path.isabs(path):
        raise OrbError("attach a volume or an absolute disk file path")
    name = name or (volume or Path(path).stem)
    if not VOL_RE.match(name):
        raise OrbError(f"invalid disk name {name!r}")
    if directio not in ("auto", "on", "off"):
        raise OrbError("directio must be auto, on or off")
    args = ["vm", "disk", "attach", vm, "--name", name, "--path", path, "--directio", directio]
    if readonly:
        args.append("--readonly")
    out = c.run_json(*args, "-o", "json")
    return {**(out or {}), "guest_path": f"/dev/disk/by-id/virtio-{name}"}


def disk_detach(vm, name):
    c.run("vm", "disk", "detach", vm, "--name", name)
    return {"vm": vm, "detached": name}


# ---- shares (virtiofsd) -----------------------------------------------------

def _load_shares():
    proc = c.root("cat", str(SHARES), check=False)
    try:
        return json.loads(proc.stdout) if proc.returncode == 0 and proc.stdout.strip() else {}
    except ValueError:
        return {}


def _save_shares(data):
    c.root("mkdir", "-p", str(VOLUME_DIR))
    c.root("tee", str(SHARES), input=json.dumps(data, indent=2))


def _pid_alive(pid):
    return bool(pid) and c.root("kill", "-0", str(pid), check=False).returncode == 0


def shares():
    data = _load_shares()
    rows = []
    for key, s in sorted(data.items()):
        rows.append({**s, "tag": s.get("tag") or key.split(":", 1)[-1], "running": _pid_alive(s.get("pid"))})
    return rows


def share_attach(vm, host_path, tag=None, readonly=False, mount=None, progress=lambda _m: None):
    """Export `host_path` through a dedicated virtiofsd and hot-plug it into `vm`; optionally mount it."""
    record = c.vm(vm)
    if not record["config"].get("shared_memory"):
        raise Conflict(f"{vm} was created without shared memory; recreate it with the shared-memory option")
    host_path = os.path.realpath(host_path)
    if c.root("test", "-d", host_path, check=False).returncode != 0:
        raise NotFound(f"{host_path} is not a directory on the host")
    tag = tag or Path(host_path).name or "share"
    if not VOL_RE.match(tag):
        raise OrbError(f"invalid tag {tag!r}")
    data = _load_shares()
    key = f"{vm}:{tag}"
    if key in data and _pid_alive(data[key].get("pid")):
        raise Conflict(f"{vm} already has a share tagged {tag!r}")
    c.root("mkdir", "-p", str(SOCKETS))
    sock = str(SOCKETS / f"vfs-{record['id'][:8]}-{tag}.sock")
    c.root("rm", "-f", sock)
    progress("starting virtiofsd")
    cmd = [VIRTIOFSD, f"--socket-path={sock}", f"--shared-dir={host_path}", "--cache=auto", "--sandbox=chroot"]
    if readonly:
        cmd.append("--readonly")
    proc = c.root("sh", "-c", f"nohup {' '.join(map(shlex.quote, cmd))} >/dev/null 2>&1 & echo $!")
    pid = int(proc.stdout.strip())
    for _ in range(50):
        if c.root("test", "-S", sock, check=False).returncode == 0:
            break
        time.sleep(0.1)
    else:
        c.root("kill", str(pid), check=False)
        raise OrbError("virtiofsd did not create its socket")
    progress("hot-plugging into guest")
    try:
        c.run("vm", "fs", "attach", vm, "--socket", sock, "--tag", tag)
    except OrbError:
        c.root("kill", str(pid), check=False)
        raise
    data[key] = {"vm": vm, "tag": tag, "host_path": host_path, "socket": sock, "pid": pid, "readonly": readonly,
                 "mount": mount}
    _save_shares(data)
    if mount:
        progress(f"mounting at {mount}")
        c.guest(vm, f"mkdir -p {shlex.quote(mount)} && mount -t virtiofs {shlex.quote(tag)} {shlex.quote(mount)}",
                timeout=30)
    return {"vm": vm, "tag": tag, "host_path": host_path, "mount": mount}


def share_detach(vm, tag):
    data = _load_shares()
    key = f"{vm}:{tag}"
    entry = data.get(key)
    if entry and entry.get("mount"):
        c.guest(vm, f"umount {shlex.quote(entry['mount'])} 2>/dev/null || umount -l {shlex.quote(entry['mount'])} || true",
                check=False, timeout=30)
    else:
        c.guest(vm, f"grep -q ' virtiofs ' /proc/mounts && awk '$1==\"{tag}\"{{print $2}}' /proc/mounts | xargs -r umount -l",
                check=False, timeout=30)
    c.run("vm", "fs", "detach", vm, "--tag", tag, check=entry is None)
    if entry:
        c.root("kill", str(entry["pid"]), check=False)
        c.root("rm", "-f", entry["socket"], check=False)
        data.pop(key)
        _save_shares(data)
    return {"vm": vm, "detached": tag}


def shares_reap():
    """Drop share records whose VM is gone; kill their virtiofsd."""
    data = _load_shares()
    live = c.vms()
    changed = False
    for key, s in list(data.items()):
        if s["vm"] not in live:
            c.root("kill", str(s.get("pid", 0)), check=False)
            data.pop(key)
            changed = True
    if changed:
        _save_shares(data)


# ---- PCI devices (VFIO) -----------------------------------------------------

def pci_devices():
    base = Path("/sys/bus/pci/devices")
    names = _lspci_names()
    rows = []
    for dev in sorted(base.iterdir()):
        def rd(f):
            try:
                return (dev / f).read_text().strip()
            except OSError:
                return ""
        driver = os.path.basename(os.readlink(dev / "driver")) if (dev / "driver").exists() else ""
        group = os.path.basename(os.readlink(dev / "iommu_group")) if (dev / "iommu_group").exists() else ""
        rows.append({"bdf": dev.name, "vendor": rd("vendor"), "device": rd("device"), "class": rd("class"),
                     "driver": driver, "iommu_group": group, "description": names.get(dev.name[5:], ""),
                     "vfio_ready": driver == "vfio-pci"})
    return rows


def _lspci_names():
    try:
        out = subprocess.run(["lspci", "-mm"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    names = {}
    for line in out.splitlines():
        parts = shlex.split(line)
        if len(parts) >= 4:
            names[parts[0]] = f"{parts[2]} {parts[3]} ({parts[1]})"
    return names


def device_attach(vm, pci, dev_id=None):
    args = ["vm", "device", "attach", vm, "--pci", pci]
    if dev_id:
        args += ["--id", dev_id]
    return c.run_json(*args, "-o", "json") or {"vm": vm, "pci": pci}


def device_detach(vm, dev_id):
    c.run("vm", "device", "detach", vm, "--id", dev_id)
    return {"vm": vm, "detached": dev_id}


# ---- networks ---------------------------------------------------------------

def networks():
    rows = []
    for f in sorted(CNI_DIR.glob("*.conflist")):
        try:
            conf = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        plugins = conf.get("plugins") or []
        main = plugins[0] if plugins else {}
        ranges = ((main.get("ipam") or {}).get("ranges") or [[{}]])
        subnet = ranges[0][0] if ranges and ranges[0] else {}
        rows.append({"name": conf.get("name"), "file": f.name, "type": main.get("type"), "bridge": main.get("bridge"),
                     "subnet": subnet.get("subnet"), "gateway": subnet.get("gateway"), "mtu": main.get("mtu"),
                     "masquerade": main.get("ipMasq"), "plugins": [p.get("type") for p in plugins], "config": conf})
    used = {}
    for name, vm in c.vms().items():
        net = vm["config"].get("network") or (rows[0]["name"] if rows else "")
        used.setdefault(net, []).append(name)
    for r in rows:
        r["instances"] = used.get(r["name"], [])
    return rows


def bridges():
    proc = subprocess.run(["ip", "-j", "-d", "link", "show", "type", "bridge"], capture_output=True, text=True)
    addrs = {a["ifname"]: [f"{x['local']}/{x['prefixlen']}" for x in a.get("addr_info", []) if x.get("family") == "inet"]
             for a in json.loads(subprocess.run(["ip", "-j", "addr"], capture_output=True, text=True).stdout or "[]")}
    out = []
    for link in json.loads(proc.stdout or "[]"):
        out.append({"name": link["ifname"], "state": link.get("operstate"), "mac": link.get("address"),
                    "mtu": link.get("mtu"), "addresses": addrs.get(link["ifname"], [])})
    return out


def network_create(name, subnet, bridge=None, gateway=None, mtu=1500, masquerade=True):
    if not VOL_RE.match(name or ""):
        raise OrbError(f"invalid network name {name!r}")
    if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+/\d+", subnet or ""):
        raise OrbError("subnet must be CIDR, e.g. 10.89.0.0/16")
    if any(n["name"] == name for n in networks()):
        raise Conflict(f"network {name!r} exists")
    base = subnet.split("/")[0].rsplit(".", 1)[0]
    gateway = gateway or f"{base}.1"
    bridge = bridge or f"orb-{name}"[:15]
    conf = {"cniVersion": "1.0.0", "name": name, "plugins": [{
        "type": "bridge", "bridge": bridge, "mtu": int(mtu), "isGateway": True, "ipMasq": bool(masquerade),
        "hairpinMode": True,
        "ipam": {"type": "host-local", "ranges": [[{"subnet": subnet, "gateway": gateway}]],
                 "routes": [{"dst": "0.0.0.0/0"}]}}]}
    path = CNI_DIR / f"50-orb-{name}.conflist"
    c.root("tee", str(path), input=json.dumps(conf, indent=2))
    return {"network": name, "file": path.name, "bridge": bridge, "subnet": subnet, "gateway": gateway}


def network_rm(name):
    nets = {n["name"]: n for n in networks()}
    if name not in nets:
        raise NotFound(f"no network {name!r}")
    if nets[name]["instances"]:
        raise Conflict(f"network {name!r} is used by {', '.join(nets[name]['instances'])}")
    if not nets[name]["file"].startswith("50-orb-"):
        raise Conflict(f"{nets[name]['file']} was not created by orb; remove it by hand")
    c.root("rm", "-f", str(CNI_DIR / nets[name]["file"]))
    return {"removed": name}


# ---- host -------------------------------------------------------------------

def host_info():
    def meminfo():
        out = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            out[k] = int(v.split()[0]) * 1024
        return out

    mem = meminfo()
    du_root = shutil.disk_usage("/")
    try:
        du_cocoon = shutil.disk_usage(COCOON_ROOT)
    except OSError:
        du_cocoon = du_root
    version = c.run("version", check=False).stdout
    ch = subprocess.run(["cloud-hypervisor", "--version"], capture_output=True, text=True).stdout.strip()
    load = os.getloadavg()
    return {
        "hostname": os.uname().nodename, "kernel": os.uname().release, "cpus": os.cpu_count(),
        "load": load, "memory": {"total": mem["MemTotal"], "available": mem["MemAvailable"]},
        "disk": {"root": {"total": du_root.total, "free": du_root.free},
                 "cocoon": {"total": du_cocoon.total, "free": du_cocoon.free, "path": str(COCOON_ROOT)}},
        "cocoon": _parse_version(version), "cloud_hypervisor": ch, "kvm": os.path.exists("/dev/kvm"),
        "virtiofsd": os.path.exists(VIRTIOFSD), "uptime": float(Path("/proc/uptime").read_text().split()[0]),
    }


def _parse_version(text):
    out = {}
    for line in (text or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip().lower().replace(" ", "_")] = v.strip()
    return out


def doctor():
    proc = c.root("cocoon-check", check=False, timeout=120)
    lines = []
    # cocoon-check colours its output even when not on a TTY.
    text = re.sub(r"\x1b\[[0-9;]*m", "", proc.stdout + proc.stderr)
    for line in text.splitlines():
        m = re.match(r"\s*\[(PASS|WARN|FAIL|INFO|FIXED)\]\s*(.*)", line)
        if m:
            lines.append({"level": m.group(1), "message": m.group(2)})
        elif line.startswith("==>"):
            lines.append({"level": "SECTION", "message": line[3:].strip()})
    failed = sum(1 for l in lines if l["level"] == "FAIL")
    return {"ok": proc.returncode == 0 and not failed, "failed": failed, "checks": lines}


def kill_pid(pid):
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass

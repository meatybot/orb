# SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Root-side metrics sampler. Run as `sudo python3 -m orb.sampler INTERVAL`.

Prints one JSON object per interval on stdout:
{"t": epoch, "host": {...}, "vms": {id: {cpu_usec, rss, disk_r, disk_w, net_rx, net_tx}}}
Counters are cumulative; the server turns them into rates. Reads only, never mutates.
"""

import json
import os
import socket
import sys
import time
from pathlib import Path

RUN = Path(os.environ.get("COCOON_RUN_DIR", "/var/lib/cocoon/run")) / "cloudhypervisor"
CG = Path("/sys/fs/cgroup") / os.environ.get("COCOON_CGROUP_PARENT", "cocoon.slice")


def ch_get(sock, path):
    """GET from the Cloud Hypervisor API. CH keeps the connection open, so read by Content-Length."""
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(1.0)
    try:
        s.connect(str(sock))
        s.sendall(f"GET /api/v1/{path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                return None
            buf += chunk
        head, _, body = buf.partition(b"\r\n\r\n")
        status = head.split(b"\r\n", 1)[0].split()
        if len(status) < 2 or status[1] != b"200":
            return None
        length = None
        for line in head.split(b"\r\n")[1:]:
            k, _, v = line.partition(b":")
            if k.strip().lower() == b"content-length":
                length = int(v.strip())
        if length is None:
            return None
        while len(body) < length:
            chunk = s.recv(65536)
            if not chunk:
                break
            body += chunk
    finally:
        s.close()
    return json.loads(body[:length]) if body.strip() else None


def cpu_usec(vm_id):
    try:
        for line in (CG / f"vm-{vm_id}.scope" / "cpu.stat").read_text().splitlines():
            k, v = line.split()
            if k == "usage_usec":
                return int(v)
    except OSError:
        return None
    return None


def rss(pid):
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except OSError:
        return None
    return None


def sample_vm(vm_dir):
    vm_id = vm_dir.name
    out = {"cpu_usec": cpu_usec(vm_id)}
    try:
        pid = int((vm_dir / "ch.pid").read_text().strip())
        out["rss"] = rss(pid)
    except (OSError, ValueError):
        pass
    sock = vm_dir / "api.sock"
    if sock.exists():
        try:
            counters = ch_get(sock, "vm.counters") or {}
        except (OSError, ValueError):
            counters = {}
        dr = dw = rx = tx = 0
        for dev, vals in counters.items():
            dr += vals.get("read_bytes", 0)
            dw += vals.get("write_bytes", 0)
            rx += vals.get("rx_bytes", 0)
            tx += vals.get("tx_bytes", 0)
        out.update(disk_r=dr, disk_w=dw, net_rx=rx, net_tx=tx)
    return out


def host_sample():
    cpu = Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:]
    vals = list(map(int, cpu))
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
    mem = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, v = line.split(":", 1)
        if k in ("MemTotal", "MemAvailable"):
            mem[k] = int(v.split()[0]) * 1024
    return {"cpu_total": sum(vals), "cpu_idle": idle, "mem_total": mem.get("MemTotal"),
            "mem_available": mem.get("MemAvailable"), "load": os.getloadavg()}


def main():
    interval = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
    while True:
        vms = {}
        if RUN.exists():
            for d in RUN.iterdir():
                if d.is_dir():
                    vms[d.name] = sample_vm(d)
        try:
            sys.stdout.write(json.dumps({"t": time.time(), "host": host_sample(), "vms": vms}) + "\n")
            sys.stdout.flush()
        except BrokenPipeError:
            return
        time.sleep(interval)


if __name__ == "__main__":
    main()

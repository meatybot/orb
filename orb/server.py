# SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""orb API server: REST + SSE + WebSocket over aiohttp, serving the admin UI.

Run: `python -m orb.server --host 127.0.0.1 --port 8740`. Clients authenticate with
`Authorization: Bearer <token>` (or `?token=` for EventSource, WebSocket and downloads).
The token lives in $ORB_TOKEN or ~/.config/orb/token (created on first start, mode 0600).
"""

import argparse
import asyncio
import collections
import functools
import hmac
import io
import json
import logging
import os
import secrets
import shlex
import signal
import sys
import tarfile
import time
import traceback
import uuid
from pathlib import Path

from aiohttp import WSMsgType, web

from . import __version__, cocoon as c, core, firewall, host
from .cocoon import OrbError

log = logging.getLogger("orb.server")
TOKEN_FILE = Path(os.environ.get("ORB_TOKEN_FILE", Path.home() / ".config/orb/token"))
UI_DIR = Path(os.environ.get("ORB_UI_DIR", Path(__file__).resolve().parent.parent / "ui" / "dist"))
HISTORY = 300  # metric samples kept per series (10 min at 2 s)


def load_token():
    if os.environ.get("ORB_TOKEN"):
        return os.environ["ORB_TOKEN"]
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(token + "\n")
    TOKEN_FILE.chmod(0o600)
    return token


# ---- route registry ---------------------------------------------------------

ROUTES = []


def route(method, path, summary, *, group, task=False, body=None, query=None, kind="json"):
    """Register an API route. `body`/`query` describe parameters for the schema and API explorer:
    {name: (type, required, description)}. `task=True` runs the handler as a background task."""
    def deco(fn):
        ROUTES.append({"method": method, "path": path, "summary": summary, "group": group, "task": task,
                       "body": body or {}, "query": query or {}, "kind": kind, "fn": fn})
        return fn
    return deco


def P(type_, required=False, desc="", **extra):
    return {"type": type_, "required": required, "description": desc, **extra}


# ---- tasks and events -------------------------------------------------------

class Hub:
    """Fan-out of server events to SSE subscribers, plus the background task table."""

    def __init__(self):
        self.subscribers = set()
        self.tasks = collections.OrderedDict()

    def publish(self, kind, data):
        msg = {"type": kind, "time": time.time(), "data": data}
        for q in list(self.subscribers):
            if q.qsize() < 1000:
                q.put_nowait(msg)

    def task_view(self, t):
        return {k: v for k, v in t.items() if k != "future"}

    def start_task(self, op, target, fn, *args, **kwargs):
        tid = uuid.uuid4().hex[:12]
        t = {"id": tid, "op": op, "target": target, "status": "running", "created": time.time(),
             "finished": None, "log": [], "result": None, "error": None}
        self.tasks[tid] = t
        while len(self.tasks) > 200:
            self.tasks.popitem(last=False)
        loop = asyncio.get_running_loop()

        def progress(msg):
            loop.call_soon_threadsafe(self._progress, tid, str(msg))

        async def runner():
            self.publish("task", self.task_view(t))
            try:
                t["result"] = await asyncio.to_thread(functools.partial(fn, *args, progress=progress, **kwargs)
                                                      if _accepts_progress(fn) else functools.partial(fn, *args, **kwargs))
                t["status"] = "success"
            except OrbError as e:
                t["status"], t["error"] = "failure", str(e)
            except Exception as e:  # noqa: BLE001 - surface unexpected failures to the operator
                log.exception("task %s failed", op)
                t["status"], t["error"] = "failure", f"{type(e).__name__}: {e}"
            t["finished"] = time.time()
            self.publish("task", self.task_view(t))
            self.publish("inventory", {"reason": op, "target": target})

        t["future"] = asyncio.create_task(runner())
        return t

    def _progress(self, tid, msg):
        t = self.tasks.get(tid)
        if t is None:
            return
        t["log"].append({"time": time.time(), "message": msg})
        self.publish("task", self.task_view(t))


def _accepts_progress(fn):
    import inspect
    try:
        return "progress" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


# ---- metrics ----------------------------------------------------------------

class Metrics:
    """Runs the root sampler and keeps rate series per VM and for the host."""

    def __init__(self, hub, interval=2.0):
        self.hub = hub
        self.interval = interval
        self.prev = None
        self.host = collections.deque(maxlen=HISTORY)
        self.vms = collections.defaultdict(lambda: collections.deque(maxlen=HISTORY))
        self.proc = None

    async def run(self):
        pkg_root = str(Path(__file__).resolve().parent.parent)
        while True:
            try:
                self.proc = await asyncio.create_subprocess_exec(
                    # -B: never leave root-owned __pycache__ in the checkout.
                    "sudo", "-n", "env", f"PYTHONPATH={pkg_root}", sys.executable, "-B", "-m", "orb.sampler",
                    str(self.interval), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                while line := await self.proc.stdout.readline():
                    self.ingest(json.loads(line))
                await self.proc.wait()
            except (OSError, ValueError) as e:
                log.warning("metrics sampler: %s", e)
            await asyncio.sleep(5)

    def ingest(self, s):
        prev, self.prev = self.prev, s
        if prev is None:
            return
        dt = max(s["t"] - prev["t"], 1e-3)
        h, ph = s["host"], prev["host"]
        dtot = h["cpu_total"] - ph["cpu_total"]
        cpu = 100.0 * (1 - (h["cpu_idle"] - ph["cpu_idle"]) / dtot) if dtot > 0 else 0.0
        point = {"t": s["t"], "cpu": round(cpu, 2), "mem_used": h["mem_total"] - h["mem_available"],
                 "mem_total": h["mem_total"], "load": h["load"][0]}
        self.host.append(point)
        vm_points = {}
        for vid, v in s["vms"].items():
            pv = prev["vms"].get(vid)
            if not pv:
                continue
            def rate(k):
                a, b = v.get(k), pv.get(k)
                return max((a - b) / dt, 0.0) if a is not None and b is not None else None
            cpu_usec = rate("cpu_usec")
            p = {"t": s["t"], "cpu": round(cpu_usec / 1e4, 2) if cpu_usec is not None else None,
                 "rss": v.get("rss"), "disk_r": rate("disk_r"), "disk_w": rate("disk_w"),
                 "net_rx": rate("net_rx"), "net_tx": rate("net_tx")}
            self.vms[vid].append(p)
            vm_points[vid] = p
        for vid in list(self.vms):
            if vid not in s["vms"]:
                del self.vms[vid]
        self.hub.publish("metrics", {"host": point, "vms": vm_points})

    def stop(self):
        if self.proc and self.proc.returncode is None:
            # The sampler runs as root; ask sudo to forward the signal.
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass


# ---- request helpers --------------------------------------------------------

async def body_of(request):
    if not request.can_read_body:
        return {}
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise OrbError("request body must be JSON")
    if not isinstance(data, dict):
        raise OrbError("request body must be a JSON object")
    return data


def require(data, *names):
    missing = [n for n in names if data.get(n) in (None, "")]
    if missing:
        raise OrbError(f"missing field(s): {', '.join(missing)}")
    return [data[n] for n in names]


def blocking(fn, *args, **kwargs):
    return asyncio.to_thread(functools.partial(fn, *args, **kwargs))


def hub_of(request):
    return request.app["hub"]


def accepted(task):
    return web.json_response({"task": hub_task_view(task)}, status=202)


def hub_task_view(t):
    return {k: v for k, v in t.items() if k != "future"}


def as_task(request, op, target, fn, *args, **kwargs):
    return accepted(hub_of(request).start_task(op, target, fn, *args, **kwargs))


# ---- handlers: meta ---------------------------------------------------------

@route("GET", "/api/v1/info", "Server, host and cocoon information", group="Host")
async def info(request):
    data = await blocking(host.host_info)
    data["orb"] = __version__
    return data


@route("GET", "/api/v1/schema", "This API's route table (drives the API explorer)", group="Meta")
async def schema(request):
    return [{k: v for k, v in r.items() if k != "fn"} for r in ROUTES]


@route("GET", "/api/v1/doctor", "Run cocoon-check and report its findings", group="Host")
async def doctor(request):
    return await blocking(host.doctor)


@route("GET", "/api/v1/metrics", "Metric history for the host and every running VM", group="Host")
async def metrics(request):
    m = request.app["metrics"]
    return {"interval": m.interval, "host": list(m.host), "vms": {k: list(v) for k, v in m.vms.items()}}


@route("GET", "/api/v1/tasks", "Recent background tasks", group="Tasks")
async def tasks(request):
    return [hub_task_view(t) for t in reversed(hub_of(request).tasks.values())]


@route("GET", "/api/v1/tasks/{id}", "One task, with its progress log", group="Tasks")
async def task_get(request):
    t = hub_of(request).tasks.get(request.match_info["id"])
    if not t:
        raise c.NotFound("no such task")
    return hub_task_view(t)


# ---- handlers: instances ----------------------------------------------------

@route("GET", "/api/v1/instances", "List instances (orb sessions and plain cocoon VMs)", group="Instances")
async def instances(request):
    return await blocking(core.instances)


@route("POST", "/api/v1/instances", "Create an instance from a template, snapshot or image", group="Instances",
       task=True, body={
           "template": P("string", desc="clone this orb template"),
           "snapshot": P("string", desc="clone any snapshot by name or ID"),
           "image": P("string", desc="boot this image instead"),
           "name": P("string", desc="instance name; generated when empty"),
           "note": P("string", desc="what the instance is for"),
           "cpu": P("integer", desc="boot vCPUs (image only)"),
           "memory": P("string", desc="e.g. 4G (image only)"),
           "storage": P("string", desc="COW disk size, e.g. 30G (image only)"),
           "data_disks": P("array", desc="cocoon --data-disk specs: size=20G,name=x,fstype=ext4,mount=/mnt/x"),
           "options": P("object", desc="extra cocoon flags, e.g. {\"cpu-weight\":200,\"shared-memory\":true}"),
       })
async def instance_create(request):
    d = await body_of(request)
    if d.get("snapshot"):
        return as_task(request, "instance.clone", d.get("name") or d["snapshot"], core.clone_snapshot,
                       d["snapshot"], name=d.get("name"), note=d.get("note", ""), options=d.get("options"))
    return as_task(request, "instance.create", d.get("name") or d.get("template") or d.get("image") or "instance",
                   core.create, template=d.get("template"), image=d.get("image"), name=d.get("name"),
                   note=d.get("note", ""), cpu=d.get("cpu") or 2, memory=d.get("memory") or "4G",
                   storage=d.get("storage") or "30G", data_disks=d.get("data_disks") or [], options=d.get("options"))


@route("GET", "/api/v1/instances/{name}", "Instance details including the raw cocoon record", group="Instances")
async def instance_get(request):
    name = request.match_info["name"]
    view = await blocking(core.instance, name)
    # `vm list` omits hot-plugged devices; `vm inspect` carries them.
    inspect = await blocking(host.vm_inspect, name) or {}
    view["raw"] = inspect or view.get("raw")
    view["attached"] = inspect.get("attached_devices") or {}
    view["shares"] = [s for s in await blocking(host.shares) if s["vm"] == name]
    return view


@route("PATCH", "/api/v1/instances/{name}", "Update orb metadata (note, owner)", group="Instances",
       body={"note": P("string"), "owner": P("string")})
async def instance_patch(request):
    d = await body_of(request)
    name = request.match_info["name"]
    await blocking(c.vm, name)
    return await blocking(core.update_meta, name, note=d.get("note"), owner=d.get("owner"))


@route("DELETE", "/api/v1/instances/{name}", "Delete an instance and its checkpoints", group="Instances", task=True)
async def instance_delete(request):
    name = request.match_info["name"]
    return as_task(request, "instance.delete", name, _delete_instance, name)


def _delete_instance(name):
    out = core.remove(name)
    # virtiofsd processes outlive the VM; reap the share records whose VM is now gone.
    host.shares_reap()
    firewall.forget(name)
    return out


for verb, fn, summary, extra in (
        ("start", core.start, "Start (or resume a paused) instance", {}),
        ("stop", core.stop, "Stop an instance (ACPI, then SIGTERM/SIGKILL)",
         {"force": P("boolean", desc="skip graceful shutdown"), "timeout": P("integer", desc="ACPI timeout s")}),
        ("restart", core.restart, "Stop then start", {"force": P("boolean")}),
        ("pause", core.pause, "Hibernate: save memory and disk, stop, free RAM", {}),
        ("resume", core.resume, "Resume a paused instance where it stopped", {})):
    def make(verb=verb, fn=fn):
        async def handler(request):
            d = await body_of(request)
            name = request.match_info["name"]
            kwargs = {k: d[k] for k in ("force", "timeout") if k in d and verb in ("stop", "restart")}
            return as_task(request, f"instance.{verb}", name, fn, name, **kwargs)
        handler.__name__ = f"instance_{verb}"
        return handler
    route("POST", f"/api/v1/instances/{{name}}/{verb}", summary, group="Instances", task=True, body=extra)(make())


@route("POST", "/api/v1/instances/{name}/fork", "Clone a running instance, live state included", group="Instances",
       task=True, body={"name": P("string", desc="new instance name"), "note": P("string")})
async def instance_fork(request):
    d = await body_of(request)
    name = request.match_info["name"]
    return as_task(request, "instance.fork", name, _fork_with_firewall, name, new=d.get("name"), note=d.get("note"))


def _fork_with_firewall(name, new=None, note=None, progress=lambda _m: None):
    meta = core.fork(name, new=new, note=note, progress=progress)
    firewall.copy_policy(name, meta["name"])
    return meta


@route("POST", "/api/v1/instances/{name}/checkpoints", "Checkpoint memory and disk under a label",
       group="Instances", task=True, body={"label": P("string", True), "force": P("boolean", desc="overwrite")})
async def checkpoint_create(request):
    d = await body_of(request)
    (label,) = require(d, "label")
    name = request.match_info["name"]
    return as_task(request, "instance.checkpoint", name, core.checkpoint, name, label, force=bool(d.get("force")))


@route("POST", "/api/v1/instances/{name}/checkpoints/{label}/rollback", "Roll back to a checkpoint",
       group="Instances", task=True)
async def checkpoint_rollback(request):
    name, label = request.match_info["name"], request.match_info["label"]
    return as_task(request, "instance.rollback", name, core.rollback, name, label)


@route("DELETE", "/api/v1/instances/{name}/checkpoints/{label}", "Delete a checkpoint", group="Instances")
async def checkpoint_delete(request):
    return await blocking(core.checkpoint_rm, request.match_info["name"], request.match_info["label"])


@route("POST", "/api/v1/instances/{name}/restore", "Restore an instance to any of its snapshots",
       group="Instances", task=True, body={"snapshot": P("string", True)})
async def instance_restore(request):
    d = await body_of(request)
    (snap,) = require(d, "snapshot")
    name = request.match_info["name"]
    return as_task(request, "instance.restore", name, core.restore_snapshot, name, snap)


@route("POST", "/api/v1/instances/{name}/template", "Save the running instance as a template",
       group="Templates", task=True,
       body={"template": P("string", True), "note": P("string"), "force": P("boolean", desc="replace existing")})
async def instance_to_template(request):
    d = await body_of(request)
    (tpl,) = require(d, "template")
    name = request.match_info["name"]
    return as_task(request, "template.save", tpl, core.template_save, name, tpl, note=d.get("note", ""),
                   force=bool(d.get("force")))


@route("POST", "/api/v1/instances/{name}/exec", "Run a command and return its output", group="Instances",
       body={"command": P("string", True, "shell command, run under bash -lc"),
             "env": P("object", desc="extra environment"), "timeout": P("integer", desc="seconds, default 120"),
             "stdin": P("string", desc="text fed to stdin")})
async def instance_exec(request):
    d = await body_of(request)
    (cmd,) = require(d, "command")
    name = request.match_info["name"]
    args = ["vm", "exec"]
    if d.get("stdin") is not None:
        args.append("-i")
    for k, v in (d.get("env") or {}).items():
        args += ["-e", f"{k}={v}"]
    args += [name, "--", "bash", "-lc", cmd]
    started = time.time()
    try:
        proc = await blocking(c.run, *args, input=d.get("stdin"), check=False, timeout=int(d.get("timeout") or 120))
    except Exception as e:  # subprocess.TimeoutExpired
        raise OrbError(f"exec: {e}")
    return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": c.errors_from(proc.stderr)
            if proc.returncode and not proc.stdout else proc.stderr, "duration": round(time.time() - started, 3)}


@route("GET", "/api/v1/instances/{name}/logs", "Hypervisor log tail", group="Instances",
       query={"tail": P("integer", desc="lines, default 300")})
async def instance_logs(request):
    return await blocking(host.vm_logs, request.match_info["name"], int(request.query.get("tail", 300)))


@route("GET", "/api/v1/instances/{name}/metrics", "Metric history for one instance", group="Instances")
async def instance_metrics(request):
    vm = await blocking(c.vm, request.match_info["name"])
    m = request.app["metrics"]
    return {"interval": m.interval, "points": list(m.vms.get(vm["id"], []))}


@route("POST", "/api/v1/instances/{name}/nics", "Hot-plug a network interface and configure it in the guest",
       group="Network", task=True)
async def nic_add(request):
    name = request.match_info["name"]
    return as_task(request, "nic.add", name, _nic_then_firewall, host.nic_add, name)


@route("DELETE", "/api/v1/instances/{name}/nics/{tap}", "Unplug the last network interface",
       group="Network", task=True)
async def nic_remove(request):
    name, tap = request.match_info["name"], request.match_info["tap"]
    return as_task(request, "nic.remove", name, _nic_then_firewall, host.nic_remove, name, tap)


def _nic_then_firewall(fn, *args, progress=lambda _m: None):
    out = fn(*args, progress=progress)
    # New or removed addresses change which IPs the firewall dispatches on.
    firewall.apply()
    return out


# ---- handlers: firewall -----------------------------------------------------

RULE_DOC = ("array of {direction: in|out, action: accept|drop|reject, protocol: any|tcp|udp|icmp, "
            "ports: '22' | '80,443' | '8000-8100', remote: CIDR, comment, enabled}")


@route("GET", "/api/v1/firewall", "Firewall status and the live nftables ruleset", group="Firewall")
async def firewall_status(request):
    return await blocking(firewall.status)


@route("GET", "/api/v1/firewall/groups", "Firewall groups (rule presets) and the instances using them",
       group="Firewall")
async def firewall_groups(request):
    return await blocking(firewall.groups)


@route("POST", "/api/v1/firewall/groups", "Create a firewall group", group="Firewall",
       body={"name": P("string", True), "description": P("string"), "rules": P("array", desc=RULE_DOC)})
async def firewall_group_create(request):
    d = await body_of(request)
    (name,) = require(d, "name")
    return await blocking(firewall.group_save, name, d.get("description", ""), d.get("rules") or [], create=True)


@route("PUT", "/api/v1/firewall/groups/{group}", "Replace a group's description and rules", group="Firewall",
       body={"description": P("string"), "rules": P("array", True, RULE_DOC)})
async def firewall_group_update(request):
    d = await body_of(request)
    return await blocking(firewall.group_save, request.match_info["group"], d.get("description", ""),
                          d.get("rules") or [])


@route("DELETE", "/api/v1/firewall/groups/{group}", "Delete an unused firewall group", group="Firewall")
async def firewall_group_delete(request):
    return await blocking(firewall.group_rm, request.match_info["group"])


@route("GET", "/api/v1/instances/{name}/firewall", "An instance's firewall policy, effective rules and counters",
       group="Firewall")
async def instance_firewall(request):
    name = request.match_info["name"]
    await blocking(c.vm, name)
    pol = await blocking(firewall.policy, name)
    data = await blocking(firewall.load)
    return {**pol, "effective": firewall.effective_rules(pol, data), "counters": await blocking(firewall.counters, name)}


@route("PUT", "/api/v1/instances/{name}/firewall", "Update an instance's firewall policy (applied immediately)",
       group="Firewall", body={"enabled": P("boolean"), "default_in": P("string", desc="accept|drop|reject"),
                               "default_out": P("string", desc="accept|drop|reject"),
                               "groups": P("array", desc="group names, applied after the instance's own rules"),
                               "rules": P("array", desc=RULE_DOC)})
async def instance_firewall_update(request):
    d = await body_of(request)
    return await blocking(firewall.policy_save, request.match_info["name"], enabled=d.get("enabled"),
                          default_in=d.get("default_in"), default_out=d.get("default_out"),
                          groups_=d.get("groups"), rules=d.get("rules"))


@route("POST", "/api/v1/instances/{name}/reseed", "Force fresh guest entropy (and optionally machine-id)",
       group="Instances", body={"machine_id": P("boolean")})
async def instance_reseed(request):
    d = await body_of(request)
    return await blocking(host.vm_reseed, request.match_info["name"], bool(d.get("machine_id")))


# ---- handlers: files --------------------------------------------------------

@route("GET", "/api/v1/instances/{name}/files", "List a guest directory", group="Files",
       query={"path": P("string", desc="absolute guest path, default /root")})
async def files_list(request):
    name = request.match_info["name"]
    path = request.query.get("path") or "/root"
    if not path.startswith("/"):
        raise OrbError("path must be absolute")
    script = (f"cd {shlex.quote(path)} && find . -mindepth 1 -maxdepth 1 -printf '%f\\t%y\\t%s\\t%T@\\t%m\\t%u\\t%l\\n'")
    proc = await blocking(c.guest, name, script, check=False, timeout=30)
    if proc.returncode:
        raise c.NotFound(f"{path}: {proc.stderr.strip() or 'cannot list'}")
    entries = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        fname, typ, size, mtime, mode, user, target = parts[:7]
        entries.append({"name": fname, "type": {"d": "dir", "f": "file", "l": "link"}.get(typ, typ),
                        "size": int(size), "mtime": float(mtime), "mode": mode, "owner": user, "target": target})
    entries.sort(key=lambda e: (e["type"] != "dir", e["name"]))
    return {"path": path, "entries": entries}


@route("GET", "/api/v1/instances/{name}/files/download", "Download a guest file, or a directory as tar",
       group="Files", query={"path": P("string", True)}, kind="download")
async def files_download(request):
    name = request.match_info["name"]
    path = request.query.get("path", "")
    if not path.startswith("/"):
        raise OrbError("path must be absolute")
    is_dir = (await blocking(c.guest, name, f"test -d {shlex.quote(path)}", check=False)).returncode == 0
    parent, base = os.path.dirname(path.rstrip("/")) or "/", os.path.basename(path.rstrip("/")) or "root"
    script = (f"tar -C {shlex.quote(parent)} -cf - {shlex.quote(base)}" if is_dir else f"cat {shlex.quote(path)}")
    proc = await asyncio.create_subprocess_exec("sudo", "-n", "cocoon", "vm", "exec", name, "--", "bash", "-c", script,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    first = await proc.stdout.read(65536)
    if not first and await proc.wait() != 0:
        err = (await proc.stderr.read()).decode(errors="replace")
        raise c.NotFound(f"{path}: {err.strip() or 'cannot read'}")
    resp = web.StreamResponse(headers={
        "Content-Type": "application/x-tar" if is_dir else "application/octet-stream",
        "Content-Disposition": f'attachment; filename="{base}{".tar" if is_dir else ""}"'})
    await resp.prepare(request)
    await resp.write(first)
    while chunk := await proc.stdout.read(65536):
        await resp.write(chunk)
    await proc.wait()
    await resp.write_eof()
    return resp


@route("POST", "/api/v1/instances/{name}/files/upload", "Upload files into a guest directory (multipart)",
       group="Files", query={"path": P("string", True, "destination directory")}, kind="upload")
async def files_upload(request):
    name = request.match_info["name"]
    dest = request.query.get("path", "")
    if not dest.startswith("/"):
        raise OrbError("path must be absolute")
    reader = await request.multipart()
    buf = io.BytesIO()
    names = []
    with tarfile.open(fileobj=buf, mode="w") as tar:
        while part := await reader.next():
            if not part.filename:
                continue
            data = await part.read(decode=False)
            fname = os.path.basename(part.filename)
            info = tarfile.TarInfo(fname)
            info.size, info.mtime, info.mode = len(data), int(time.time()), 0o644
            tar.addfile(info, io.BytesIO(data))
            names.append(fname)
    if not names:
        raise OrbError("no files in upload")
    script = f"mkdir -p {shlex.quote(dest)} && tar -C {shlex.quote(dest)} --no-same-owner -xf -"
    await blocking(c.guest, name, script, input=buf.getvalue(), timeout=300)
    hub_of(request).publish("files", {"instance": name, "path": dest})
    return {"uploaded": names, "to": dest}


@route("POST", "/api/v1/instances/{name}/files/mkdir", "Create a guest directory", group="Files",
       body={"path": P("string", True)})
async def files_mkdir(request):
    (path,) = require(await body_of(request), "path")
    await blocking(c.guest, request.match_info["name"], f"mkdir -p {shlex.quote(path)}", timeout=30)
    return {"created": path}


@route("DELETE", "/api/v1/instances/{name}/files", "Delete a guest file or directory", group="Files",
       query={"path": P("string", True)})
async def files_delete(request):
    path = request.query.get("path", "")
    if path in ("", "/") or not path.startswith("/"):
        raise OrbError("refusing to delete that path")
    await blocking(c.guest, request.match_info["name"], f"rm -rf -- {shlex.quote(path)}", timeout=60)
    return {"deleted": path}


# ---- handlers: templates ----------------------------------------------------

@route("GET", "/api/v1/templates", "List templates", group="Templates")
async def templates(request):
    return await blocking(core.templates)


@route("DELETE", "/api/v1/templates/{name}", "Delete a template", group="Templates")
async def template_delete(request):
    return await blocking(core.template_rm, request.match_info["name"])


# ---- handlers: images -------------------------------------------------------

@route("GET", "/api/v1/images", "List local images", group="Images")
async def images(request):
    return await blocking(host.images)


@route("POST", "/api/v1/images", "Pull an OCI image or a cloud image URL", group="Images", task=True,
       body={"ref": P("string", True, "registry ref or http(s) URL"), "force": P("boolean")})
async def image_pull(request):
    d = await body_of(request)
    (ref,) = require(d, "ref")
    return as_task(request, "image.pull", ref, host.image_pull, ref, force=bool(d.get("force")))


@route("POST", "/api/v1/images/import", "Import a qcow2/tar file that already sits on the host", group="Images",
       task=True, body={"name": P("string", True), "path": P("string", True, "absolute host path")})
async def image_import(request):
    name, path = require(await body_of(request), "name", "path")
    return as_task(request, "image.import", name, host.image_import, name, path)


@route("GET", "/api/v1/images/{ref:.+}/inspect", "Image details", group="Images")
async def image_inspect(request):
    return await blocking(host.image_inspect, request.match_info["ref"])


@route("DELETE", "/api/v1/images/{ref:.+}", "Delete an image", group="Images")
async def image_delete(request):
    return await blocking(host.image_rm, request.match_info["ref"])


# ---- handlers: snapshots ----------------------------------------------------

@route("GET", "/api/v1/snapshots", "List every cocoon snapshot", group="Snapshots")
async def snapshots(request):
    return await blocking(host.snapshots)


@route("POST", "/api/v1/snapshots", "Snapshot a running instance under any name", group="Snapshots", task=True,
       body={"instance": P("string", True), "name": P("string", True), "description": P("string")})
async def snapshot_create(request):
    d = await body_of(request)
    inst, name = require(d, "instance", "name")
    return as_task(request, "snapshot.save", name, host.snapshot_save, inst, name, d.get("description", ""))


@route("GET", "/api/v1/snapshots/{ref:.+}/inspect", "Snapshot details", group="Snapshots")
async def snapshot_inspect(request):
    return await blocking(host.snapshot_inspect, request.match_info["ref"])


@route("POST", "/api/v1/snapshots/export", "Export a snapshot to a host path", group="Snapshots", task=True,
       body={"snapshot": P("string", True), "dest": P("string", True, "absolute host path"),
             "gzip": P("boolean"), "to_dir": P("boolean", desc="write a directory envelope instead of a tar")})
async def snapshot_export(request):
    d = await body_of(request)
    snap, dest = require(d, "snapshot", "dest")
    return as_task(request, "snapshot.export", snap, host.snapshot_export, snap, dest, gzip=bool(d.get("gzip")),
                   to_dir=bool(d.get("to_dir")))


@route("POST", "/api/v1/snapshots/import", "Import a snapshot archive from a host path", group="Snapshots",
       task=True, body={"path": P("string", True), "name": P("string"), "description": P("string")})
async def snapshot_import(request):
    d = await body_of(request)
    (path,) = require(d, "path")
    return as_task(request, "snapshot.import", path, host.snapshot_import, path, d.get("name"), d.get("description"))


@route("DELETE", "/api/v1/snapshots/{ref:.+}", "Delete a snapshot", group="Snapshots")
async def snapshot_delete(request):
    return await blocking(host.snapshot_rm, request.match_info["ref"])


@route("POST", "/api/v1/gc", "Garbage-collect blobs and, optionally, LRU-evict snapshots", group="Snapshots",
       task=True, body={"snapshot": P("boolean", desc="also evict snapshots"), "keep": P("integer"),
                        "age": P("string", desc="e.g. 720h"), "size": P("string", desc="e.g. 100GB"),
                        "dry_run": P("boolean")})
async def gc(request):
    d = await body_of(request)
    return as_task(request, "gc", "host", host.gc, snapshot=bool(d.get("snapshot")), keep=d.get("keep"),
                   age=d.get("age"), size=d.get("size"), dry_run=bool(d.get("dry_run")))


# ---- handlers: storage ------------------------------------------------------

@route("GET", "/api/v1/volumes", "List volumes (raw disk files) and where they are attached", group="Storage")
async def volumes(request):
    return await blocking(host.volumes)


@route("POST", "/api/v1/volumes", "Create a volume", group="Storage",
       body={"name": P("string", True), "size": P("string", True, "e.g. 10G"),
             "fstype": P("string", desc="ext4 (default), xfs or none")})
async def volume_create(request):
    d = await body_of(request)
    name, size = require(d, "name", "size")
    return await blocking(host.volume_create, name, size, d.get("fstype", "ext4"))


@route("POST", "/api/v1/volumes/{name}/resize", "Grow a detached volume (and its ext4 filesystem)",
       group="Storage", body={"size": P("string", True)})
async def volume_resize(request):
    (size,) = require(await body_of(request), "size")
    return await blocking(host.volume_resize, request.match_info["name"], size)


@route("POST", "/api/v1/volumes/{name}/clone", "Copy a volume (reflink when the filesystem supports it)",
       group="Storage", body={"name": P("string", True, "new volume name")})
async def volume_clone(request):
    (new,) = require(await body_of(request), "name")
    return await blocking(host.volume_clone, request.match_info["name"], new)


@route("DELETE", "/api/v1/volumes/{name}", "Delete a detached volume", group="Storage")
async def volume_delete(request):
    return await blocking(host.volume_rm, request.match_info["name"])


@route("POST", "/api/v1/instances/{name}/disks", "Hot-attach a volume or raw disk file", group="Storage",
       body={"volume": P("string", desc="orb volume name"), "path": P("string", desc="or an absolute host path"),
             "name": P("string", desc="guest /dev/disk/by-id/virtio-<name>"), "readonly": P("boolean"),
             "directio": P("string", desc="auto|on|off")})
async def disk_attach(request):
    d = await body_of(request)
    return await blocking(host.disk_attach, request.match_info["name"], volume=d.get("volume"), path=d.get("path"),
                          name=d.get("name"), readonly=bool(d.get("readonly")), directio=d.get("directio") or "auto")


@route("DELETE", "/api/v1/instances/{name}/disks/{disk}", "Detach a hot-attached disk", group="Storage")
async def disk_detach(request):
    return await blocking(host.disk_detach, request.match_info["name"], request.match_info["disk"])


@route("GET", "/api/v1/shares", "List host directory shares (virtiofs)", group="Storage")
async def shares(request):
    return await blocking(host.shares)


@route("POST", "/api/v1/instances/{name}/shares", "Share a host directory into the guest over virtiofs",
       group="Storage", task=True,
       body={"host_path": P("string", True), "tag": P("string"), "readonly": P("boolean"),
             "mount": P("string", desc="guest mount point; mounted immediately when set")})
async def share_attach(request):
    d = await body_of(request)
    (path,) = require(d, "host_path")
    name = request.match_info["name"]
    return as_task(request, "share.attach", name, host.share_attach, name, path, tag=d.get("tag"),
                   readonly=bool(d.get("readonly")), mount=d.get("mount"))


@route("DELETE", "/api/v1/instances/{name}/shares/{tag}", "Unmount and detach a share", group="Storage")
async def share_detach(request):
    return await blocking(host.share_detach, request.match_info["name"], request.match_info["tag"])


# ---- handlers: network and devices -----------------------------------------

@route("GET", "/api/v1/networks", "CNI networks and the instances on them", group="Network")
async def networks(request):
    return await blocking(host.networks)


@route("POST", "/api/v1/networks", "Create a CNI bridge network", group="Network",
       body={"name": P("string", True), "subnet": P("string", True, "CIDR"), "gateway": P("string"),
             "bridge": P("string"), "mtu": P("integer"), "masquerade": P("boolean", desc="NAT to the host uplink")})
async def network_create(request):
    d = await body_of(request)
    name, subnet = require(d, "name", "subnet")
    return await blocking(host.network_create, name, subnet, bridge=d.get("bridge"), gateway=d.get("gateway"),
                          mtu=d.get("mtu") or 1500, masquerade=d.get("masquerade", True))


@route("DELETE", "/api/v1/networks/{name}", "Delete an orb-created network", group="Network")
async def network_delete(request):
    return await blocking(host.network_rm, request.match_info["name"])


@route("GET", "/api/v1/bridges", "Host bridge devices (for bridge-mode instances)", group="Network")
async def bridges(request):
    return await blocking(host.bridges)


@route("GET", "/api/v1/devices", "Host PCI devices and their VFIO readiness", group="Devices")
async def devices(request):
    return await blocking(host.pci_devices)


@route("POST", "/api/v1/instances/{name}/devices", "Pass a VFIO PCI device through", group="Devices",
       body={"pci": P("string", True, "BDF, e.g. 0000:01:00.0"), "id": P("string")})
async def device_attach(request):
    d = await body_of(request)
    (pci,) = require(d, "pci")
    return await blocking(host.device_attach, request.match_info["name"], pci, d.get("id"))


@route("DELETE", "/api/v1/instances/{name}/devices/{id}", "Detach a passthrough device", group="Devices")
async def device_detach(request):
    return await blocking(host.device_detach, request.match_info["name"], request.match_info["id"])


# ---- streaming endpoints ----------------------------------------------------

async def events(request):
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
                                       "X-Accel-Buffering": "no"})
    await resp.prepare(request)
    q = asyncio.Queue()
    hub = hub_of(request)
    hub.subscribers.add(q)
    try:
        await resp.write(b": connected\n\n")
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), timeout=15)
                await resp.write(f"event: {msg['type']}\ndata: {json.dumps(msg)}\n\n".encode())
            except asyncio.TimeoutError:
                await resp.write(b": ping\n\n")
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        hub.subscribers.discard(q)
    return resp


async def terminal(request):
    """Interactive guest shell: `cocoon vm exec -i` running `script` for a real PTY inside the guest.
    Client frames: text = keystrokes; JSON {"resize":[cols,rows]} adjusts the PTY."""
    name = request.match_info["name"]
    cols, rows = int(request.query.get("cols", 120)), int(request.query.get("rows", 32))
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4 << 20)
    await ws.prepare(request)
    inner = (f"stty rows {rows} cols {cols}; printf '\\033]6973;%s\\007' \"$(tty)\"; "
             "export TERM=xterm-256color; cd ~; exec bash -l")
    proc = await asyncio.create_subprocess_exec(
        "sudo", "-n", "cocoon", "vm", "exec", "-i", "-e", "TERM=xterm-256color", name, "--",
        "/usr/bin/script", "-qfc", inner, "/dev/null",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    tty = {"path": None}
    marker = b"\x1b]6973;"

    async def pump():
        pending = b""
        while chunk := await proc.stdout.read(65536):
            if tty["path"] is None:
                pending += chunk
                i = pending.find(marker)
                if i < 0:
                    if len(pending) > 4096:
                        await ws.send_bytes(pending)
                        pending = b""
                    continue
                j = pending.find(b"\x07", i)
                if j < 0:
                    continue
                tty["path"] = pending[i + len(marker):j].decode(errors="replace")
                chunk, pending = pending[:i] + pending[j + 1:], b""
            if chunk and not ws.closed:
                await ws.send_bytes(chunk)
        if not ws.closed:
            await ws.send_str(json.dumps({"exit": await proc.wait()}))
            await ws.close()

    reader = asyncio.create_task(pump())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT and msg.data.startswith('{"resize"'):
                try:
                    cols, rows = json.loads(msg.data)["resize"]
                except (ValueError, KeyError, TypeError):
                    continue
                if tty["path"]:
                    await blocking(c.guest, name, f"stty -F {shlex.quote(tty['path'])} rows {int(rows)} cols {int(cols)}"
                                   f" && pkill -WINCH -t {shlex.quote(tty['path'].removeprefix('/dev/'))}",
                                   check=False, timeout=10)
            elif msg.type in (WSMsgType.TEXT, WSMsgType.BINARY):
                data = msg.data.encode() if isinstance(msg.data, str) else msg.data
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.write(data)
                    await proc.stdin.drain()
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        if proc.returncode is None:
            try:
                proc.stdin.close()
                proc.terminate()
            except ProcessLookupError:
                pass
        reader.cancel()
    return ws


async def console(request):
    """Serial console relay: `cocoon vm console` under a host PTY."""
    import fcntl
    import pty
    import struct
    import termios

    name = request.match_info["name"]
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("sudo", ["sudo", "-n", "cocoon", "vm", "console", name])
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()

    def readable():
        try:
            queue.put_nowait(os.read(fd, 65536))
        except OSError:
            queue.put_nowait(b"")

    loop.add_reader(fd, readable)

    async def pump():
        while data := await queue.get():
            if not ws.closed:
                await ws.send_bytes(data)
        if not ws.closed:
            await ws.close()

    task = asyncio.create_task(pump())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT and msg.data.startswith('{"resize"'):
                try:
                    cols, rows = json.loads(msg.data)["resize"]
                    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", int(rows), int(cols), 0, 0))
                except (ValueError, KeyError, TypeError, OSError):
                    pass
            elif msg.type in (WSMsgType.TEXT, WSMsgType.BINARY):
                data = msg.data.encode() if isinstance(msg.data, str) else msg.data
                # ^] starts cocoon's escape sequence and would detach the relay; never forward it.
                os.write(fd, data.replace(b"\x1d", b""))
    finally:
        loop.remove_reader(fd)
        task.cancel()
        # Closing the PTY master hangs up the session; sudo relays SIGHUP to cocoon as root.
        # Never block the event loop waiting for it: reap in a thread.
        os.close(fd)
        asyncio.create_task(asyncio.to_thread(_reap, pid))
    return ws


def _reap(pid, grace=5.0):
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        try:
            done, _ = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return
        if done:
            return
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except (ProcessLookupError, ChildProcessError):
        pass


async def logs_follow(request):
    """Follow the hypervisor log as SSE."""
    name = request.match_info["name"]
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
    await resp.prepare(request)
    proc = await asyncio.create_subprocess_exec("sudo", "-n", "cocoon", "vm", "logs", "-f", "--tail", "200", name,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        while line := await proc.stdout.readline():
            await resp.write(f"data: {json.dumps(line.decode(errors='replace').rstrip())}\n\n".encode())
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        if proc.returncode is None:
            proc.terminate()
    return resp


STREAMS = [
    {"method": "GET", "path": "/api/v1/events", "summary": "Server-sent events: task, inventory, metrics",
     "group": "Meta", "kind": "sse", "fn": events},
    {"method": "GET", "path": "/api/v1/instances/{name}/terminal", "summary": "WebSocket guest shell (PTY)",
     "group": "Instances", "kind": "websocket", "fn": terminal},
    {"method": "GET", "path": "/api/v1/instances/{name}/console", "summary": "WebSocket serial console",
     "group": "Instances", "kind": "websocket", "fn": console},
    {"method": "GET", "path": "/api/v1/instances/{name}/logs/follow", "summary": "Follow hypervisor log (SSE)",
     "group": "Instances", "kind": "sse", "fn": logs_follow},
]


# ---- app wiring -------------------------------------------------------------

def json_handler(fn):
    @functools.wraps(fn)
    async def wrapper(request):
        out = await fn(request)
        return out if isinstance(out, web.StreamResponse) else web.json_response(out)
    return wrapper


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except OrbError as e:
        return web.json_response({"error": str(e)}, status=e.status)
    except web.HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        log.error("unhandled error on %s %s\n%s", request.method, request.path, traceback.format_exc())
        return web.json_response({"error": f"{type(e).__name__}: {e}"}, status=500)


def make_auth(token, allowed_origins):
    @web.middleware
    async def auth(request, handler):
        origin = request.headers.get("Origin")
        cors = {}
        if origin and (origin in allowed_origins or "*" in allowed_origins):
            cors = {"Access-Control-Allow-Origin": origin, "Vary": "Origin",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type",
                    "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS"}
        if request.method == "OPTIONS":
            return web.Response(status=204, headers=cors)
        if request.path.startswith("/api/") and request.path != "/api/v1/ping":
            got = request.headers.get("Authorization", "").removeprefix("Bearer ").strip() \
                or request.query.get("token", "")
            if not hmac.compare_digest(got.encode(), token.encode()):
                return web.json_response({"error": "unauthorized"}, status=401, headers=cors)
        resp = await handler(request)
        if not resp.prepared:
            resp.headers.update(cors)
        return resp
    return auth


async def ping(request):
    return web.json_response({"ok": True, "service": "orb", "version": __version__})


async def ui_index(request):
    index = UI_DIR / "index.html"
    if not index.exists():
        return web.Response(text="orb UI not built: run `npm run build` in ui/", status=503)
    return web.FileResponse(index, headers={"Cache-Control": "no-cache"})


def build_app(token, allowed_origins=(), metrics_interval=2.0, run_metrics=True):
    app = web.Application(middlewares=[make_auth(token, set(allowed_origins)), errors], client_max_size=1 << 30)
    hub = Hub()
    app["hub"] = hub
    app["metrics"] = Metrics(hub, metrics_interval)
    app.router.add_get("/api/v1/ping", ping)
    for r in ROUTES:
        app.router.add_route(r["method"], r["path"], json_handler(r["fn"]))
    for s in STREAMS:
        app.router.add_get(s["path"], s["fn"])
        ROUTES.append({k: v for k, v in s.items()} | {"task": False, "body": {}, "query": {}})
    if (UI_DIR / "assets").exists():
        app.router.add_static("/assets/", UI_DIR / "assets", append_version=False)
    app.router.add_get("/{tail:(?!api/).*}", ui_index)

    async def on_start(app):
        if run_metrics:
            app["metrics_task"] = asyncio.create_task(app["metrics"].run())
        app["inventory_task"] = asyncio.create_task(watch_inventory(hub))
        # Rules live in host nftables, which a reboot clears; re-apply the saved policy at start.
        try:
            await blocking(firewall.apply)
        except OrbError as e:
            log.error("firewall: could not apply saved rules: %s", e)

    async def on_stop(app):
        for key in ("metrics_task", "inventory_task"):
            if key in app:
                app[key].cancel()
        app["metrics"].stop()

    app.on_startup.append(on_start)
    app.on_cleanup.append(on_stop)
    return app


async def watch_inventory(hub):
    """Publish an inventory event whenever cocoon's VM state changes, even when changed outside orb."""
    while True:
        try:
            proc = await asyncio.create_subprocess_exec(
                "sudo", "-n", "cocoon", "vm", "status", "--event", "--format", "json", "-n", "2",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            while line := await proc.stdout.readline():
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                vm = ev.get("vm") or {}
                hub.publish("inventory", {"reason": f"vm.{ev.get('event', 'changed').lower()}",
                                          "target": (vm.get("config") or {}).get("name"), "state": vm.get("state")})
            await proc.wait()
        except OSError as e:
            log.warning("status watcher: %s", e)
        await asyncio.sleep(3)


def main():
    p = argparse.ArgumentParser(prog="orb-server", description="orb API server and admin UI")
    p.add_argument("--host", default=os.environ.get("ORB_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("ORB_PORT", "8740")))
    p.add_argument("--allow-origin", action="append", default=[],
                   help="CORS origin allowed to call the API (repeatable); the bundled UI needs none")
    p.add_argument("--print-token", action="store_true", help="print the API token and exit")
    args = p.parse_args()
    token = load_token()
    if args.print_token:
        print(token)
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if c.run("version", check=False).returncode != 0:
        sys.exit("orb-server: `sudo -n cocoon` does not work for this user; passwordless sudo is required")
    log.info("orb %s on http://%s:%d (token in %s)", __version__, args.host, args.port,
             "$ORB_TOKEN" if os.environ.get("ORB_TOKEN") else TOKEN_FILE)
    if args.host not in ("127.0.0.1", "::1", "localhost"):
        log.warning("listening on %s without TLS: put a TLS reverse proxy in front for remote access", args.host)
    web.run_app(build_app(token, args.allow_origin), host=args.host, port=args.port, print=None,
                access_log=None)


if __name__ == "__main__":
    main()

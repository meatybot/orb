# SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Thin wrapper around the `cocoon` CLI. Every privileged call goes through `sudo -n`."""

import json
import os
import subprocess

SUDO = ["sudo", "-n"]


class OrbError(Exception):
    """A failure with a message fit for an end user. `status` maps it onto HTTP."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class NotFound(OrbError):
    def __init__(self, message):
        super().__init__(message, status=404)


class Conflict(OrbError):
    def __init__(self, message):
        super().__init__(message, status=409)


def errors_from(stderr):
    """Cocoon logs JSON lines on stderr; keep the human messages of warnings and errors."""
    lines = []
    for line in (stderr or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            lines.append(line)
            continue
        if isinstance(rec, dict) and rec.get("level") in ("error", "fatal", "warn"):
            lines.append(rec.get("message", line))
    text = "\n".join(lines) or (stderr or "").strip()
    return text.removeprefix("Error: ")


def run(*args, input=None, check=True, timeout=None):
    """Run `cocoon ARGS`. Text mode unless `input` is bytes."""
    binary = isinstance(input, bytes)
    proc = subprocess.run([*SUDO, "cocoon", *args], input=input, capture_output=True,
                          text=not binary, timeout=timeout)
    if check and proc.returncode != 0:
        stderr = proc.stderr.decode(errors="replace") if binary else proc.stderr
        msg = errors_from(stderr) or f"exit {proc.returncode}"
        status = 404 if "not found" in msg.lower() else 409 if "in use" in msg.lower() else 400
        raise OrbError(f"cocoon {' '.join(args[:2])}: {msg}", status=status)
    return proc


def run_json(*args, timeout=None):
    out = run(*args, timeout=timeout).stdout.strip()
    return json.loads(out) if out else None


def root(*argv, input=None, check=True, timeout=None):
    """Run an arbitrary host command as root (host-side helpers: virtiofsd, ip, qemu-img...)."""
    binary = isinstance(input, bytes)
    proc = subprocess.run([*SUDO, *argv], input=input, capture_output=True, text=not binary, timeout=timeout)
    if check and proc.returncode != 0:
        stderr = proc.stderr.decode(errors="replace") if binary else proc.stderr
        raise OrbError(f"{os.path.basename(argv[0])}: {stderr.strip() or f'exit {proc.returncode}'}")
    return proc


def popen(*args, **kw):
    """Start `cocoon ARGS` as a long-running process (exec streams, logs -f)."""
    return subprocess.Popen([*SUDO, "cocoon", *args], **kw)


# ---- read models -----------------------------------------------------------

def vms():
    return {vm["config"]["name"]: vm for vm in run_json("vm", "list", "-o", "json") or []}


def vm(name):
    found = vms().get(name)
    if found is None:
        raise NotFound(f"no instance named {name!r}")
    return found


def snapshots():
    return {s["name"]: s for s in run_json("snapshot", "list", "-o", "json") or []}


def images():
    return run_json("image", "list", "-o", "json") or []


def guest(name, script, input=None, check=True, timeout=None):
    """Run a bash script inside a VM through cocoon-agent."""
    proc = run("vm", "exec", *(["-i"] if input is not None else []), name, "--", "bash", "-c", script,
               input=input, check=False, timeout=timeout)
    if check and proc.returncode != 0:
        out = proc.stdout if isinstance(proc.stdout, str) else proc.stdout.decode(errors="replace")
        err = proc.stderr if isinstance(proc.stderr, str) else proc.stderr.decode(errors="replace")
        raise OrbError(f"guest command failed in {name} (exit {proc.returncode}):\n{out}{err}".rstrip())
    return proc


def ip_of(record):
    nets = record.get("network_configs") or []
    for nic in nets:
        ip = (nic.get("network") or {}).get("ip")
        if ip:
            return ip
    return None

# SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""orb command-line interface. Mutating commands print JSON on stdout; errors go to stderr, exit 1."""

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from . import __version__, cocoon as c, core
from .cocoon import OrbError


def emit(obj):
    print(json.dumps(obj, indent=2))


def gib(n):
    return f"{n / 2**30:g}G" if n else "-"


def cmd_templates(a):
    rows = core.templates()
    if a.json:
        return emit(rows)
    if not rows:
        return print("no templates (save one with: orb template save <session> <name>)")
    print(f"{'TEMPLATE':32} {'CPU':>3} {'MEM':>5} {'DISK':>5}  {'CREATED':19}  NOTE")
    for r in rows:
        print(f"{r['name']:32} {r['cpu']:>3} {gib(r['memory']):>5} {gib(r['storage']):>5}  "
              f"{r['created'][:19].replace('T', ' ')}  {r['note'] or ''}")


def cmd_ls(a):
    rows = core.instances()
    if a.mine:
        rows = [r for r in rows if r["owner"] == core.owner()]
    if a.json:
        return emit(rows)
    if not rows:
        return print("no sessions")
    print(f"{'SESSION':28} {'STATE':8} {'IP':12} {'FROM':30} {'OWNER':12} CHECKPOINTS")
    for r in rows:
        origin = r["template"] or r["image"] or "-"
        print(f"{r['name']:28} {r['state']:8} {r['ip'] or '-':12} {origin[:30]:30} "
              f"{(r['owner'] or '-')[:12]:12} {','.join(r['checkpoints']) or '-'}")


def cmd_exec(a):
    argv = a.command[1:] if a.command and a.command[0] == "--" else a.command
    if not argv:
        raise OrbError("missing command")
    if len(argv) == 1:
        argv = ["bash", "-lc", argv[0]]
    flags = ["-i"] if a.interactive else []
    for e in a.env or []:
        flags += ["-e", e]
    os.execvp("sudo", [*c.SUDO, "cocoon", "vm", "exec", *flags, a.session, "--", *argv])


def cmd_push(a):
    src = Path(a.local).resolve()
    if not src.exists():
        raise OrbError(f"{src} does not exist")
    excludes = [f"--exclude={x}" for x in a.exclude or []]
    tar = subprocess.Popen(["tar", "-C", str(src.parent), *excludes, "-cf", "-", src.name], stdout=subprocess.PIPE)
    dest = shlex.quote(a.remote)
    proc = c.popen("vm", "exec", "-i", a.session, "--", "bash", "-c",
                   f"mkdir -p {dest} && tar -C {dest} --no-same-owner -xf -",
                   stdin=tar.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    tar.stdout.close()
    _, err = proc.communicate()
    if tar.wait() != 0 or proc.returncode != 0:
        raise OrbError(f"push failed: {err.decode(errors='replace')}")
    emit({"pushed": str(src), "to": f"{a.session}:{a.remote.rstrip('/')}/{src.name}"})


def cmd_pull(a):
    remote = a.remote.rstrip("/")
    parent, base = os.path.dirname(remote) or "/", os.path.basename(remote)
    Path(a.local).mkdir(parents=True, exist_ok=True)
    src = c.popen("vm", "exec", a.session, "--", "bash", "-c", f"tar -C {shlex.quote(parent)} -cf - {shlex.quote(base)}",
                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    untar = subprocess.run(["tar", "-C", a.local, "-xf", "-"], stdin=src.stdout, capture_output=True)
    src.stdout.close()
    err = src.stderr.read().decode(errors="replace")
    if src.wait() != 0 or untar.returncode != 0:
        raise OrbError(f"pull failed: {err}{untar.stderr.decode(errors='replace')}")
    emit({"pulled": f"{a.session}:{remote}", "to": str(Path(a.local).resolve() / base)})


def main(argv=None):
    p = argparse.ArgumentParser(prog="orb", description=core.__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"orb {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("templates", help="list templates")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_templates)

    t = sub.add_parser("template", help="save or remove templates").add_subparsers(dest="tcmd", required=True)
    s = t.add_parser("save", help="snapshot a running session as a template (session keeps running)")
    s.add_argument("session")
    s.add_argument("template")
    s.add_argument("--note")
    s.add_argument("--force", action="store_true", help="replace an existing template of that name")
    s.set_defaults(fn=lambda a: emit(core.template_save(a.session, a.template, a.note or "", a.force)))
    s = t.add_parser("rm", help="delete templates")
    s.add_argument("templates", nargs="+")
    s.set_defaults(fn=lambda a: emit([core.template_rm(x) for x in a.templates]))

    s = sub.add_parser("new", help="start a session from a template (clone) or a fresh image")
    s.add_argument("template", nargs="?")
    s.add_argument("--name")
    s.add_argument("--note")
    s.add_argument("--image", help=f"boot a fresh VM from this OCI image (default {core.DEFAULT_IMAGE})")
    s.add_argument("--cpu", type=int, default=2)
    s.add_argument("--memory", default="4G")
    s.add_argument("--storage", default="30G")
    s.add_argument("--data-disk", action="append", metavar="SPEC", default=[],
                   help="extra disk, cocoon syntax: size=20G,name=docker,fstype=ext4 (repeatable; guest sees "
                        "/dev/disk/by-id/virtio-<name>). Needed for Docker: the root fs is overlayfs")
    s.add_argument("--shared-memory", action="store_true",
                   help="allow host directory shares later (virtiofs); image sessions only")
    s.set_defaults(fn=lambda a: emit(core.create(
        template=a.template, image=None if a.template else (a.image or core.DEFAULT_IMAGE), name=a.name,
        note=a.note or "", cpu=a.cpu, memory=a.memory, storage=a.storage, data_disks=a.data_disk,
        options={"no-balloon": not a.template or None, "shared-memory": a.shared_memory or None})))

    s = sub.add_parser("ls", help="list sessions")
    s.add_argument("--json", action="store_true")
    s.add_argument("--mine", action="store_true", help=f"only sessions owned by $ORB_OWNER ({core.owner()})")
    s.set_defaults(fn=cmd_ls)

    s = sub.add_parser("rm", help="delete sessions with their checkpoints")
    s.add_argument("sessions", nargs="+")
    s.set_defaults(fn=lambda a: emit({"removed": [core.remove(x)["removed"] for x in a.sessions]}))

    for verb, fn, hlp in (("pause", core.pause, "hibernate: save memory+disk and stop, freeing RAM"),
                          ("resume", core.resume, "restore a paused session exactly where it stopped"),
                          ("start", core.start, "start a stopped session"),
                          ("stop", core.stop, "stop a session (memory is lost; use pause to keep it)")):
        s = sub.add_parser(verb, help=hlp)
        s.add_argument("session")
        s.set_defaults(fn=lambda a, fn=fn: emit(fn(a.session)))

    s = sub.add_parser("ip", help="print the session's IP")
    s.add_argument("session")
    s.set_defaults(fn=lambda a: print(c.ip_of(c.vm(a.session)) or ""))

    s = sub.add_parser("console", help="attach the serial console (^] . to detach)")
    s.add_argument("session")
    s.set_defaults(fn=lambda a: os.execvp("sudo", [*c.SUDO, "cocoon", "vm", "console", a.session]))

    s = sub.add_parser("checkpoint", help="snapshot a session in place under a label")
    s.add_argument("session")
    s.add_argument("label")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=lambda a: emit(core.checkpoint(a.session, a.label, a.force)))

    s = sub.add_parser("rollback", help="restore a session to one of its checkpoints (memory + disk)")
    s.add_argument("session")
    s.add_argument("label")
    s.set_defaults(fn=lambda a: emit(core.rollback(a.session, a.label)))

    s = sub.add_parser("fork", help="clone a running session, live state included, into a new session")
    s.add_argument("session")
    s.add_argument("--name")
    s.add_argument("--note")
    s.set_defaults(fn=lambda a: emit(core.fork(a.session, a.name, a.note)))

    s = sub.add_parser("exec", help="run a command; a single argument runs under bash -lc")
    s.add_argument("-i", "--interactive", action="store_true", help="forward stdin")
    s.add_argument("-e", "--env", action="append", metavar="KEY=VALUE")
    s.add_argument("session")
    s.add_argument("command", nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_exec)

    s = sub.add_parser("push", help="copy a local file or directory into the session")
    s.add_argument("session")
    s.add_argument("local")
    s.add_argument("remote", help="destination directory in the guest")
    s.add_argument("--exclude", action="append", help="tar --exclude pattern (repeatable)")
    s.set_defaults(fn=cmd_push)

    s = sub.add_parser("pull", help="copy a guest file or directory to the host")
    s.add_argument("session")
    s.add_argument("remote")
    s.add_argument("local", help="destination directory on the host")
    s.set_defaults(fn=cmd_pull)

    s = sub.add_parser("serve", help="run the API server and admin UI")
    s.add_argument("--host", help="bind address (default 127.0.0.1, or $ORB_HOST)")
    s.add_argument("--port", type=int, help="port (default 8740, or $ORB_PORT)")
    s.add_argument("--allow-origin", action="append", default=[], help="CORS origin allowed to call the API")
    s.add_argument("--print-token", action="store_true", help="print the API token and exit")
    s.set_defaults(fn=_serve)

    a = p.parse_args(argv)
    try:
        a.fn(a)
    except OrbError as e:
        print(f"orb: {e}", file=sys.stderr)
        sys.exit(1)


def _serve(a):
    from . import server
    argv = []
    if a.host:
        argv += ["--host", a.host]
    if a.port:
        argv += ["--port", str(a.port)]
    for o in a.allow_origin:
        argv += ["--allow-origin", o]
    if a.print_token:
        argv.append("--print-token")
    sys.argv = ["orb serve", *argv]
    server.main()


if __name__ == "__main__":
    main()

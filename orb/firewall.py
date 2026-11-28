# SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Per-instance firewall, enforced on the host with nftables.

Model
-----
* A **group** is a named, reusable list of rules (a preset such as "web" or "ssh-only").
* Each instance has a **policy**: enabled flag, default inbound/outbound action, the groups it
  uses (in order) and its own rules. Effective rules = own rules first, then each group's rules.
* A **rule**: direction (in|out), action (accept|drop|reject), protocol (any|tcp|udp|icmp),
  ports (e.g. "22", "80,443", "8000-8100"), remote CIDR (source for inbound, destination for
  outbound), optional comment, enabled flag.

Enforcement
-----------
All rules live in one table, `inet orb_fw`, replaced atomically on every change. Instance
traffic crosses the host twice: guest <-> TAP inside the instance netns <-> veth <-> cni0
bridge. Measured with cocoon 0.7.2, the `inet` forward hook catches VM<->VM and VM<->internet
traffic, the `inet` output hook catches host->VM traffic, and a netdev egress hook inside the
netns sees nothing (cocoon's tc mirred redirect bypasses it). A per-IP dispatch in forward and
output therefore covers every path. Established and related connections are always accepted, so
replies to allowed traffic pass and rules apply to new connections only.

State lives in $ORB_FW_STATE (default ~/.local/state/orb/firewall.json). The ruleset is rebuilt
from that file plus cocoon's current IPs, so it follows clones, NIC changes and restarts.
"""

import ipaddress
import json
import os
import re
import secrets
import threading
from pathlib import Path

from . import cocoon as c, host
from .cocoon import Conflict, NotFound, OrbError

STATE = Path(os.environ.get("ORB_FW_STATE", Path.home() / ".local/state/orb/firewall.json"))
NFT = os.environ.get("ORB_NFT", "/usr/sbin/nft")
TABLE = "orb_fw"
NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$")
PORTS_RE = re.compile(r"^\d{1,5}(-\d{1,5})?(,\d{1,5}(-\d{1,5})?)*$")
ACTIONS = ("accept", "drop", "reject")
PROTOCOLS = ("any", "tcp", "udp", "icmp")
_lock = threading.Lock()


def builtin_groups(bridge):
    """Preset groups seeded on first use; `bridge` is the default CNI network's subnet."""
    return {
        "allow-ping": {"description": "Answer ICMP echo (ping) from anywhere",
                       "rules": [{"direction": "in", "action": "accept", "protocol": "icmp", "comment": "ping"}]},
        "ssh": {"description": "SSH from anywhere",
                "rules": [{"direction": "in", "action": "accept", "protocol": "tcp", "ports": "22", "comment": "ssh"}]},
        "web": {"description": "HTTP and HTTPS from anywhere",
                "rules": [{"direction": "in", "action": "accept", "protocol": "tcp", "ports": "80,443",
                           "comment": "http/https"}]},
        "host-only": {"description": f"Inbound only from the host bridge network ({bridge})",
                      "rules": [{"direction": "in", "action": "accept", "protocol": "any", "remote": bridge,
                                 "comment": "bridge network"}]},
        "no-internet": {"description": "Block outbound traffic except DNS and the bridge network",
                        "rules": [{"direction": "out", "action": "accept", "protocol": "udp", "ports": "53",
                                   "comment": "dns"},
                                  {"direction": "out", "action": "accept", "protocol": "any", "remote": bridge,
                                   "comment": "bridge network"},
                                  {"direction": "out", "action": "drop", "protocol": "any", "comment": "everything else"}]},
    }


def _bridge_subnet():
    """Subnet of the default CNI network (the first conflist, as cocoon picks it)."""
    nets = host.networks()
    return (nets[0]["subnet"] if nets else None) or "10.88.0.0/16"


# ---- state ------------------------------------------------------------------

def _empty():
    return {"groups": {}, "instances": {}}


def load():
    try:
        data = json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        data = _empty()
    if not data.get("seeded"):
        for name, g in builtin_groups(_bridge_subnet()).items():
            data.setdefault("groups", {}).setdefault(name, {
                "description": g["description"], "rules": [_norm_rule(r) for r in g["rules"]], "builtin": True})
        data["seeded"] = True
        save(data)
    data.setdefault("groups", {})
    data.setdefault("instances", {})
    return data


def save(data):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(STATE)


# ---- validation -------------------------------------------------------------

def _norm_rule(r):
    if not isinstance(r, dict):
        raise OrbError("each rule must be an object")
    direction = r.get("direction", "in")
    action = r.get("action", "accept")
    protocol = r.get("protocol", "any")
    ports = str(r.get("ports") or "").replace(" ", "")
    remote = str(r.get("remote") or "").strip()
    if direction not in ("in", "out"):
        raise OrbError(f"direction must be in or out, not {direction!r}")
    if action not in ACTIONS:
        raise OrbError(f"action must be one of {', '.join(ACTIONS)}")
    if protocol not in PROTOCOLS:
        raise OrbError(f"protocol must be one of {', '.join(PROTOCOLS)}")
    if ports:
        if protocol not in ("tcp", "udp"):
            raise OrbError("ports need protocol tcp or udp")
        if not PORTS_RE.match(ports):
            raise OrbError(f"invalid ports {ports!r}: use 22, 80,443 or 8000-8100")
        for part in ports.split(","):
            lo, _, hi = part.partition("-")
            if not 1 <= int(lo) <= 65535 or (hi and not int(lo) <= int(hi) <= 65535):
                raise OrbError(f"port out of range in {ports!r}")
    if remote:
        try:
            net = ipaddress.ip_network(remote, strict=False)
        except ValueError:
            raise OrbError(f"invalid address or CIDR {remote!r}")
        if net.version != 4:
            raise OrbError("only IPv4 addresses are supported (instances have no IPv6)")
        remote = str(net)
    comment = str(r.get("comment") or "")[:64].replace('"', "'")
    return {"id": r.get("id") or secrets.token_hex(4), "direction": direction, "action": action,
            "protocol": protocol, "ports": ports, "remote": remote, "comment": comment,
            "enabled": r.get("enabled", True) is not False}


def _check_name(name):
    if not NAME_RE.match(name or ""):
        raise OrbError(f"invalid group name {name!r}: letters, digits, '_', '-', max 32 chars")


# ---- groups -----------------------------------------------------------------

def groups():
    data = load()
    users = {}
    for inst, pol in data["instances"].items():
        for g in pol.get("groups", []):
            users.setdefault(g, []).append(inst)
    return [{"name": n, "description": g.get("description", ""), "rules": g["rules"], "builtin": g.get("builtin", False),
             "used_by": sorted(users.get(n, []))} for n, g in sorted(data["groups"].items())]


def group_save(name, description="", rules=(), create=False):
    _check_name(name)
    with _lock:
        data = load()
        if create and name in data["groups"]:
            raise Conflict(f"group {name!r} exists")
        if not create and name not in data["groups"]:
            raise NotFound(f"no firewall group {name!r}")
        prev = data["groups"].get(name, {})
        data["groups"][name] = {"description": str(description or "")[:200], "rules": [_norm_rule(r) for r in rules],
                                "builtin": prev.get("builtin", False)}
        save(data)
    apply()
    return {"group": name, "rules": len(rules)}


def group_rm(name):
    with _lock:
        data = load()
        if name not in data["groups"]:
            raise NotFound(f"no firewall group {name!r}")
        users = [i for i, p in data["instances"].items() if name in p.get("groups", [])]
        if users:
            raise Conflict(f"group {name!r} is used by {', '.join(sorted(users))}; remove it there first")
        del data["groups"][name]
        save(data)
    apply()
    return {"removed": name}


# ---- per-instance policy ----------------------------------------------------

def default_policy():
    return {"enabled": False, "default_in": "drop", "default_out": "accept", "groups": [], "rules": []}


def policy(name):
    pol = load()["instances"].get(name) or default_policy()
    return {**default_policy(), **pol}


def policy_save(name, enabled=None, default_in=None, default_out=None, groups_=None, rules=None):
    c.vm(name)
    with _lock:
        data = load()
        pol = {**default_policy(), **data["instances"].get(name, {})}
        if enabled is not None:
            pol["enabled"] = bool(enabled)
        for key, val in (("default_in", default_in), ("default_out", default_out)):
            if val is not None:
                if val not in ACTIONS:
                    raise OrbError(f"{key} must be one of {', '.join(ACTIONS)}")
                pol[key] = val
        if groups_ is not None:
            missing = [g for g in groups_ if g not in data["groups"]]
            if missing:
                raise NotFound(f"unknown firewall group(s): {', '.join(missing)}")
            pol["groups"] = list(dict.fromkeys(groups_))
        if rules is not None:
            pol["rules"] = [_norm_rule(r) for r in rules]
        data["instances"][name] = pol
        save(data)
    apply()
    return policy(name)


def forget(name):
    """Drop an instance's policy (called when the instance is deleted)."""
    with _lock:
        data = load()
        if data["instances"].pop(name, None) is not None:
            save(data)
    apply()


def copy_policy(src, dst):
    """Give a fork or clone the firewall policy of its source."""
    with _lock:
        data = load()
        if src in data["instances"]:
            data["instances"][dst] = json.loads(json.dumps(data["instances"][src]))
            save(data)
    apply()


def effective_rules(pol, data):
    out = [dict(r, source="instance") for r in pol.get("rules", []) if r.get("enabled", True)]
    for g in pol.get("groups", []):
        for r in data["groups"].get(g, {}).get("rules", []):
            if r.get("enabled", True):
                out.append(dict(r, source=g))
    return out


# ---- ruleset ----------------------------------------------------------------

def _chain_id(name):
    return re.sub(r"[^a-zA-Z0-9_]", "_", name)[:40]


def _match(rule, direction):
    parts = []
    if rule["remote"]:
        parts.append(f"ip {'saddr' if direction == 'in' else 'daddr'} {rule['remote']}")
    proto = rule["protocol"]
    if proto in ("tcp", "udp"):
        parts.append(f"meta l4proto {proto}")
        if rule["ports"]:
            ports = rule["ports"].replace(",", ", ")
            parts.append(f"{proto} dport {{ {ports} }}")
    elif proto == "icmp":
        parts.append("meta l4proto icmp")
    return " ".join(parts)


def _verdict(action):
    return "reject with icmp type admin-prohibited" if action == "reject" else action


def render(data=None, vms=None):
    """Build the full nftables script for every instance whose firewall is enabled."""
    data = data or load()
    vms = vms if vms is not None else c.vms()
    fwd, out, chains = [], [], []
    for name, pol in sorted(data["instances"].items()):
        if not pol.get("enabled") or name not in vms:
            continue
        ips = [n["network"]["ip"] for n in vms[name].get("network_configs") or [] if (n.get("network") or {}).get("ip")]
        if not ips:
            continue
        cid = _chain_id(name)
        addrs = "{ " + ", ".join(ips) + " }"
        fwd.append(f"    ip daddr {addrs} jump in_{cid}")
        fwd.append(f"    ip saddr {addrs} jump out_{cid}")
        out.append(f"    ip daddr {addrs} jump in_{cid}")
        rules = effective_rules(pol, data)
        for direction, default in (("in", pol.get("default_in", "drop")), ("out", pol.get("default_out", "accept"))):
            body = []
            for r in rules:
                if r["direction"] != direction:
                    continue
                m = _match(r, direction)
                tag = f"{r['source']}:{r['id']}"
                body.append(f'    {m + " " if m else ""}counter {_verdict(r["action"])} comment "{tag}"')
            body.append(f'    counter {_verdict(default)} comment "default"')
            chains.append(f"  chain {direction}_{cid} {{\n" + "\n".join(body) + "\n  }")
    script = [f"table inet {TABLE} {{",
              "  chain forward {", "    type filter hook forward priority -5; policy accept;",
              "    ct state established,related accept", *fwd, "  }",
              "  chain output {", "    type filter hook output priority -5; policy accept;",
              "    ct state established,related accept", *out, "  }",
              *chains, "}"]
    return "\n".join(script) + "\n"


def apply(dry_run=False):
    """Atomically replace the orb_fw table. Validation failures leave the old ruleset in place."""
    script = render()
    # `add` + `delete` + recreate inside one transaction: never a window without rules.
    full = f"add table inet {TABLE}\ndelete table inet {TABLE}\n{script}"
    if dry_run:
        c.root(NFT, "-c", "-f", "-", input=full)
        return script
    c.root(NFT, "-f", "-", input=full)
    return script


def counters(name):
    """Packet/byte counters per rule for one instance, keyed by `<source>:<rule id>` or `<dir>:default`."""
    cid = _chain_id(name)
    proc = c.root(NFT, "-j", "list", "table", "inet", TABLE, check=False)
    if proc.returncode != 0:
        return {}
    out = {}
    for item in json.loads(proc.stdout).get("nftables", []):
        rule = item.get("rule")
        if not rule or rule.get("chain") not in (f"in_{cid}", f"out_{cid}"):
            continue
        direction = rule["chain"].split("_", 1)[0]
        tag = rule.get("comment", "")
        stats = next((e["counter"] for e in rule.get("expr", []) if "counter" in e), None)
        if stats:
            key = f"{direction}:default" if tag == "default" else tag
            out[key] = {"packets": stats["packets"], "bytes": stats["bytes"]}
    return out


def status():
    proc = c.root(NFT, "list", "table", "inet", TABLE, check=False)
    data = load()
    return {"active": proc.returncode == 0, "nft": NFT, "state_file": str(STATE),
            "enabled_instances": sorted(n for n, p in data["instances"].items() if p.get("enabled")),
            "ruleset": proc.stdout if proc.returncode == 0 else ""}

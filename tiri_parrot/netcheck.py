"""Read-only Linux route check for the robot Wi-Fi adapter (bench day on the HA box).

    python -m tiri_parrot.netcheck --iface wlx0123456789ab [--robot 192.168.2.1] [--export]

Runs `ip -j` (iproute2) and, if available, `nmcli` to read the adapter's IPv4
address, the route to the robot and the default routes. It changes nothing and
sends no packet to the robot. It fails (exit 1) unless:

- the adapter is up with exactly one private IPv4 address;
- the robot address is on that adapter's subnet and differs from it;
- the kernel routes the robot address on-link through that adapter, from that address;
- no default route uses the adapter (the robot network must never become the way out);
- the robot subnet does not overlap any other interface's subnet.

With --export it prints `BIND=... ROBOT=...` for `eval` in the bench shell.
It cannot identify the robot, check the SSID or detect bridging set up
elsewhere; confirm those separately. Standard library only.
"""
import argparse
import ipaddress
import json
import shutil
import subprocess
import sys
from pathlib import Path


def _run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=5).stdout


def ipv4_addrs(addr_json, iface):
    for link in addr_json:
        if link.get("ifname") == iface:
            return link, [ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}")
                          for a in link.get("addr_info", []) if a.get("family") == "inet"]
    return None, []


def dhcp_server(nmcli_output):
    """Robot address candidate from `nmcli -g DHCP4.OPTION device show IFACE`."""
    for part in nmcli_output.replace("|", "\n").splitlines():
        part = part.strip()
        if part.startswith("dhcp_server_identifier"):
            value = part.split("=", 1)[-1].strip()
            try:
                return str(ipaddress.IPv4Address(value))
            except ValueError:
                return None
    return None


def evaluate(iface, robot, addr_json, route_json, default_json, forwarding=None):
    """Pure check over parsed `ip -j` output. Returns a report dict with ok and problems."""
    problems, notes = [], []
    link, addrs = ipv4_addrs(addr_json, iface)
    bind = None
    if link is None:
        problems.append(f"adapter {iface} not found")
    else:
        flags = link.get("flags", [])
        if "UP" not in flags or "LOWER_UP" not in flags:
            problems.append(f"adapter {iface} is not up and associated")
        if len(addrs) != 1:
            problems.append(f"adapter {iface} has {len(addrs)} IPv4 addresses; expected exactly one")
        else:
            iface_net = addrs[0]
            bind = str(iface_net.ip)
            if not iface_net.ip.is_private or iface_net.ip.is_loopback:
                problems.append(f"adapter address {bind} is not a private address")
            if not 16 <= iface_net.network.prefixlen <= 30:
                problems.append(f"adapter prefix /{iface_net.network.prefixlen} is unusual for a robot access point")
            for other in addr_json:
                if other.get("ifname") in (iface, "lo"):
                    continue
                for a in other.get("addr_info", []):
                    if a.get("family") != "inet":
                        continue
                    net = ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}").network
                    if net.overlaps(iface_net.network):
                        problems.append(f"robot subnet {iface_net.network} overlaps {other.get('ifname')} {net}")
            if robot is None:
                problems.append("robot address unknown: pass --robot (the access point's DHCP server, "
                                "often 192.168.2.1, is only a hypothesis until verified)")
            else:
                r = ipaddress.IPv4Address(robot)
                if r == iface_net.ip:
                    problems.append("robot address equals the adapter address")
                elif r not in iface_net.network:
                    problems.append(f"robot {robot} is not on the adapter subnet {iface_net.network}")
    if robot is not None and route_json is not None:
        route = route_json[0] if route_json else {}
        if route.get("dev") != iface:
            problems.append(f"route to robot uses {route.get('dev')!r}, not {iface}")
        if route.get("gateway"):
            problems.append(f"route to robot goes through gateway {route['gateway']}; expected on-link")
        if bind and route.get("prefsrc") not in (None, bind):
            problems.append(f"route to robot prefers source {route.get('prefsrc')}, not {bind}")
    for d in default_json or []:
        if d.get("dev") == iface:
            problems.append(f"a default route uses {iface}; set ipv4.never-default yes on the robot connection")
    if forwarding == "1":
        notes.append("net.ipv4.ip_forward is 1 (Docker enables it). No LAN host has a route to the robot "
                     "subnet unless someone adds one; do not add one, and keep connection sharing off.")
    return {"ok": not problems, "iface": iface, "bind": bind, "robot": robot,
            "problems": problems, "notes": notes}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only route check for the robot Wi-Fi adapter (Linux).")
    parser.add_argument("--iface", required=True, help="robot adapter name, e.g. wlx0123456789ab")
    parser.add_argument("--robot", default=None, help="robot IPv4; default: the adapter's DHCP server (nmcli)")
    parser.add_argument("--export", action="store_true", help="print BIND=... ROBOT=... for eval")
    args = parser.parse_args(argv)
    if shutil.which("ip") is None:
        print(json.dumps({"ok": False, "problems": ["iproute2 'ip' command not found"]}))
        return 1
    robot = args.robot
    if robot is None and shutil.which("nmcli"):
        try:
            robot = dhcp_server(_run(["nmcli", "-g", "DHCP4.OPTION", "device", "show", args.iface]))
        except (subprocess.SubprocessError, OSError):
            robot = None
    if robot is not None:
        try:
            robot = str(ipaddress.IPv4Address(robot))
        except ValueError:
            print(json.dumps({"ok": False, "problems": [f"not an IPv4 address: {robot!r}"]}))
            return 1
    addr_json = json.loads(_run(["ip", "-j", "-4", "addr", "show"]) or "[]")
    default_json = json.loads(_run(["ip", "-j", "-4", "route", "show", "default"]) or "[]")
    route_json = None
    if robot is not None:
        try:
            route_json = json.loads(_run(["ip", "-j", "route", "get", robot]) or "[]")
        except subprocess.CalledProcessError:
            route_json = []
    try:
        forwarding = Path("/proc/sys/net/ipv4/ip_forward").read_text().strip()
    except OSError:
        forwarding = None
    report = evaluate(args.iface, robot, addr_json, route_json, default_json, forwarding)
    if args.export:
        if not report["ok"]:
            print("echo 'netcheck failed: " + "; ".join(report["problems"]).replace("'", "") + "' >&2; false")
            return 1
        print(f"BIND={report['bind']} ROBOT={report['robot']}")
        return 0
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

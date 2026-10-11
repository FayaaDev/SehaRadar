#!/usr/bin/python3
"""Install fail-closed Chromium egress rules before starting the CDP controller."""
import pwd
import os
from pathlib import Path
import subprocess


uid = str(pwd.getpwnam("chrome").pw_uid)
# setpriv silently skips bounding-set changes without CAP_SETPCAP (bit 8).
status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
if not int(status["CapEff"].strip(), 16) & (1 << 8):
    raise RuntimeError("Browser startup requires SETPCAP to drop network capabilities")
# Conservative IPv4 public-only policy; IPv6 is disabled for browser egress.
# Includes shared, documentation, benchmark, multicast and reserved addresses.
blocked = (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24",
    "192.88.99.0/24", "192.168.0.0/16", "198.18.0.0/15",
    "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/3",
)
for tool in ("iptables", "ip6tables"):
    def rule(*args):
        subprocess.run([tool, "-w", *args], check=True)

    # A fresh container has no chain; a restarted container may retain it.
    exists = subprocess.run([tool, "-w", "-S", "NEWSROOM_BROWSER"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if exists.returncode:
        rule("-N", "NEWSROOM_BROWSER")
        rule("-I", "OUTPUT", "1", "-m", "owner", "--uid-owner", uid,
             "-j", "NEWSROOM_BROWSER")
    rule("-F", "NEWSROOM_BROWSER")
    # Replies to the controller's local CDP connections are allowed, not new
    # browser connections to loopback or other internal services.
    rule("-A", "NEWSROOM_BROWSER", "-m", "conntrack", "--ctstate", "ESTABLISHED", "-j", "ACCEPT")
    if tool == "iptables":
        for protocol in ("udp", "tcp"):
            # Docker DNATs its DNS port before the filter table sees packets.
            rule("-A", "NEWSROOM_BROWSER", "-p", protocol, "-m", "conntrack",
                 "--ctorigdst", "127.0.0.11", "--ctorigdstport", "53", "-j", "ACCEPT")
        for network in blocked:
            rule("-A", "NEWSROOM_BROWSER", "-d", network, "-j", "REJECT")
    else:
        rule("-A", "NEWSROOM_BROWSER", "-j", "REJECT")

# The controller needs to hand profiles to and reap the unprivileged Chrome
# user. Neither controller nor Chrome retains the ability to alter the rules.
os.execvp("setpriv", ["setpriv", "--bounding-set=-net_admin,-net_raw",
                     "/usr/local/bin/entrypoint.sh"])

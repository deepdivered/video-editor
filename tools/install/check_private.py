#!/usr/bin/env python3
"""Refuse private details in a public repo: scan the files git tracks, print file:line, exit 1 on a finding.

  python3 tools/install/check_private.py [repo folder]

Looks for: Tailscale names (*.ts.net) other than example ones, private or Tailscale IPv4 addresses outside ALLOW_IP,
email addresses outside example domains, links to Claude chats, common key and token formats, private-key headers.
The finding's text is not printed (the log may be public too). It cannot know names of people or videos: read those
yourself. Untracked files are not looked at.
"""
import ipaddress
import re
import subprocess
import sys

# made-up addresses used by tests and docs, and Docker's own network default (tools/videotools/deletes.py)
ALLOW_IP = {"192.168.1.50", "192.168.1.2", "10.0.0.5", "10.0.0.9", "10.9.8.7", "100.64.0.1", "100.64.0.5", "172.31.0.2"}
PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")]
TSNET = re.compile(r"(?<![A-Za-z0-9.-])((?:[A-Za-z0-9-]+\.)+)ts\.net\b", re.I)
TS_OK = ("example", "test")         # <anything>.example.ts.net, youtube.test.ts.net
IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.]*\d)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})\b")
EMAIL_OK = re.compile(r"(^|\.)(example\.(com|org|net|ts\.net)|anthropic\.com|wikimedia\.org)$", re.I)
RULES = [
    ("Claude chat link", re.compile(r"claude\.ai/(?:code/session|chat|share)[/_][A-Za-z0-9_-]{6,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Tailscale key", re.compile(r"\btskey-[a-z]+-[A-Za-z0-9]{6,}")),
    ("Anthropic or OpenAI key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("AWS key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("Google key", re.compile(r"\bAIza[A-Za-z0-9_-]{35}")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("Pixabay key", re.compile(r"\b\d{7,9}-[0-9a-f]{25}\b")),
    ("JSON web token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.")),
]


def scan_line(line):
    """What is wrong with one line of text: a list of rule names."""
    bad = []
    for m in TSNET.finditer(line):
        if m.group(1).rstrip(".").split(".")[-1].lower() not in TS_OK:
            bad.append("Tailscale name")
    for m in IPV4.finditer(line):
        try:
            ip = ipaddress.ip_address(m.group(1))
        except ValueError:
            continue
        if str(ip) not in ALLOW_IP and not str(ip).endswith(".0") and any(ip in n for n in PRIVATE):
            bad.append("private address")
    bad += ["email address" for m in EMAIL.finditer(line) if not EMAIL_OK.search(m.group(1))]
    return bad + [name for name, rx in RULES if rx.search(line)]


def scan(root):
    """[(file, line number, rule)] over the tracked text files; a file name is checked too (line 0)."""
    names = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True).stdout
    out = []
    for name in sorted(n for n in names.decode("utf-8", "surrogateescape").split("\0") if n):
        out += [(name, 0, w) for w in scan_line(name)]
        try:
            with open(root.rstrip("/") + "/" + name, "rb") as f:
                data = f.read()
        except (FileNotFoundError, IsADirectoryError):
            continue                                        # deleted but not committed, or a submodule
        if b"\0" in data:
            continue                                        # a picture or other binary
        for i, line in enumerate(data.decode("utf-8", "replace").split("\n"), 1):
            out += [(name, i, w) for w in scan_line(line)]
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    found = scan(argv[0] if argv else ".")
    for name, line, why in found:
        print("%s:%d: %s" % (name, line, why))
    print("%d private detail(s) found" % len(found) if found else "nothing private found")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

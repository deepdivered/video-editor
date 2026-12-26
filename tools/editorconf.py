"""This server's own settings: names, addresses and folders. Stdlib only, cheap to import.

One JSON file, never in the repo: $EDITOR_SITE, else editor-site.json beside the tools folder
(<work>/editor-site.json). No file: the neutral defaults below. A file that cannot be read, is not
JSON or holds a bad value raises SiteError (a wrong name or path must not pass unseen).

  host          the server's Tailscale name, no https:// and no port
  extra_hosts   {"marker", "youtube", "videotools"}: a tool's own Tailscale name, or null
  lan_ip        address the editor container, the mark tool and the galleries listen on
  videos        the videos folder on the host (/videos in the container)
  work          the editor's work folder (/work); default <videos>/library/editor/work
  config        the Docker config folder
  tools_config  the ops connector's folder; default <config>/hal9000-ops

An environment variable a module already reads still wins over these.
"""
import ipaddress
import json
import os
import re

EXTRA = ("marker", "youtube", "videotools")
DEFAULTS = {"host": "editor.example.ts.net", "extra_hosts": dict.fromkeys(EXTRA), "lan_ip": "127.0.0.1",
            "videos": "/srv/mergerfs/storage/storage/videos", "work": None,
            "config": "/portainer/Files/AppData/Config", "tools_config": None}
_HOST = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")


class SiteError(RuntimeError):
    """The settings file is there but cannot be used."""


def site_path():
    return os.environ.get("EDITOR_SITE") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "editor-site.json")


def _host(path, key, v):
    h = v.strip().lower() if isinstance(v, str) else ""
    if not _HOST.fullmatch(h):
        raise SiteError('%s: "%s" must be a plain host name (no https://, no port)' % (path, key))
    return h


def _folder(path, key, v):
    if not isinstance(v, str) or not v.startswith("/") or ".." in v.split("/") or not v.strip("/"):
        raise SiteError('%s: "%s" must be a full folder path' % (path, key))
    return v.rstrip("/")


def load(path=None):
    """The settings as one dict with every key filled in. Keys starting with "_" are remarks."""
    path = path or site_path()
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except FileNotFoundError:
        got = {}
    except (OSError, ValueError) as e:
        raise SiteError("cannot read the settings file %s: %s" % (path, e)) from e
    if not isinstance(got, dict):
        raise SiteError("%s: must hold one JSON object" % path)
    got = {k: v for k, v in got.items() if not k.startswith("_")}
    unknown = sorted(set(got) - set(DEFAULTS))
    if unknown:
        raise SiteError("%s: unknown key %s" % (path, ", ".join(unknown)))
    c = dict(DEFAULTS, **{k: v for k, v in got.items() if v is not None})
    c["host"] = _host(path, "host", c["host"])
    extra = c["extra_hosts"]
    if not isinstance(extra, dict) or set(extra) - set(EXTRA):
        raise SiteError('%s: "extra_hosts" may only hold %s' % (path, ", ".join(EXTRA)))
    c["extra_hosts"] = {k: _host(path, "extra_hosts." + k, extra[k]) if extra.get(k) else None for k in EXTRA}
    try:
        c["lan_ip"] = str(ipaddress.IPv4Address(c["lan_ip"]))
    except ValueError:
        raise SiteError('%s: "lan_ip" must be an IPv4 address' % path) from None
    c["videos"] = _folder(path, "videos", c["videos"])
    c["work"] = _folder(path, "work", c["work"] or c["videos"] + "/library/editor/work")
    c["config"] = _folder(path, "config", c["config"])
    c["tools_config"] = _folder(path, "tools_config", c["tools_config"] or c["config"] + "/hal9000-ops")
    return c


SITE = load()
HOST, EXTRA_HOSTS, LAN_IP = SITE["host"], SITE["extra_hosts"], SITE["lan_ip"]
VIDEOS, WORK = SITE["videos"], SITE["work"]
CONFIG, TOOLS_CONFIG = SITE["config"], SITE["tools_config"]


def base_url(port):
    """https address of a port that `tailscale serve` publishes on the server's own name."""
    return "https://%s:%d" % (HOST, port)


def allowed_hosts(port, *extra):
    """Host header values a service accepts: the server's name with the port, and its own names if set."""
    return ["%s:%d" % (HOST, port)] + [EXTRA_HOSTS[k] for k in extra if EXTRA_HOSTS[k]]

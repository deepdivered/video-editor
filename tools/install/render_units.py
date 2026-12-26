#!/usr/bin/env python3
"""Fill the systemd unit templates (tools/*/*.service.in) from editor-site.json. Stdlib only.

  python3 tools/install/render_units.py --user <service user> --out <folder> [--site editor-site.json]

Writes one <name>.service per template into the folder and prints their paths; it never touches /etc or
systemd. A placeholder it does not know, a value that would break a unit file, or a missing settings file
is an error, and then nothing is written.
"""
import argparse
import glob
import os
import re
import sys

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(1, TOOLS)
PLACEHOLDER = re.compile(r"@([A-Za-z0-9_]+)@")
USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")


class RenderError(ValueError):
    pass


def values(site, user):
    """{placeholder: value} from the loaded settings."""
    if not USER.fullmatch(user or ""):
        raise RenderError("--user must be a plain Linux user name")
    v = {"VIDEOS": site["videos"], "WORK": site["work"], "CONFIG": site["config"],
         "TOOLS_CONFIG": site["tools_config"], "SHOW": site["tools_config"] + "/tmp/show", "USER": user}
    for k, x in v.items():
        if re.search(r"[\s%\"'\\$@]", x):
            raise RenderError("%s: %r has a character a unit file cannot hold (space, %%, quote, $, @, \\)" % (k, x))
    return v


def fill(text, vals, name="template"):
    unknown = sorted({m for m in PLACEHOLDER.findall(text) if m not in vals})
    if unknown:
        raise RenderError("%s: unknown placeholder @%s@" % (name, "@, @".join(unknown)))
    return PLACEHOLDER.sub(lambda m: vals[m.group(1)], text)


def render(templates, vals):
    """{unit file name: text}; every template is filled before anything is written."""
    out = {}
    for path in templates:
        with open(path, encoding="utf-8") as f:
            out[os.path.basename(path)[:-len(".in")]] = fill(f.read(), vals, path)
    if not out:
        raise RenderError("no templates found")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--user", required=True, help="the Linux user the services run as")
    ap.add_argument("--out", required=True, help="folder for the filled unit files")
    ap.add_argument("--site", help="settings file (default: $EDITOR_SITE, else <work>/editor-site.json)")
    a = ap.parse_args(argv)
    if a.site:
        os.environ["EDITOR_SITE"] = a.site
    try:
        import editorconf      # reads the settings file on import
    except RuntimeError as e:
        raise SystemExit("render_units: %s" % e)
    path = a.site or editorconf.site_path()
    try:
        if not os.path.isfile(path):
            raise RenderError("no settings file at %s" % path)
        units = render(sorted(glob.glob(os.path.join(TOOLS, "*", "*.service.in"))), values(editorconf.load(path), a.user))
    except (RenderError, editorconf.SiteError) as e:
        raise SystemExit("render_units: %s" % e)
    os.makedirs(a.out, exist_ok=True)
    for name, text in units.items():
        p = os.path.join(a.out, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        print(p)


if __name__ == "__main__":
    main()

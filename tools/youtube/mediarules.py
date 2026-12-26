"""Which files Ed's items and the file browser may use: ONE copy of the name rules (ytapp/mediafs.py, ytapp/edit_routes.py,
plan.item_path and the renderer all import this). Pure except unlicensed_free, which looks for the licence file."""
import os

from . import watch_in

KINDS = {"picture": (".png", ".jpg", ".jpeg", ".webp", ".gif"), "video": watch_in.VIDEO_EXT,
         "audio": (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus")}
HIDDEN_END = (".license.json", ".part", ".tmp")


def kind_of(name):
    ext = os.path.splitext(name or "")[1].lower()
    for k, exts in KINDS.items():
        if ext in exts:
            return k
    return None


def hidden_name(n):
    """A dotfile, a licence file, an unfinished upload or a temp file."""
    return n.startswith(".") or n.lower().endswith(HIDDEN_END)


def usable_path(parts):
    """True when no part of the path is a hidden name and the last one is a picture, video or audio file."""
    return bool(parts) and not any(hidden_name(p) for p in parts) and kind_of(parts[-1]) is not None


def in_free_folder(parts):
    return any(p.lower() == "free" for p in parts[:-1])


def unlicensed_free(real, parts):
    """True for a file under a free/ folder (any case) that has no <file>.license.json beside it."""
    return in_free_folder(parts) and not os.path.isfile(real + ".license.json")

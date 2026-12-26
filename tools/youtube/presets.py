"""Pre-run presets: <root>/yt_presets.json = {name: {"options": {...}, "start_words": str|None, "end_words": str|None}}."""
import json, os

from .edit import _atomic_write

FILE = 'yt_presets.json'


def _path(root):
    return os.path.join(root, FILE)


def load(root):
    try:
        with open(_path(root)) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict) and isinstance(v.get('options'), dict)}


def _write(root, data):
    os.makedirs(root, exist_ok=True)
    _atomic_write(_path(root), data)


def save(root, name, preset):
    """New or update. Missing start_words/end_words become None."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("bad preset name")
    if not isinstance(preset, dict) or not isinstance(preset.get('options'), dict):
        raise ValueError("preset needs options")
    data = load(root)
    data[name] = {'options': preset['options'], 'start_words': preset.get('start_words'),
                  'end_words': preset.get('end_words')}
    _write(root, data)


def delete(root, name):
    data = load(root)
    if data.pop(name, None) is not None:
        _write(root, data)

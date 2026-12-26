"""Test setup: tools/ and tools/marker on the path, a scratch projects root / drop / library."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(os.path.dirname(HERE))
for p in (os.path.join(TOOLS, 'marker'), TOOLS):
    if p not in sys.path:
        sys.path.insert(0, p)

from videotools import tools as vt_tools   # noqa: E402
from youtube import edit                    # noqa: E402
import projects                             # noqa: E402

SECRET = 'A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0'   # 40 chars, scratch only


class Scratch:
    """td/projects, td/in/youtube, td/library/{broll,music,sounds,intro}; tools.Config pointing at them."""

    def __init__(self):
        self.td = tempfile.TemporaryDirectory()
        t = self.td.name
        self.root = os.path.join(t, 'projects')
        self.drop = os.path.join(t, 'in', 'youtube')
        self.lib = os.path.join(t, 'library')
        for d in (self.root, self.drop, *(os.path.join(self.lib, x) for x in ('broll', 'music', 'sounds', 'intro'))):
            os.makedirs(d)
        self.movies = os.path.join(t, 'in')
        self.cfg = vt_tools.Config(self.root, self.drop, self.lib, self.movies)
        self.tools = vt_tools.Tools(self.cfg)

    def cleanup(self):
        self.td.cleanup()

    def project(self, state='ready', asks=False, nwords=6):
        slug = edit.new_project(self.root, 'T', 'a.mp4', {})
        ed = edit.load(self.root, slug)
        ed['words'] = [{'w': w, 't0': i, 't1': i + 0.5} for i, w in enumerate('a b c d e f'.split()[:nwords])]
        ed['lines'] = [{'n': 1, 'start': 0, 'w0': 0, 'w1': len(ed['words']) - 1}]
        if asks:
            edit.add_item(ed, 'broll', 2, 2, status='ask', question='No clip for sunrise', by='claude',
                          source='claude', params={'query': 'sunrise'})
        edit.save(self.root, slug, ed, ed['rev'])
        projects.job_update(self.root, slug, state=state)
        return slug

    def queue(self):
        d = os.path.join(self.root, 'queue')
        return sorted(n for n in os.listdir(d) if n.endswith('.json')) if os.path.isdir(d) else []

    def kinds(self):
        out = []
        for n in self.queue():
            with open(os.path.join(self.root, 'queue', n)) as f:
                out.append(json.load(f)['kind'])
        return out

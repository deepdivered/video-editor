"""quick_job.py <job folder>: runs one quick_* job in the background (host side). Holds <folder>/../.lock while it works, so only one
runs at a time; the look (when asked) is graded by the look-lab worker, the rest is youtube/quick.py in the video-editor container.
Writes state.json {"state": running | done | failed, "text"}."""
import fcntl
import json
import os
import subprocess
import sys

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(TOOLS, 'marker'), TOOLS):
    sys.path.insert(0, p)
from youtube import grade, steps  # noqa: E402

LIMIT = 12 * 3600


def write(d, state, text):
    with open(os.path.join(d, 'state.tmp'), 'w', encoding='utf-8') as f:
        json.dump({'state': state, 'text': text}, f)
    os.replace(os.path.join(d, 'state.tmp'), os.path.join(d, 'state.json'))


def main(d):
    with open(os.path.join(d, 'spec.json'), encoding='utf-8') as f:
        spec = json.load(f)
    look = os.path.join(d, 'look.json')
    if spec['do'] == 'edit' and os.path.exists(look):
        i = steps.probe(spec['src'])
        box = steps.picture_box(spec['src'], i['dur']) or '%d:%d:0:0' % (i['w'], i['h'])
        spec['video'] = '/videos/out/.quick-%s-look.mp4' % spec['id']
        r = subprocess.run(['nice', '-n', '19'] + grade.worker_argv(spec['src'], spec['video'], box, i['fps'], int(i['dur'] * i['fps']), look=look),
                           capture_output=True, text=True, timeout=LIMIT)
        if r.returncode != 0:
            raise RuntimeError('the look could not be put on: %s' % ' '.join((r.stderr or '').split())[-300:])
        with open(os.path.join(d, 'spec.json'), 'w', encoding='utf-8') as f:
            json.dump(spec, f)
    r = subprocess.run(['docker', 'exec', 'video-editor', 'python3', '/work/tools/youtube/quick.py',
                        steps.container_path(os.path.join(d, 'spec.json'))], capture_output=True, text=True, timeout=LIMIT, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError(((r.stderr or '').strip().splitlines() or ['it did not work'])[-1])
    return r.stdout.strip().splitlines()[-1]


if __name__ == '__main__':
    d = os.path.abspath(sys.argv[1])
    with open(os.path.join(os.path.dirname(d), '.lock'), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        write(d, 'running', '')
        try:
            write(d, 'done', main(d))
        except Exception as e:
            write(d, 'failed', str(e)[-400:])
            subprocess.run(['docker', 'exec', 'video-editor', 'find', '/videos/out', '-maxdepth', '1', '-name', '.quick-%s-*' % os.path.basename(d),
                            '-delete'], capture_output=True)

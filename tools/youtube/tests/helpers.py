import json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))  # tools/ -> import youtube.edit
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'marker'))


def make_root():
    """A TemporaryDirectory-backed projects root; caller keeps the object and calls cleanup()."""
    return tempfile.TemporaryDirectory()


def make_project(root, words, title='Test video', source='test.mp4', options=None):
    """Create a youtube project whose edit.json has the given words (list of str or word dicts)."""
    from youtube import edit
    slug = edit.new_project(root, title, source, options or {})
    ed = edit.load(root, slug)
    t = 0.0
    for w in words:
        if isinstance(w, str):
            w = {'w': w, 'start': t, 'end': t + 0.3}
        t = w['end'] + 0.1
        ed['words'].append(w)
    edit.save(root, slug, ed, ed['rev'])
    return slug

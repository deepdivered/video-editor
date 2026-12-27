"""Pre-run page (Task 7): page HTML, help card, script codes, template, Go / Continue queueing."""
import html
import json
import os
import re
import tempfile
import unittest

import helpers  # noqa: F401  (puts tools/ and marker/ on sys.path)
import editorconf
from youtube import edit, prerun, presets, script, steps, ytjobs
import projects


def section(page, el_id):
    """The HTML of the element with this id (up to its marked end)."""
    m = re.search(r'<div id=%s\b.*?<!--/%s-->' % (el_id, el_id), page, re.S)
    assert m, el_id
    return m.group(0)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.td.name, 'projects')
        self.lib = os.path.join(self.td.name, 'library')
        os.makedirs(self.root)
        for f in ('intro/Fireside open.mp4', 'intro/.hidden.mp4', 'outro/close.mp4',
                  'broll/backgrounds/studio.jpg', 'broll/city/a.mp4', 'music/x.mp3'):
            p = os.path.join(self.lib, f)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'wb').close()
        self.slug = edit.new_project(self.root, 'My Talk', 'My Talk.mp4', {})

    def tearDown(self):
        self.td.cleanup()

    def queue(self):
        d = os.path.join(self.root, 'queue')
        return sorted(n for n in os.listdir(d) if n.endswith('.json')) if os.path.isdir(d) else []

    def state(self, slug=None):
        return projects.load(self.root, slug or self.slug)['job']['state']

    def page(self):
        return prerun.page(prerun.yt_projects(self.root), presets.load(self.root),
                           prerun.last_preset(self.root), prerun.library(self.lib))


class Quick(Base):
    def setUp(self):
        super().setUp()
        self.drop = os.path.join(self.td.name, 'drop')
        os.makedirs(self.drop)
        for n in ('My Talk.mp4', 'Old.mp4'):
            open(os.path.join(self.drop, n), 'wb').write(b'x')

    def test_everything_is_off_and_it_ends_ready(self):
        slug = prerun.quick(self.root, self.drop, {'name': 'My Talk.mp4', 'words': True})
        self.assertEqual(slug, self.slug)                       # the one the watcher made and nobody started
        o = steps.options(edit.load(self.root, slug))
        self.assertEqual({k: v for k, v in o.items() if v and v != 'off'}, {'green': {'on': False, 'background': None}, 'quick': True, 'subtitles': True})
        self.assertEqual((self.state(), len(self.queue())), ('queued', 1))
        steps.after_job(self.root, slug, 'yt_start')
        P = projects.load(self.root, slug)['job']
        self.assertEqual((P['state'], P['needs']), ('ready', []))

    def test_a_started_recording_gets_a_fresh_edit_and_the_old_words(self):
        from unittest import mock
        projects.job_update(self.root, self.slug, state='rendered')
        os.makedirs(os.path.join(self.root, self.slug, 'cache'))
        open(os.path.join(self.root, self.slug, 'cache', 'w.json'), 'w').close()
        with self.assertRaises(ValueError):                     # not known to be finished copying
            prerun.quick(self.root, self.drop, {'name': 'My Talk.mp4'})
        with mock.patch.object(prerun.watch_in, 'listed_stable', return_value=True):
            slug = prerun.quick(self.root, self.drop, {'name': 'My Talk.mp4', 'words': True})
        self.assertNotEqual(slug, self.slug)
        self.assertTrue(os.path.exists(os.path.join(self.root, slug, 'cache', 'w.json')))
        self.assertEqual(self.state(self.slug), 'rendered')
        self.assertEqual(edit.load(self.root, slug)['title'], 'My Talk - quick edit')

    def test_without_words_it_is_open_at_once(self):
        from unittest import mock
        from youtube import plan
        with mock.patch.object(steps, 'probe', return_value={'dur': 9.5, 'w': 1280, 'h': 720, 'fps': 25.0, 'audio': True}):
            slug = prerun.quick(self.root, self.drop, {'name': 'My Talk.mp4'})
        self.assertEqual((self.state(), self.queue()), ('ready', []))
        ed = edit.load(self.root, slug)
        self.assertEqual((len(ed['words']), ed['words'][-1]['t1'], ed['src']['duration']), (10, 9.5, 9.5))
        edit.add_item(ed, 'cut', 2, 4, params={'t0': 2.3, 't1': 4.7})
        p = plan.build(ed, False)
        self.assertEqual((p['spans'], p['speech'], p['captions'], p['look']), ([[0.0, 2.3], [4.7, 9.5]], [], [], ''))
        edit.save(self.root, slug, ed, ed['rev'])
        self.assertTrue(ytjobs.queue_render(self.root, slug))
        with self.assertRaises(ytjobs.JobRefused):
            ytjobs.start_plain(self.root, slug, 'x', {}, {'duration': 1})

    def test_bad_names(self):
        for n in (None, '', 'nope.mp4', '../x', 3):
            with self.assertRaises(ValueError):
                prerun.quick(self.root, self.drop, {'name': n})
        self.assertEqual(self.queue(), [])

    def test_card_only_in_the_app(self):
        a = (prerun.yt_projects(self.root), {}, None, prerun.library(self.lib))
        p = prerun.page(*a, app=True, recs=['A & b.mp4'])
        self.assertIn('id=q_go', p)
        self.assertIn('<option value="A &amp; b.mp4">', p)
        self.assertNotIn('id=q_go', prerun.page(*a))


class Page(Base):
    def test_prerun_page_has_ticks_and_script_box(self):
        p = self.page()
        self.assertIn('START A YOUTUBE EDIT', p)
        self.assertIn('<textarea id=script', p)
        ids = [k for k, _ in prerun.TICKS]
        self.assertEqual(ids[0], 'lucky')
        for k in ('lucky', 'trim_ends', 'cut_silence', 'cut_fillers', 'mute_sniffs', 'look', 'captions'):
            self.assertIn('id=o_%s ' % k, p)
        self.assertLess(p.index('id=o_lucky '), p.index('id=o_cut_silence '))
        self.assertIn('id=start_words', p)
        self.assertIn('id=end_words', p)
        self.assertIn('I&#x27;m feeling lucky', p)
        for k in ('broll', 'sounds', 'music'):
            seg = re.search(r'<span class=seg data-k=%s>(.*?)</span>' % k, p, re.S).group(1)
            self.assertEqual(re.findall(r'data-v=(\w+)', seg), ['off', 'mine', 'free', 'both'])
        intro = re.search(r'<select id=intro>(.*?)</select>', p, re.S).group(1)
        self.assertEqual(re.findall(r'value="([^"]*)"', intro), ['', 'intro/Fireside open.mp4'])
        outro = re.search(r'<select id=outro>(.*?)</select>', p, re.S).group(1)
        self.assertEqual(re.findall(r'value="([^"]*)"', outro), ['', 'outro/close.mp4'])
        bg = re.search(r'<select id=green_bg>(.*?)</select>', p, re.S).group(1)
        self.assertEqual(re.findall(r'value="([^"]*)"', bg), ['', 'broll/backgrounds/studio.jpg'])
        self.assertIn('id=o_green ', p)
        self.assertIn('id=go', p)
        self.assertIn('data-slug="%s"' % self.slug, p)            # the new recording is offered
        self.assertIn('touch-action:pan-y', p)
        self.assertNotIn('Render', re.sub(r'<script>.*?</script>', '', p, flags=re.S).replace('renders', ''))

    def test_help_lists_every_folder(self):
        p = self.page()
        hp = section(p, 'help')
        rest = p.replace(hp, '')
        self.assertIn('Where things go', hp)
        for f in prerun.FOLDERS:
            self.assertIn(f['path'], hp, f)
            # and under its option on the page itself
            self.assertRegex(rest, r'data-folder=%s>[^<]*%s' % (f['key'], re.escape(f['path'])), f)
        self.assertIn('free/', hp)
        for label, what in prerun.OPTION_HELP:
            self.assertIn(html.escape(what), hp)
        keys = {f['key'] for f in prerun.FOLDERS}
        self.assertTrue({'recordings', 'broll', 'backgrounds', 'intro', 'outro', 'music', 'sounds', 'photos',
                         'stickers'} <= keys)

    def test_script_help_lists_every_code(self):
        sc = section(self.page(), 'codes')
        for code, what in script.CODES:
            self.assertIn(html.escape(code), sc)
            self.assertIn(html.escape(what), sc)
        self.assertIn('/yt/script-template.txt', self.page())

    def test_template_download_parses_clean(self):
        t = prerun.template_text()
        for code, what in script.CODES:
            self.assertIn(code, t)
        hashed = [ln for ln in t.splitlines() if ln.startswith('#')]
        self.assertTrue(any('[image' in ln for ln in hashed))
        sample = [ln for ln in t.splitlines() if ln.strip() and not ln.startswith('#')]
        self.assertEqual(len(sample), 5)
        plain, codes = script.parse(t)
        kinds = [c['code'].split()[0] for c in codes]
        self.assertEqual(sorted(set(kinds)), ['broll', 'image', 'text'])
        self.assertEqual(len(codes), sum(ln.count('[') - ln.count('[/]') for ln in sample))
        self.assertTrue(any('close' in c for c in codes))    # [/] closes the broll
        self.assertFalse(any('#' in w for w in plain))

    def test_untrusted_text_escaped(self):
        s = edit.new_project(self.root, '<b>x</b>', '<img src=x>.mp4', {})
        presets.save(self.root, '</script><i>', {'options': {}})
        p = self.page()
        self.assertNotIn('<b>x</b>', p)
        self.assertNotIn('<img src=x>', p)
        self.assertNotIn('</script><i>', p)
        self.assertIn(s, p)

    def test_paused_listed_with_copy_and_continue(self):
        projects.job_update(self.root, self.slug, state='waiting')
        p = self.page()
        pz = section(p, 'paused')
        self.assertIn('⏸ Waiting for you in Claude', pz)
        self.assertIn('📋 Copy for Claude', pz)
        m = re.search(r'data-copy="([^"]*)"', pz)
        text = html.unescape(m.group(1))
        first, how = text.split('\n')         # final review I6: the slug line plus a one-line how-to
        self.assertEqual(first, 'YouTube project: %s' % self.slug)
        self.assertIn('python3 %s/tools/youtube/ytcli.py' % editorconf.WORK, how)
        self.assertIn('run_command', how)
        self.assertIn('render only when Ed says so', how)
        self.assertIn('▶ Continue without me', pz)
        self.assertNotIn('value="%s"' % self.slug, section(p, 'newrec'))   # no longer a new recording

    def note_ed(self, *notes):
        ed = edit.load(self.root, self.slug)
        ed['notes'] = list(notes)
        edit.save(self.root, self.slug, ed, ed['rev'])

    ASKED = {'id': 'n1', 't': 750.0, 'status': 'open', 'thread': [{'at': 'x', 'text': 'cut it'}], 'seen': 1,
             'reply': 'Which part?'}

    def test_prerun_card_counts_notes_needing_ed(self):
        projects.job_update(self.root, self.slug, state='ready')
        self.note_ed(self.ASKED, dict(self.ASKED, id='n2'),
                     {'id': 'n3', 't': 1, 'status': 'open', 'thread': [{'at': 'x', 'text': 'new one'}]},   # never sent: not counted
                     {'id': 'n4', 't': 1, 'status': 'done', 'thread': [{'at': 'x', 'text': 'ok'}], 'seen': 1, 'reply': 'Done.'})
        rows = {p['slug']: p for p in prerun.yt_projects(self.root)}
        self.assertEqual(rows[self.slug]['note_asks'], 2)
        kw = (presets.load(self.root), prerun.last_preset(self.root), prerun.library(self.lib))
        app = prerun.page(prerun.yt_projects(self.root), *kw, app=True)
        self.assertIn('<a href="/edit?slug=%s">❓ 2 notes need your answer</a>' % self.slug, app)
        self.assertIn('❓ 2 notes need your answer', prerun.page(prerun.yt_projects(self.root), *kw))     # text without the link
        self.note_ed(self.ASKED)
        self.assertIn('❓ 1 note needs your answer', prerun.page(prerun.yt_projects(self.root), *kw, app=True))
        projects.job_update(self.root, self.slug, state='waiting')               # a paused card shows it too
        self.assertIn('❓ 1 note needs your answer', section(prerun.page(prerun.yt_projects(self.root), *kw, app=True), 'paused'))

    def test_answered_note_leaves_the_count(self):
        projects.job_update(self.root, self.slug, state='ready')
        self.note_ed(self.ASKED)
        self.assertEqual(prerun.yt_projects(self.root)[0]['note_asks'], 1)
        ed = edit.load(self.root, self.slug)
        ed['notes'][0]['thread'].append({'at': 'y', 'text': 'the second part'})     # Ed replied: new for Claude again
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.assertEqual(prerun.yt_projects(self.root)[0]['note_asks'], 0)
        self.assertNotIn('need your answer', self.page())
        ed = edit.load(self.root, self.slug)
        ed['notes'] = [dict(self.ASKED)]
        edit.save(self.root, self.slug, ed, ed['rev'])
        ed = edit.load(self.root, self.slug)
        ed['notes'] = []                                                              # deleted
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.assertEqual(prerun.yt_projects(self.root)[0]['note_asks'], 0)

    def test_waiting_project_with_failed_notes_pass_shows_continue_and_retry(self):
        self.note_ed({'id': 'n1', 't': 1, 'status': 'open', 'thread': [{'at': 'x', 'text': 'cut it'}]})
        projects.job_update(self.root, self.slug, state='waiting')
        name = os.path.basename(projects.queue_request(self.root, 'yt_notes', self.slug, {'prev_state': 'waiting'}))
        qd = os.path.join(self.root, 'queue')
        os.makedirs(os.path.join(qd, 'failed'))
        os.replace(os.path.join(qd, name), os.path.join(qd, 'failed', name))
        projects.job_update(self.root, self.slug, state='needs you', request=name)
        pz = section(self.page(), 'paused')
        self.assertIn('▶ Continue without me', pz)
        self.assertIn('↻ Retry', pz)
        self.assertEqual(self.page().count('↻ Retry'), 1)             # not listed twice
        projects.job_update(self.root, self.slug, state='needs you', request='20261201T000000-%s-yt_render.json' % self.slug)
        self.assertNotIn('▶ Continue without me', self.page())        # another kind of failure: only Retry
        self.assertIn('↻ Retry', self.page())

    def test_page_links_editor_for_ready_project(self):
        projects.job_update(self.root, self.slug, state='ready')
        projs = prerun.yt_projects(self.root)
        kw = (presets.load(self.root), prerun.last_preset(self.root), prerun.library(self.lib))
        app = prerun.page(projs, *kw, app=True)
        self.assertIn('href="/edit?slug=%s"' % self.slug, app)
        self.assertIn('✏️ Open editor', app)
        self.assertNotIn('/edit?slug=', prerun.page(projs, *kw))        # not the app: no link
        projects.job_update(self.root, self.slug, state='waiting')      # paused is past its first pass too
        self.assertIn('href="/edit?slug=%s"' % self.slug, prerun.page(prerun.yt_projects(self.root), *kw, app=True))
        projects.job_update(self.root, self.slug, state='new')          # a new recording has no editor yet
        self.assertNotIn('/edit?slug=', prerun.page(prerun.yt_projects(self.root), *kw, app=True))

    def test_presets_and_last_preset_in_page(self):
        presets.save(self.root, 'Fireside', {'options': {'trim_ends': True}, 'start_words': 'welcome', 'end_words': 'bye'})
        presets.save(self.root, 'Ed', {'options': {}})
        prerun.set_last_preset(self.root, 'Fireside')
        p = self.page()
        self.assertRegex(p, r'<option selected value="Fireside">')
        data = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', p, re.S).group(1))
        self.assertEqual(data['presets']['Fireside']['start_words'], 'welcome')
        self.assertEqual(data['defaults'], steps.OPTION_DEFAULTS)

    def test_no_new_recording_says_where_to_drop(self):
        projects.job_update(self.root, self.slug, state='queued')
        p = self.page()
        self.assertIn('Nothing new in videos/in/youtube', p)


class Go(Base):
    def body(self, **kw):
        b = {'slug': self.slug, 'title': 'My Talk!', 'script': 'Hi [image a, right] there',
             'options': {'lucky': False, 'trim_ends': True, 'start_words': 'welcome to fireside', 'end_words': 'bye',
                         'cut_silence': False, 'intro': 'intro/Fireside open.mp4', 'broll': 'both',
                         'green': {'on': True, 'background': 'broll/backgrounds/studio.jpg'}},
             'preset': None}
        b.update(kw)
        return b

    def test_start_queues_with_options(self):
        self.assertEqual(prerun.go(self.root, self.lib, self.body()), self.slug)
        q = self.queue()
        self.assertEqual(len(q), 1)
        self.assertTrue(q[0].endswith('-%s-yt_start.json' % self.slug))
        ed = edit.load(self.root, self.slug)
        o = ed['options']
        self.assertEqual(set(o), set(steps.OPTION_DEFAULTS) | {'start_words', 'end_words', 'music_file'})
        self.assertEqual((o['trim_ends'], o['cut_silence'], o['cut_fillers'], o['broll'], o['music']),
                         (True, False, True, 'both', 'mine'))
        self.assertEqual((o['start_words'], o['end_words'], o['music_file']), ('welcome to fireside', 'bye', None))
        self.assertEqual(o['intro'], 'intro/Fireside open.mp4')
        self.assertEqual(o['green'], {'on': True, 'background': 'broll/backgrounds/studio.jpg'})
        self.assertEqual((ed['title'], ed['script']), ('My Talk!', 'Hi [image a, right] there'))
        P = projects.load(self.root, self.slug)
        self.assertEqual((P['title'], P['job']['state']), ('My Talk!', 'queued'))

    def test_notes_are_saved_as_chat_notes_and_blank_is_dropped(self):
        prerun.go(self.root, self.lib, self.body(notes='  Use the second file first.\nCut the intro talk.  '))
        self.assertEqual(edit.load(self.root, self.slug)['chat_notes'], 'Use the second file first.\nCut the intro talk.')

    def test_blank_notes_leave_no_chat_notes(self):
        prerun.go(self.root, self.lib, self.body(notes='   '))
        self.assertNotIn('chat_notes', edit.load(self.root, self.slug))

    def test_bad_notes_refused(self):
        for bad in (5, ['a'], 'x' * (prerun.NOTES_MAX + 1)):
            with self.assertRaises(ValueError, msg=bad):
                prerun.go(self.root, self.lib, self.body(notes=bad))
        self.assertEqual(self.queue(), [])

    def test_page_has_a_notes_box(self):
        self.assertIn('<textarea id=notes', prerun.page([], {}, None, prerun.library(self.lib)))

    def _script_file(self, name, text):
        p = os.path.join(self.lib, 'scripts', name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            f.write(text)

    def test_library_lists_only_text_scripts(self):
        self._script_file('talk.txt', 'a')
        self._script_file('ideas.md', 'b')
        self._script_file('video.mp4', 'c')
        self.assertEqual(prerun.library(self.lib)['scripts'], ['scripts/ideas.md', 'scripts/talk.txt'])

    def test_script_file_is_read_when_the_box_is_empty(self):
        self._script_file('talk.txt', 'Hello [image a, right] world\n')
        prerun.go(self.root, self.lib, self.body(script='', script_file='scripts/talk.txt'))
        self.assertEqual(edit.load(self.root, self.slug)['script'], 'Hello [image a, right] world')

    def test_typed_script_beats_the_file(self):
        self._script_file('talk.txt', 'from the file')
        prerun.go(self.root, self.lib, self.body(script='typed', script_file='scripts/talk.txt'))
        self.assertEqual(edit.load(self.root, self.slug)['script'], 'typed')

    def test_script_file_must_be_one_of_the_listed_files(self):
        self._script_file('talk.txt', 'x')
        for bad in ('scripts/../talk.txt', '/etc/passwd', 'scripts/missing.txt', 5, 'intro/x.mp4'):
            with self.assertRaises(ValueError, msg=bad):
                prerun.go(self.root, self.lib, self.body(script='', script_file=bad))
        self.assertEqual(self.queue(), [])

    def test_page_offers_the_script_files(self):
        self._script_file('talk.txt', 'x')
        p = prerun.page([], {}, None, prerun.library(self.lib))
        self.assertIn('<select id=scriptfile>', p)
        self.assertIn('scripts/talk.txt', p)
        self.assertIn('videos/library/scripts', p)

    def test_go_twice_refused(self):
        prerun.go(self.root, self.lib, self.body())
        with self.assertRaises(ytjobs.JobRefused) as e:
            prerun.go(self.root, self.lib, self.body())
        self.assertEqual(e.exception.code, 409)
        self.assertEqual(len(self.queue()), 1)

    def test_bad_options_refused(self):
        for bad in ({'lucky': 'yes'}, {'broll': 'all'}, {'intro': '../etc/passwd'}, {'intro': 'outro/close.mp4'},
                    {'green': {'on': True, 'background': 'music/x.mp3'}}, {'nope': 1}, {'start_words': 5},
                    {'green': True}):
            with self.assertRaises(ValueError, msg=bad):
                prerun.go(self.root, self.lib, self.body(options=bad))
        for bad in ({'title': ''}, {'title': 5}, {'script': 5}, {'slug': '../x'}, {'preset': 'missing'}):
            with self.assertRaises((ValueError, ytjobs.JobRefused), msg=bad):
                prerun.go(self.root, self.lib, self.body(**bad))
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.state(), 'new')

    def test_video_changes_not_saved_to_preset(self):
        presets.save(self.root, 'Fireside', {'options': {'lucky': False, 'broll': 'off'}, 'start_words': 'w',
                                             'end_words': 'b'})
        before = presets.load(self.root)
        prerun.go(self.root, self.lib, self.body(preset='Fireside', options={'lucky': True, 'broll': 'free'}))
        self.assertEqual(presets.load(self.root), before)
        self.assertEqual(prerun.last_preset(self.root), 'Fireside')
        o = edit.load(self.root, self.slug)['options']
        self.assertEqual((o['lucky'], o['broll']), (True, 'free'))
        self.assertEqual((o['start_words'], o['end_words']), ('w', 'b'))   # not on the page: the preset's

    def test_go_without_preset_clears_last_preset(self):
        presets.save(self.root, 'U', {'options': {}})
        prerun.set_last_preset(self.root, 'U')
        prerun.go(self.root, self.lib, self.body(preset=None))
        self.assertIsNone(prerun.last_preset(self.root))

    def test_trim_needs_start_or_end_words(self):
        with self.assertRaises(ValueError) as e:
            prerun.go(self.root, self.lib, self.body(options={'trim_ends': True, 'start_words': ' ',
                                                              'end_words': None}))
        self.assertIn('Trim the ends needs start or end words', str(e.exception))
        self.assertEqual(self.queue(), [])
        prerun.go(self.root, self.lib, self.body(options={'trim_ends': True, 'end_words': 'bye'}))
        self.assertEqual(len(self.queue()), 1)

    def test_long_library_list_sorted(self):
        d = os.path.join(self.lib, 'outro')
        for n in ('z.mp4', 'b.mp4', 'm.mp4'):
            open(os.path.join(d, n), 'wb').close()
        from unittest import mock
        with mock.patch.object(prerun, 'LIST_MAX', 2):
            got = prerun.library(self.lib)['outro']
        self.assertEqual(len(got), 2)
        self.assertEqual(got, sorted(got))

    def test_empty_script_stored_as_none(self):
        prerun.go(self.root, self.lib, self.body(script='   '))
        self.assertIsNone(edit.load(self.root, self.slug)['script'])


class Continue(Base):
    def test_continue_queues_and_clears_wait_line(self):
        projects.add_needs(self.root, self.slug, [steps.WAIT_LINE % self.slug, 'other line'])
        projects.job_update(self.root, self.slug, state='waiting')
        ytjobs.queue_continue(self.root, self.slug)
        q = self.queue()
        self.assertEqual(len(q), 1)
        self.assertTrue(q[0].endswith('-yt_continue.json'))
        job = projects.load(self.root, self.slug)['job']
        self.assertEqual(job['state'], 'queued')
        self.assertEqual(job['needs'], ['other line'])
        with self.assertRaises(ytjobs.JobRefused):
            ytjobs.queue_continue(self.root, self.slug)

    def test_continue_only_when_waiting(self):
        with self.assertRaises(ytjobs.JobRefused):
            ytjobs.queue_continue(self.root, self.slug)
        self.assertEqual(self.queue(), [])

    def test_render_only_when_ready(self):
        with self.assertRaises(ytjobs.JobRefused):
            ytjobs.queue_render(self.root, self.slug)
        projects.job_update(self.root, self.slug, state='ready')
        ytjobs.queue_render(self.root, self.slug)
        self.assertTrue(self.queue()[0].endswith('-yt_render.json'))
        self.assertEqual(self.state(), 'render queued')

    def test_movie_project_refused(self):
        os.makedirs(os.path.join(self.root, 'film'))
        with open(os.path.join(self.root, 'film', 'project.json'), 'w') as f:
            json.dump({'kind': 'movie', 'slug': 'film', 'job': {'state': 'ready'}}, f)
        for fn in (ytjobs.queue_continue, ytjobs.queue_render):
            with self.assertRaises(ValueError):
                fn(self.root, 'film')


class Joining(Base):
    def setUp(self):
        super().setUp()
        self.b = edit.new_project(self.root, 'Part B', 'b.mp4', {})
        self.c = edit.new_project(self.root, 'Part C', 'c.mp4', {})

    def body(self, **kw):
        b = {'slug': self.slug, 'title': 'My Talk', 'script': None, 'options': {}, 'preset': None}
        b.update(kw)
        return b

    def test_join_in_tap_order_makes_one_project_with_the_order_and_merges_the_rest(self):
        prerun.go(self.root, self.lib, self.body(slug=self.c, join=[self.c, self.slug, self.b]))
        ed = edit.load(self.root, self.c)
        self.assertEqual(ed['join'], ['c.mp4', 'My Talk.mp4', 'b.mp4'])
        self.assertEqual(ed['source'], 'c.mp4')
        self.assertEqual(self.state(self.c), 'queued')
        self.assertEqual((self.state(self.slug), self.state(self.b)), ('merged', 'merged'))
        self.assertEqual(len(self.queue()), 1)
        self.assertEqual([p['slug'] for p in prerun.yt_projects(self.root) if p['state'] == 'merged'], sorted([self.slug, self.b]))

    def test_merged_recordings_are_not_offered_or_listed_as_others(self):
        prerun.go(self.root, self.lib, self.body(slug=self.c, join=[self.c, self.slug]))
        page = self.page()
        self.assertNotIn('My Talk.mp4', page.split('<h3>Recording')[1].split('</div><!--/newrec-->')[0])
        self.assertNotIn('merged', page.lower().replace('merged_', ''))

    def test_bad_joins_refused_and_nothing_changes(self):
        for bad in ([self.slug], [self.slug, self.slug], [self.slug, 'nope'], [self.b, self.slug], 'a', [self.slug, 5]):
            with self.assertRaises((ValueError, ytjobs.JobRefused), msg=bad):
                prerun.go(self.root, self.lib, self.body(join=bad))
        prerun.go(self.root, self.lib, self.body(slug=self.b, join=[self.b, self.c]))
        with self.assertRaises((ValueError, ytjobs.JobRefused)):         # c is merged now
            prerun.go(self.root, self.lib, self.body(join=[self.slug, self.c]))
        self.assertEqual(self.state(self.slug), 'new')
        self.assertEqual(len(self.queue()), 1)

    def test_page_lists_every_new_recording_with_a_tick_and_order_number(self):
        recs = self.page().split('<h3>Recording')[1].split('<!--/newrec-->')[0]
        for src in ('My Talk.mp4', 'b.mp4', 'c.mp4'):
            self.assertIn(src, recs)
        self.assertIn('type=checkbox', recs)
        self.assertIn('class=ord', recs)


if __name__ == '__main__':
    unittest.main()

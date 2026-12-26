"""Free media search and download (Task 8b). No network: sources and the opener are fakes."""
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
from unittest import mock

import helpers  # noqa: F401
from youtube import free


def raw(lic, name='a'):
    return {'url': 'https://upload.wikimedia.org/%s.mp4' % name, 'license': lic, 'source': 'Fake', 'title': name,
            'author': 'Ann', 'page': 'https://upload.wikimedia.org/p/%s' % name, 'preview': None, 'size': 0}


class Opener:
    def __init__(self, data=b'abc'):
        self.data, self.urls = data, []

    def __call__(self, url):
        self.urls.append(url)
        return io.BytesIO(self.data)


PUBLIC = {'upload.wikimedia.org': ['93.184.216.34'], 'videos.pexels.com': ['93.184.216.35'],
          'cdn.pixabay.com': ['93.184.216.36'], 'pixabay.com': ['93.184.216.37']}


class NoDns(unittest.TestCase):
    def setUp(self):
        self.ips = dict(PUBLIC)
        p = mock.patch.object(free, 'resolver', lambda h: self.ips.get(h, ['93.184.216.40']))
        p.start()
        self.addCleanup(p.stop)


class SearchTest(NoDns):
    def test_license_filter_drops_cc_by(self):
        lics = ['CC0', 'CC BY 4.0', 'CC BY-SA 3.0', 'CC BY-NC 2.0', 'Public domain', 'pdm', 'unknown',
                'Pexels License (free, no credit needed)', 'Pixabay License', '', None]
        src = [('fake', False, lambda q, k, key: [raw(l, 'n%d' % i) for i, l in enumerate(lics)])]
        hits = free.search('broll', 'sea', n=20, sources=src)
        self.assertEqual([h['license'] for h in hits], ['CC0', 'PDM', 'PDM', 'Pexels', 'Pixabay'])
        self.assertTrue(all(h['license'] in free.ALLOWED for h in hits))

    def test_n_and_non_https(self):
        rows = [raw('CC0', 'a%d' % i) for i in range(10)] + [dict(raw('CC0', 'z'), url='http://upload.wikimedia.org/z.mp4')]
        hits = free.search('sounds', 'x', n=3, sources=[('f', False, lambda q, k, key: rows)])
        self.assertEqual(len(hits), 3)
        self.assertEqual(free.search('sounds', 'x', sources=[('f', False, lambda q, k, key: rows[-1:])]), [])

    def secrets(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(free, 'SECRETS', d)     # never the real secrets folder
        p.start()
        self.addCleanup(p.stop)
        return d

    def test_missing_key_skips_source_with_note(self):
        d = self.secrets()
        called = []
        src = [('pexels', True, lambda q, k, key: called.append(1) or []),
               ('free', False, lambda q, k, key: [raw('CC0')])]
        notes = []
        hits = free.search('broll', 'sea', sources=src, notes=notes)
        self.assertEqual(len(hits), 1)
        self.assertEqual(called, [])
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].startswith('free broll: no key for pexels'))
        self.assertIn(os.path.join(d, 'pexels.key'), notes[0])

    def test_key_file_name_from_env_and_used(self):
        """Final review I4: the key file name is JOB_PEXELS_KEY_FILE (default pexels.key)."""
        d = self.secrets()
        with open(os.path.join(d, 'px.txt'), 'w') as f:
            f.write(' k123 \n')
        got = []
        src = [('pexels', True, lambda q, k, key: got.append(key) or [])]
        with mock.patch.dict(os.environ, {'JOB_PEXELS_KEY_FILE': 'px.txt'}):
            notes = []
            free.search('broll', 'sea', sources=src, notes=notes)
        self.assertEqual((got, notes), (['k123'], []))
        self.assertEqual(free.key_path('pexels'), os.path.join(d, 'pexels.key'))

    @unittest.skipIf(os.geteuid() == 0, 'root reads any file')
    def test_unreadable_key_says_so(self):
        d = self.secrets()
        k = os.path.join(d, 'pexels.key')
        with open(k, 'w') as f:
            f.write('k')
        os.chmod(k, 0)
        notes = []
        free.search('broll', 'sea', sources=[('pexels', True, lambda q, kd, key: [])], notes=notes)
        self.assertEqual(len(notes), 1)
        self.assertIn('cannot be read', notes[0])
        self.assertIn(k, notes[0])
        self.assertNotIn("'k'", notes[0])

    def test_sources_need_no_cockpit_module(self):
        """Final review I4: Pexels and Commons are parsed here (the live work/ folder has no cockpit/)."""
        with open(free.__file__, encoding='utf-8') as f:
            self.assertNotIn('cockpit', f.read().split('"""', 2)[2])
        calls = []

        def get_json(url, headers=None):
            calls.append((url, headers))
            if 'pexels' in url:
                return {'videos': [{'id': 7, 'duration': 5, 'url': 'https://www.pexels.com/video/7/', 'image': 'i',
                                    'user': {'name': 'Ann'},
                                    'video_files': [{'file_type': 'video/mp4', 'width': 3840, 'link': 'https://v/4k'},
                                                    {'file_type': 'video/mp4', 'width': 1920, 'link': 'https://v/hd'}]}]}
            return {'query': {'pages': {'1': {'index': 1, 'title': 'File:Sea.webm', 'imageinfo': [{
                'url': 'https://upload.wikimedia.org/sea.webm', 'thumburl': 't', 'descriptionurl': 'https://c/p',
                'size': 9, 'extmetadata': {'LicenseShortName': {'value': 'CC0'}, 'Artist': {'value': '<b>Bo</b>'}}}]}}}}
        with mock.patch.object(free, '_get_json', get_json):
            px = free._pexels('sea', 'broll', 'KEY')
            cm = free._commons('sea', 'broll', None)
            au = free._commons('sea', 'sounds', None)
        self.assertEqual((px[0]['url'], px[0]['author'], px[0]['source']), ('https://v/hd', 'Ann', 'Pexels'))
        self.assertIn('no credit', px[0]['license'])
        self.assertEqual(calls[0][1], {'Authorization': 'KEY'})
        self.assertEqual((cm[0]['url'], cm[0]['license'], cm[0]['author'], cm[0]['title']),
                         ('https://upload.wikimedia.org/sea.webm', 'CC0', 'Bo', 'Sea'))
        self.assertIn('filetype%3Avideo', calls[1][0])
        self.assertIn('filetype%3Aaudio', calls[2][0])
        self.assertEqual(au[0]['url'], 'https://upload.wikimedia.org/sea.webm')

    def test_failing_source_does_not_stop_others(self):
        def boom(q, k, key):
            raise OSError('down')
        notes = []
        hits = free.search('music', 'x', sources=[('a', False, boom), ('b', False, lambda q, k, key: [raw('CC0')])],
                           notes=notes)
        self.assertEqual(len(hits), 1)
        self.assertIn('a failed', notes[0])

    def test_normalize(self):
        for s, want in (('Public domain, non-commercial', None), ('PUBLIC DOMAIN', 'PDM'), ('CC0 (no attribution required)', 'CC0'),
                        ('Attribution required', None), ('CC-BY', None), ('Creative Commons Attribution', None),
                        ('Pixabay Content License (free for commercial use)', 'Pixabay'), ('Non Commercial', None),
                        ('cc0 sharealike', None), (' pdm ', 'PDM'),
('CC0 1.0', 'CC0'), ('Public Domain Mark', 'PDM'), ('CC BY 4.0', None),
                        ('cc-by-sa', None), ('Attribution-NonCommercial', None), ('GPL', None)):
            self.assertEqual(free.normalize(s), want, s)


class PixabayTest(NoDns):
    SECRET = 'PXKEY-SECRET-123'

    def secrets(self, key=SECRET):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(free, 'SECRETS', d)     # never the real secrets folder
        p.start()
        self.addCleanup(p.stop)
        if key is not None:
            with open(os.path.join(d, 'pixabay.key'), 'w') as f:
                f.write(key + '\n')
        return d

    def vid(self, **kw):
        v = {'id': 9, 'pageURL': 'https://pixabay.com/videos/sea-9/?key=LEAK', 'duration': 12, 'user': 'Ann',
             'videos': {'large': {'url': 'https://cdn.pixabay.com/video/l.mp4', 'width': 1920, 'height': 1080, 'size': 900},
                        'medium': {'url': 'https://cdn.pixabay.com/video/m.mp4', 'width': 1280, 'height': 720, 'size': 500},
                        'small': {'url': 'https://cdn.pixabay.com/video/s.mp4', 'width': 960, 'height': 540, 'size': 200},
                        'tiny': {'url': 'https://cdn.pixabay.com/video/t.mp4', 'width': 640, 'height': 360, 'size': 90}}}
        v.update(kw)
        return v

    def test_search_normalised_hits_and_request(self):
        self.secrets()
        calls = []

        def gj(url, headers=None):
            calls.append(url)
            return {'hits': [self.vid()]}
        notes = []
        with mock.patch.object(free, '_get_json', gj):
            hits = free.search('broll', 'sea waves', sources=[('pixabay', True, free._pixabay)], notes=notes)
        self.assertEqual(notes, [])
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith('https://pixabay.com/api/videos/?'))
        self.assertIn('per_page=6', calls[0])
        self.assertIn('q=sea%20waves', calls[0].replace('+', '%20'))
        self.assertEqual(len(hits), 1)
        h = hits[0]
        self.assertEqual((h['license'], h['url'], h['author'], h['source']),
                         ('Pixabay', 'https://cdn.pixabay.com/video/m.mp4', 'Ann', 'Pixabay'))
        self.assertEqual(h['page'], 'https://pixabay.com/videos/sea-9/')
        self.assertNotIn('LEAK', json.dumps(h))
        self.assertNotIn(self.SECRET, json.dumps(h))

    def test_the_rendition_thumbnail_is_the_preview_when_it_is_a_string(self):
        self.secrets()
        v = self.vid()
        v['videos']['medium']['thumbnail'] = 'https://cdn.pixabay.com/video/m.jpg'
        w = self.vid()
        w['videos']['medium']['thumbnail'] = {'x': 1}
        with mock.patch.object(free, '_get_json', lambda url, headers=None: {'hits': [v, w]}):
            hits = free._pixabay('sea', 'broll', self.SECRET)
        self.assertEqual([h['preview'] for h in hits], ['https://cdn.pixabay.com/video/m.jpg', None])

    def test_license_is_ours_not_the_response(self):
        self.secrets()
        v = self.vid(license='CC BY', licence='something')
        with mock.patch.object(free, '_get_json', lambda u, headers=None: {'hits': [v]}):
            raw_hits = free._pixabay('x', 'broll', self.SECRET)
        self.assertEqual(raw_hits[0]['license'], 'Pixabay Content License')

    def test_rendition_pick(self):
        r = {k: dict(v) for k, v in self.vid()['videos'].items()}
        self.assertEqual(free._pixabay_pick(r)['url'], 'https://cdn.pixabay.com/video/m.mp4')
        low = {k: r[k] for k in ('small', 'tiny')}
        self.assertEqual(free._pixabay_pick(low)['url'], 'https://cdn.pixabay.com/video/s.mp4')
        self.assertIsNone(free._pixabay_pick({'large': {'url': '', 'width': 1920, 'height': 1080}}))

    def test_missing_key_skips_with_note(self):
        d = self.secrets(key=None)
        called = []
        notes = []
        hits = free.search('broll', 'sea', sources=[('pixabay', True, lambda q, k, key: called.append(1) or [])],
                           notes=notes)
        self.assertEqual((hits, called), ([], []))
        self.assertEqual(notes, ['free broll: no key for pixabay (no file %s)' % os.path.join(d, 'pixabay.key')])

    def test_empty_key_and_env_name(self):
        d = self.secrets(key='  ')
        notes = []
        free.search('broll', 'sea', sources=[('pixabay', True, lambda q, k, key: [])], notes=notes)
        self.assertIn('no key for pixabay', notes[0])
        with open(os.path.join(d, 'pb.txt'), 'w') as f:
            f.write('abc')
        with mock.patch.dict(os.environ, {'JOB_PIXABAY_KEY_FILE': 'pb.txt'}):
            self.assertEqual(free.key_path('pixabay'), os.path.join(d, 'pb.txt'))
            self.assertEqual(free.key_for('pixabay'), 'abc')

    def test_default_sources(self):
        self.assertIn('pixabay', [s[0] for s in free.default_sources('broll')])
        for kind in ('sounds', 'music'):
            self.assertNotIn('pixabay', [s[0] for s in free.default_sources(kind)])
        self.secrets(key=None)
        notes = []
        with mock.patch.object(free, '_get_json', lambda u, headers=None: {}), \
                mock.patch.object(free, '_openverse', lambda q, k, key: []), \
                mock.patch.object(free, '_commons', lambda q, k, key: []):
            free.search('sounds', 'x', notes=notes)
        self.assertEqual(notes, [])          # silent skip

    def test_key_not_in_errors_or_notes(self):
        self.secrets()

        def gj(url, headers=None):
            raise urllib.error.URLError('failed for ' + url)
        notes = []
        with mock.patch.object(free, '_get_json', gj):
            free.search('broll', 'sea', sources=[('pixabay', True, free._pixabay)], notes=notes)
            with self.assertRaises(free.FreeError) as cm:
                free._pixabay('sea', 'broll', self.SECRET)
        self.assertEqual(len(notes), 1)
        self.assertNotIn(self.SECRET, notes[0])
        self.assertNotIn(self.SECRET, str(cm.exception))
        self.assertIsNone(cm.exception.__cause__)
        self.assertTrue(cm.exception.__suppress_context__)

    def test_key_not_in_license_json(self):
        self.secrets()
        with mock.patch.object(free, '_get_json', lambda u, headers=None: {'hits': [self.vid()]}):
            hit = free.search('broll', 'sea', sources=[('pixabay', True, free._pixabay)])[0]
        lib = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, lib, True)
        p = free.fetch(hit, 'broll', lib=lib, opener=Opener(b'v'), now=0)
        with open(p + '.license.json') as f:
            txt = f.read()
        meta = json.loads(txt)
        self.assertEqual((meta['license'], meta['url']), ('Pixabay', 'https://pixabay.com/videos/sea-9/'))
        self.assertNotIn(self.SECRET, txt)
        self.assertNotIn('key=', txt)

    def test_bad_hosts_dropped(self):
        self.secrets()
        bad = ['https://evil.example.com/a.mp4', 'http://cdn.pixabay.com/a.mp4', 'https://127.0.0.1/a.mp4',
               'https://cdn.pixabay.com.evil.com/a.mp4', 'https://upload.wikimedia.org/a.mp4',
               'https://videos.pexels.com/a.mp4']
        rows = [{'id': i, 'pageURL': 'https://pixabay.com/videos/x/', 'user': 'a',
                 'videos': {'medium': {'url': u, 'width': 1280, 'height': 720}}} for i, u in enumerate(bad)]
        rows.append(self.vid())
        with mock.patch.object(free, '_get_json', lambda u, headers=None: {'hits': rows}):
            hits = free.search('broll', 'sea', n=20, sources=[('pixabay', True, free._pixabay)])
        self.assertEqual([h['url'] for h in hits], ['https://cdn.pixabay.com/video/m.mp4'])
        self.assertTrue(free.host_ok('https://cdn.pixabay.com/a.mp4', free.SOURCE_HOSTS['pixabay']))
        self.assertTrue(free.host_ok('https://pixabay.com/a', free.SOURCE_HOSTS['pixabay']))
        self.assertFalse(free.host_ok('https://videos.pexels.com/a.mp4', free.SOURCE_HOSTS['pixabay']))
        self.ips['cdn.pixabay.com'] = ['10.0.0.9']
        self.assertFalse(free.host_ok('https://cdn.pixabay.com/a.mp4', free.SOURCE_HOSTS['pixabay']))

    def test_redirect_checks_apply_to_pixabay_hosts(self):
        import urllib.request
        h = free._Redirects()
        req = urllib.request.Request('https://cdn.pixabay.com/a.mp4')
        self.assertEqual(h.redirect_request(req, None, 302, 'F', {}, '/b.mp4').full_url, 'https://cdn.pixabay.com/b.mp4')
        with self.assertRaises(free.FreeError):
            free._Redirects().redirect_request(req, None, 302, 'F', {}, 'https://evil.example.com/x')

    def test_n_capped_at_six_per_request(self):
        self.secrets()
        urls = []
        with mock.patch.object(free, '_get_json', lambda u, headers=None: urls.append(u) or {'hits': []}):
            free._pixabay('x', 'broll', 'K', )
            free._pixabay('x', 'sounds', 'K')
        self.assertEqual(len(urls), 1)       # no audio API: sounds never asks


class PhotosTest(NoDns):
    SECRET = PixabayTest.SECRET
    secrets = PixabayTest.secrets

    def pic(self, **kw):
        v = {'id': 5, 'pageURL': 'https://pixabay.com/photos/cat-5/?key=LEAK', 'user': 'Bo',
             'largeImageURL': 'https://cdn.pixabay.com/photo/l.jpg', 'webformatURL': 'https://cdn.pixabay.com/photo/w.jpg',
             'previewURL': 'https://cdn.pixabay.com/photo/p.jpg'}
        v.update(kw)
        return v

    def test_photos_only_no_credit_licences(self):
        self.secrets()
        urls = []

        def gj(url, headers=None):
            urls.append(url)
            if url.startswith('https://pixabay.com/api/?'):
                return {'hits': [self.pic(), self.pic(id=6, largeImageURL=None, webformatURL=None)]}
            return {'query': {'pages': {
                '1': {'title': 'File:Ok.jpg', 'index': 1, 'imageinfo': [{'url': 'https://upload.wikimedia.org/a/Ok.jpg', 'thumburl': 'https://upload.wikimedia.org/t/Ok.jpg',
                      'descriptionurl': 'https://commons.wikimedia.org/wiki/File:Ok.jpg', 'size': 5,
                      'extmetadata': {'LicenseShortName': {'value': 'CC0'}, 'Artist': {'value': '<b>Cy</b>'}}}]},
                '2': {'title': 'File:By.jpg', 'index': 2, 'imageinfo': [{'url': 'https://upload.wikimedia.org/a/By.jpg',
                      'extmetadata': {'LicenseShortName': {'value': 'CC BY 4.0'}}}]},
                '3': {'title': 'File:Anim.gif', 'index': 3, 'imageinfo': [{'url': 'https://upload.wikimedia.org/a/Anim.gif',
                      'extmetadata': {'LicenseShortName': {'value': 'CC0'}}}]}}}}
        notes = []
        with mock.patch.object(free, '_get_json', gj):
            hits = free.search('photos', 'cat', n=24, notes=notes)
        self.assertEqual(notes, [])
        self.assertTrue(any(u.startswith('https://pixabay.com/api/?') for u in urls))
        self.assertTrue(any('filetype%3Abitmap' in u for u in urls))
        self.assertEqual(sorted((h['source'], h['license']) for h in hits), [('Pixabay', 'Pixabay'), ('Wikimedia Commons', 'CC0')])
        self.assertNotIn('LEAK', json.dumps(hits))
        self.assertNotIn(self.SECRET, json.dumps(hits))

    def test_photos_download_lands_in_photos_free(self):
        with tempfile.TemporaryDirectory() as lib:
            p = free.fetch(dict(raw('CC0', 'Cat pic'), url='https://upload.wikimedia.org/a/Cat.PNG', license='CC0'),
                           'photos', lib=lib, opener=Opener(b'img'), now=0)
            self.assertTrue(p.startswith(os.path.join(lib, 'photos', 'free') + os.sep) and p.endswith('.png'))
            self.assertTrue(os.path.isfile(p + '.license.json'))
            self.assertEqual(free.default_sources('photos') and [s[0] for s in free.default_sources('photos')], ['pixabay', 'commons'])


class FetchTest(NoDns):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lib = self._tmp.name

    def test_download_writes_license_json(self):
        op = Opener(b'hello')
        p = free.fetch(dict(raw('CC0', 'Ocean Wave'), license='CC0'), 'broll', lib=self.lib, opener=op, now=0)
        self.assertTrue(p.startswith(os.path.join(self.lib, 'broll', 'free') + os.sep))
        self.assertTrue(p.endswith('.mp4'))
        with open(p, 'rb') as f:
            self.assertEqual(f.read(), b'hello')
        with open(p + '.license.json') as f:
            meta = json.load(f)
        self.assertEqual(sorted(meta), ['author', 'fetched', 'license', 'source', 'url'])
        self.assertEqual((meta['source'], meta['license'], meta['author'], meta['url']),
                         ('Fake', 'CC0', 'Ann', 'https://upload.wikimedia.org/p/Ocean Wave'))
        self.assertEqual(meta['fetched'], '1970-01-01T00:00:00')
        self.assertEqual(os.listdir(os.path.dirname(p)).count('.part'), 0)
        # a second fetch of the same hit reuses the file
        free.fetch(raw('CC0', 'Ocean Wave'), 'broll', lib=self.lib, opener=op)
        self.assertEqual(len(op.urls), 1)

    def test_refuses_credit_licence_and_bad_link(self):
        op = Opener()
        for h in (raw('CC BY 4.0'), dict(raw('CC0'), url='http://upload.wikimedia.org/a.mp4'), dict(raw('CC0'), size=201 * 1024 * 1024)):
            with self.assertRaises(free.FreeError):
                free.fetch(h, 'broll', lib=self.lib, opener=op)
        self.assertEqual(op.urls, [])
        self.assertFalse(os.path.exists(os.path.join(self.lib, 'broll')))

    def test_stream_over_cap_keeps_nothing(self):
        with mock.patch.object(free, 'MAX_BYTES', 4):
            with self.assertRaises(free.FreeError):
                free.fetch(raw('CC0', 'big'), 'music', lib=self.lib, opener=Opener(b'x' * 10))
        self.assertEqual(os.listdir(os.path.join(self.lib, 'music', 'free')), [])

    def test_audio_default_extension(self):
        h = dict(raw('CC0', 'tone'), url='https://upload.wikimedia.org/dl?id=3')
        p = free.fetch(h, 'sounds', lib=self.lib, opener=Opener())
        self.assertTrue(p.endswith('.mp3'))
        self.assertIn(os.sep + 'sounds' + os.sep + 'free' + os.sep, p)

    def test_remote_title_with_dotdot_stays_in_free_folder(self):
        h = dict(raw('CC0'), title='../../etc/passwd')
        p = free.fetch(h, 'sounds', lib=self.lib, opener=Opener())
        self.assertEqual(os.path.dirname(p), os.path.join(self.lib, 'sounds', 'free'))
        self.assertNotIn('..', os.path.basename(p))

    def test_license_file_exists_before_media_file(self):
        seen = []
        real = os.replace

        def rep(a, b):
            if b.endswith('.mp4'):
                seen.append(os.path.isfile(b + '.license.json'))
            real(a, b)
        with mock.patch.object(os, 'replace', rep):
            free.fetch(raw('CC0', 'x'), 'broll', lib=self.lib, opener=Opener())
        self.assertEqual(seen, [True])

    def test_failed_download_leaves_no_license_file(self):
        class Bad(Opener):
            def __call__(self, url):
                raise OSError('down')
        with self.assertRaises(OSError):
            free.fetch(raw('CC0', 'x'), 'broll', lib=self.lib, opener=Bad())
        self.assertEqual(os.listdir(os.path.join(self.lib, 'broll', 'free')), [])


class HostTest(NoDns):
    def test_disallowed_hosts(self):
        bad = ['https://evil.example.com/a.mp4', 'http://upload.wikimedia.org/a.mp4', 'https://127.0.0.1/a.mp4',
               'https://[::1]/a.mp4', 'https://localhost/a.mp4', 'https://box.example.ts.net/a.mp4',
               'https://upload.wikimedia.org.evil.com/a.mp4', 'https://user:pw@upload.wikimedia.org/a.mp4',
               'https://notwikimedia.org/a.mp4', 'ftp://upload.wikimedia.org/a', '']
        for u in bad:
            self.assertFalse(free.host_ok(u), u)
            h = dict(raw('CC0'), url=u)
            self.assertEqual(free.search('broll', 'x', sources=[('fake', False, lambda q, k, key: [h])]), [], u)
            with self.assertRaises(free.FreeError):
                free.fetch(h, 'broll', lib=tempfile.gettempdir(), opener=Opener())
        self.assertTrue(free.host_ok('https://upload.wikimedia.org/a.mp4'))
        self.assertTrue(free.host_ok('https://videos.pexels.com/x.mp4'))
        self.assertFalse(free.host_ok('https://upload.wikimedia.org/a.mp4', free.SOURCE_HOSTS['pexels']))

    def test_private_resolving_host(self):
        for ip in ('10.0.0.5', '127.0.0.1', '169.254.169.254', '192.168.1.2', 'fd00::1', '100.64.0.1'):
            self.ips['upload.wikimedia.org'] = [ip]
            self.assertFalse(free.host_ok('https://upload.wikimedia.org/a.mp4'), ip)
        self.ips['upload.wikimedia.org'] = ['93.184.216.34', '10.0.0.5']    # one private answer is enough to refuse
        self.assertFalse(free.host_ok('https://upload.wikimedia.org/a.mp4'))

    def test_unresolvable_host_refused(self):
        def boom(h):
            raise OSError('nxdomain')
        with mock.patch.object(free, 'resolver', boom):
            self.assertFalse(free.host_ok('https://upload.wikimedia.org/a.mp4'))

    def redirect(self, h, url, n=1):
        import urllib.request
        h.hops = n - 1
        req = urllib.request.Request('https://upload.wikimedia.org/a.mp4')
        return h.redirect_request(req, None, 302, 'Found', {}, url)

    def test_redirect_to_disallowed_host_refused(self):
        for u in ('https://evil.example.com/x', 'http://upload.wikimedia.org/x', 'https://127.0.0.1/x',
                  'https://box.example.ts.net/x'):
            with self.assertRaises(free.FreeError, msg=u):
                self.redirect(free._Redirects(), u)

    def test_redirect_to_allowed_host_ok_and_hop_limit(self):
        r = self.redirect(free._Redirects(), 'https://videos.pexels.com/y.mp4')
        self.assertEqual(r.full_url, 'https://videos.pexels.com/y.mp4')
        r = self.redirect(free._Redirects(), '/other.mp4')              # relative -> same host
        self.assertEqual(r.full_url, 'https://upload.wikimedia.org/other.mp4')
        with self.assertRaises(free.FreeError):
            self.redirect(free._Redirects(), 'https://videos.pexels.com/y.mp4', n=free.MAX_HOPS + 1)


if __name__ == '__main__':
    unittest.main()

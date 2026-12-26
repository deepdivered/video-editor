import unittest
import subfetch as sf

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Crystal Lake - S01E06 - Kill Them, Mommy</title>
<link>https://www.opensubtitles.org/en/subtitles/14125706/crystal-lake-kill-them-mommy-en</link></item>
<item><title><![CDATA[Crystal Lake S01E06 HI]]></title>
<link>https://www.opensubtitles.org/en/subtitles/14125707/crystal-lake-hi-en</link></item>
<item><title>dup</title><link>https://www.opensubtitles.org/en/subtitles/14125706/x</link></item>
<item><title>no id</title><link>https://www.opensubtitles.org/en/search/foo</link></item>
</channel></rss>"""


class SubfetchTest(unittest.TestCase):
    def test_parse_episode(self):
        self.assertEqual(sf.parse_episode("Crystal Lake S01E06"), ("Crystal Lake", 1, 6))
        self.assertEqual(sf.parse_episode("Crystal Lake - S01E06 - Kill Them, Mommy WEBDL-1080p.mkv"),
                         ("Crystal Lake", 1, 6))
        self.assertEqual(sf.parse_episode("Crystal.Lake.s01e06.mkv"), ("Crystal Lake", 1, 6))

    def test_parse_episode_none_for_movies(self):
        self.assertIsNone(sf.parse_episode("Film (2001).mkv"))
        self.assertIsNone(sf.parse_episode("tt1234567"))
        self.assertIsNone(sf.parse_episode(""))
        self.assertIsNone(sf.parse_episode("S01E06"))

    def test_urls(self):
        self.assertEqual(sf.episode_url("Crystal Lake", 1, 6),
                         "https://www.opensubtitles.org/en/search/sublanguageid-eng/searchonlytvseries-on/"
                         "season-1/episode-6/moviename-crystal%20lake/rss_2_00")
        self.assertEqual(sf.movie_url("The Film"),
                         "https://www.opensubtitles.org/en/search/sublanguageid-eng/moviename-the%20film/rss_2_00")
        self.assertEqual(sf.movie_url("x", "tt0123456"),
                         "https://www.opensubtitles.org/en/search/sublanguageid-eng/imdbid-123456/rss_2_00")

    def test_rss_items(self):
        self.assertEqual(sf.rss_items(RSS), [("14125706", "Crystal Lake - S01E06 - Kill Them, Mommy"),
                                             ("14125707", "Crystal Lake S01E06 HI")])
        self.assertEqual(sf.rss_items(""), [])

    def test_best_by_notes(self):
        a, b, c = (3, "a", "a.srt", 10), (77, "b", "b.srt", 10), (77, "c", "c.srt", 10)
        self.assertEqual(sf.best_by_notes([a, b, None, c]), b)
        self.assertIsNone(sf.best_by_notes([]))

    def test_count_notes(self):
        self.assertEqual(sf.count_notes(["[moans]", "hello", "(panting)", "a [b"]), 2)

    def test_only_series_keeps_quoted_series_titles(self):
        items = [("1", '"Crystal Lake" Kill Them, Mommy'), ("2", "Friday the 13th"),
                 ("3", '"crystal lake" Other'), ("4", '"Crystal Lake Road" X')]
        self.assertEqual(sf.only_series(items, "Crystal Lake"), [items[0], items[2]])
        self.assertEqual(sf.only_series(items, ""), [])

    def test_pick_series_takes_the_tv_entry_not_the_film(self):
        j = {"d": [{"id": "tt15219326", "l": "Crystal Lake", "y": 2023, "q": "feature"},
                   {"id": "tt23148340", "l": "Crystal Lake", "y": 2026, "q": "TV series"}]}
        self.assertEqual(sf.pick_series(j, "Crystal Lake"), ("tt23148340", "Crystal Lake", 2026))
        self.assertIsNone(sf.pick_series({"d": [j["d"][0]]}, "Crystal Lake"))
        self.assertIsNone(sf.pick_series({}, "x"))

    def test_episode_imdb_url(self):
        self.assertEqual(sf.episode_imdb_url("tt23148340", 1, 6),
                         "https://www.opensubtitles.org/en/search/sublanguageid-eng/imdbid-23148340/season-1/episode-6/rss_2_00")

    def test_titles_are_html_unescaped(self):
        xml = ("<rss><item><title>&quot;Crystal Lake&quot; Kill Them, Mommy</title>"
               "<link>https://x/en/subtitles/11/a</link></item>"
               "<item><title>&quot;Ed&#039;s Show&quot; Pilot</title>"
               "<link>https://x/en/subtitles/12/b</link></item></rss>")
        items = sf.rss_items(xml)
        self.assertEqual(items[0][1], '"Crystal Lake" Kill Them, Mommy')
        self.assertEqual(sf.only_series(items, "Crystal Lake"), [items[0]])
        self.assertEqual(sf.only_series(items, "Ed's Show"), [items[1]])

    def test_pick_series_without_exact_title_gives_none(self):
        j = {"d": [{"id": "tt1", "l": "Other Show", "y": 2020, "q": "TV series"}]}
        self.assertIsNone(sf.pick_series(j, "Crystal Lake"))
        j = {"d": [{"id": "tt2", "l": "Crystal  Lake", "y": 2026, "q": "TV mini-series"}]}
        self.assertEqual(sf.pick_series(j, "crystal lake")[0], "tt2")


if __name__ == "__main__":
    unittest.main()

"""Pure helpers for run_subfetch (cockpit.py): episode names, OpenSubtitles RSS, picking the best file.

No network here; the tests (test_subfetch.py) feed these by hand."""
import re
import urllib.parse

BR = r"[\[\(][^\]\)]{2,60}[\]\)]"
OS_SEARCH = "https://www.opensubtitles.org/en/search/sublanguageid-eng/"
OS_DOWNLOAD = "https://dl.opensubtitles.org/en/download/sub/"
OS_REFERER = "https://www.opensubtitles.org/"


def parse_episode(name):
    """(series, season, episode) from "Crystal Lake S01E06" or a file name, else None."""
    t = re.sub(r"[._]+", " ", re.sub(r"\.[A-Za-z0-9]{2,4}$", "", str(name or "")))
    m = re.search(r"\bS(\d{1,2})E(\d{1,3})\b", t, re.I)
    if not m: return None
    series = t[:m.start()].strip(" ([-")
    return (series, int(m.group(1)), int(m.group(2))) if series else None


def episode_url(series, season, episode):
    return "%ssearchonlytvseries-on/season-%d/episode-%d/moviename-%s/rss_2_00" % (
        OS_SEARCH, season, episode, urllib.parse.quote(series.lower()))


def movie_url(title=None, imdb=None):
    """Search by IMDb number when known (tt1234567 or digits), else by title."""
    digits = re.sub(r"\D", "", str(imdb or ""))
    if digits: return "%simdbid-%s/rss_2_00" % (OS_SEARCH, digits.lstrip("0") or "0")
    return "%smoviename-%s/rss_2_00" % (OS_SEARCH, urllib.parse.quote(str(title or "").lower()))


def rss_items(xml):
    """[(subtitle id, title)] from an opensubtitles.org search RSS, in order, no repeats."""
    out, seen = [], set()
    for it in re.findall(r"<item>(.*?)</item>", xml or "", re.S):
        l = re.search(r"<link>[^<]*?/subtitles/(\d+)(?:/[^<]*)?</link>", it)
        if not l or l.group(1) in seen: continue
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        title = re.sub(r"<!\[CDATA\[|\]\]>", "", t.group(1)).strip() if t else ""
        seen.add(l.group(1)); out.append((l.group(1), title))
    return out


def best_by_notes(cands):
    """The candidate (notes, text, name, cues) with the most bracketed notes; the first wins a tie."""
    best = None
    for c in cands:
        if c and (best is None or c[0] > best[0]): best = c
    return best


def count_notes(texts):
    return sum(1 for t in texts if re.search(BR, t))


def episode_imdb_url(imdb, season, episode):
    digits = re.sub(r"\D", "", str(imdb or "")).lstrip("0") or "0"
    return "%simdbid-%s/season-%d/episode-%d/rss_2_00" % (OS_SEARCH, digits, season, episode)


def pick_series(suggest, name=None):
    """(imdb id, title, year) of the TV series in an IMDb suggestion reply, else None.

    Only entries whose q is "TV series" or "TV mini-series" (a film of the same name sits beside
    it); an entry whose title equals name wins over the first one."""
    rows = [d for d in (suggest or {}).get("d", []) if isinstance(d, dict)
            and str(d.get("id", "")).startswith("tt") and d.get("q") in ("TV series", "TV mini-series")]
    if not rows: return None
    hit = next((d for d in rows if name and str(d.get("l", "")).lower() == name.lower()), rows[0])
    return hit["id"], str(hit.get("l") or name or ""), hit.get("y")


def only_series(items, series):
    """Keep the (id, title) items whose title starts with the series name in quotes."""
    pre = '"%s"' % str(series or "").strip().lower()
    return [(i, t) for i, t in items if t.strip().lower().startswith(pre)]

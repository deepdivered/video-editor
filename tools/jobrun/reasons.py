"""Reasons and Needs lines that never describe what is shown (Ed decision 1, 2026-12-15).

A Claude mark's reason is "<Category>: <note>": the category name and one fixed note.
Claude's own words reach a mark, a Needs line or the approval list only as a story
note (what dialogue or plot is lost), and only when clean_story lets it through.
Pure; stdlib only (the mark tool server imports it too)."""
import re

CATEGORY = {"nudity": "Nudity", "sex_seen": "Sex scene", "hot_heavy": "Heavy petting",
            "sex_heard": "Sex heard", "word": "Swear word", "pan": "Pan", "blur": "Blur"}
REASON_NOTES = ["detector hit", "guide lists it", "Claude unsure", "Claude would leave",
                "check the edges", "story matters", "short", "heard, not seen",
                "still heard in draft", "possible nudity left in"]
DESCRIBE_WORDS = ["naked", "nude", "nudity", "breast", "breasts", "topless", "undress",
                  "undressing", "bare", "sex", "sexual", "thrust", "moan", "genital", "butt",
                  "buttocks", "lingerie", "bra", "panties", "strip", "stripping", "kissing",
                  "bed", "shower"]
STORY_MAX = 120
STORY_LEFT_OUT = "story note left out"

# a whole word, or the word with a plain ending ("undresses", "moaned") or an irregular
# form ("bared", "stripped", "stripper"); not "bedside", "Brad" or "sexist"
_FORMS = ["bared", "stripped", "stripper", "strippers"]
_DESCRIBE = re.compile(r"\b(?:(?:%s)(?:s|es|ed|ing)?|%s)\b"
                       % ("|".join(map(re.escape, DESCRIBE_WORDS)), "|".join(_FORMS)), re.I)


def reason(category_key, note):
    """"<Category>: <note>"; ValueError for a key or note outside the fixed lists."""
    if category_key not in CATEGORY:
        raise ValueError("unknown reason category %r" % (category_key,))
    if note not in REASON_NOTES:
        raise ValueError("unknown reason note %r" % (note,))
    return "%s: %s" % (CATEGORY[category_key], note)


def clean_story(text):
    """The trimmed story note, or None when it is empty, longer than STORY_MAX characters
    or holds a DESCRIBE_WORDS word (whole word with an optional plain ending, any case)."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    if not text or len(text) > STORY_MAX or _DESCRIBE.search(text):
        return None
    return text


def _clock(t):
    t = int(max(0, t))
    if t >= 3600:
        return "%d:%02d:%02d" % (t // 3600, t % 3600 // 60, t % 60)
    return "%d:%02d" % (t // 60, t % 60)


def guide_need(category_key, t=None):
    """Needs line for a parents-guide item no mark was found for: times only."""
    if category_key not in CATEGORY:
        raise ValueError("unknown reason category %r" % (category_key,))
    cat = CATEGORY[category_key]
    if t is None:
        return "Guide lists %s (time unknown): not found, check" % cat
    return "Guide lists %s near %s: not found, check" % (cat, _clock(t))

---
name: "content-guide-lookup"
description: "Use when Ed needs a movie's content (sex, nudity, kissing, same-sex romance, swearing, violence) checked in parents-guide sites before scanning or editing it."
---

# Content guide lookup (headless, text only)

First read claude/project-rules.md. Details: claude/content-guide-sources.md. The guides say WHAT is in a movie and roughly where in the story; they almost never give exact times. Use them as a checklist, never as the answer, and confirm on real frames later.

## Rules
- HEADLESS, TEXT ONLY, NO SCREENSHOTS (Ed's rule). Never use screenshot or look tools (tab_look, screen_look, browse_screenshot, browse_as_screenshot, computer or Chrome screenshots, GIFs) for this job. Never open the movie's own frames here.
- If a site is declined for legal reasons, do not go around it with curl or mirrors; say which site was skipped and move on.
- Concise output: one short text list, no images.

## How
1. For each site below, WebSearch ("<title> parents guide <site>") then WebFetch the page with a prompt like "list every sex, nudity, kissing, flirting, same-sex romance, heavy-petting, swearing and violence item, in order, with any times or story position". Run the sites in parallel in one turn.
2. If WebFetch cannot read a site (login wall, blocked), use only the hal9000_ops text readers: browse_text / browse_as_text / browse_report.
3. Sites, in this order: (1) IMDb Parents Guide https://www.imdb.com/title/<ttNUMBER>/parentalguide (also gives the IMDb number the subtitle search needs; the page text sometimes comes back unusable); (2) Kids-In-Mind https://kids-in-mind.com (scene-by-scene text in movie order, rated 0-10; some pages need membership); (3) Plugged In https://www.pluggedin.com/movie-reviews/ (notes same-gender content; good for same-sex romance); (4) Common Sense Media https://www.commonsensemedia.org/movie-reviews/<title> (also its LGBTQ+ movie list https://www.commonsensemedia.org/lists/lgbtq-movies); (5) Movieguide https://www.movieguide.org; (6) Dove Foundation https://dove.org (does not review NC-17 or very explicit films, so a missing title can mean that); (7) Parent Previews https://parentpreviews.com; (8) VidAngel Content Guides and blog https://blog.vidangel.com and https://help.vidangel.com (only select titles; some posts list exact timestamps; read only, the streaming filter itself is not used).
4. Write one line per site: found or not, and the scenes in plain words, in story order.
5. Combine into one candidate list. A scene found by 2 or more guides is probably real; one found by only one still gets a look. Guides disagree on strength: judge with Ed's rules on real frames.
6. If no guide has the title, fall back to the subtitle search and a coarse contact sheet about every 30 s. Ask Ed once if he knows other guide sites.

## Then
Hand the candidate list to the edit skill being used (clean-movie-edit or no-same-sex-romance-edit). Update claude/handoff.md if this was a step in a larger job.
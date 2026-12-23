# Index policy: which episode posts Google may index

Dec 18 2026. Owner: `engine/index_policy.py`. Settings:
`shows/contracts/index_policy.yaml`. Register: `index-prune-2026-12-18`.

## What happened

Search Console, `sc-domain:nerranetwork.com`, web search:

| Day | Impressions |
| --- | --- |
| Oct 24 to 28 2026 | 392 to 561 a day |
| Oct 29 | 296 |
| Oct 30 | 32 |
| Oct 31 | 24 |
| Nov 1 | 470 |
| Nov 2 | 30 |
| Nov 3 to Dec 16 | 4 to 28 a day (Nov 8: 1,866, one page, no clicks) |

Mobile fell on the same day by the same share (about 70 a day to 1 or 2),
so this is not the autumn 2026 change in how Google counts desktop
scrapers. Clicks went from 49 (Oct 1 to 29) to 8 (Nov 1 to 29).

## What was ruled out (read Dec 18 2026)

- Manual actions: none. Removals: none in six months.
- Page indexing: about 2,090 indexed, steady through the drop.
- Crawl stats: no host problems; crawling rose in November.
- Live pages: 200 from GitHub Pages, self canonical, no noindex,
  robots.txt allows search crawlers.
- The repository, Oct 28 to 30: the web app layer and service worker, the
  sitemap lastmod change, seven page titles and the site player. None
  changes what Google reads on 2,000 pages in a day.

## What it matches

A site-level judgement on mass-produced pages. Rank trackers reported
unconfirmed volatility from Oct 27, and another site reported the same
shape on Nov 1 (indexed, no manual action, everything gone overnight) in
the Google Search Central community, where a product expert named the
scaled content policy. Google has confirmed nothing, so this is the likely
cause and not a proven one. There is no reconsideration request without a
manual action; recovery reported elsewhere takes months or a core update.

At the time 3,538 of the sitemap's 3,760 URLs were episode posts, and most
were daily news digests.

## The rule

- A show under `always_index` (essays, interviews, lessons, weekly shows)
  keeps every post indexable.
- Every other show is a news show. A post is indexable for `fresh_days`
  (30) after its date, and after that only when it is listed under
  `earned`: posts that had a Google click or 50 impressions between Jul 1
  and Oct 29 2026.
- A post with no readable date stays indexable.

A pruned post carries
`<meta name="robots" content="noindex,follow" data-nn-index-policy="archive">`
and is left out of `sitemap.xml`. It is still published and linked.

## Dec 22 2026: what the rule left behind

Read from the committed site, four days after the prune:

- No two indexable episode posts share a fifth of their own wording (five-word
  runs, each show's repeated furniture removed). The posts are templated, not
  copies of each other.
- The copies were the 31 `<show>-summaries.html` pages. Each prints its
  show's newest posts in full: 95% of the words at the median were also on
  those posts. `index_summaries: false` gives them the same robots tag and
  takes them out of `sitemap.xml`. They stay published and linked.
- 14 `earned` posts had no link from any page Google may index, because
  archive pages from page 3 are `noindex`. Page 1 of a show's blog now lists
  its older earned posts under "From the archive".
- 43 indexable posts had a headline that was markup or a bare theme
  (`# Models & Agents`, `- Russian (Cyrillic): космос`, `Weather`).
  `engine.blog.clean_lead` and `lesson_words` own the repair. The weekly
  Refresh Blog Archive job writes it into the older posts.
- Page 2 of every show's blog repeated page 1's description.

Oct 20 to Nov 5 2026, read again from the commit list: `robots.txt` gained
one `Sitemap:` line (Nov 3), archive pages from page 3 became `noindex`
(Oct 22), and sitemap `lastmod` began to follow content (Oct 28). No commit
put `noindex`, a canonical or a redirect on episode posts.

Do not read the two changes apart: the Dec 18 readout covers both.

## Rules that bind

- Never write a post's robots tag anywhere else. The template gets it from
  `index_policy.robots_meta`; committed posts get it from
  `scripts/apply_index_policy.py`, which the weekly Refresh Blog Archive
  job runs after its re-render (posts whose digests are archived are never
  re-rendered, so the script is what ages them out).
- The tag's spelling is not the redirect stubs' `noindex, follow`.
- A new show is a news show until it is added to `always_index`.
- Add to `earned` from Search Console data; do not empty it.
- Do not judge the change before the readout date. Google drops noindexed
  pages as it recrawls them, which takes weeks.

## Undo

Summaries pages alone: set `index_summaries: true`; the next render of each
page drops the tag and the sitemap lists it again. The posts:

Set `fresh_days` to a large number and run
`python scripts/apply_index_policy.py --apply`; the next finalize puts the
posts back in the sitemap.

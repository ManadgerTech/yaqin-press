# Source fetch: header fix and remaining failures - 2026-12-16

After the Accept/Referer work and the 40-minute failover, round 49698993040 (02:09Z)
still returned 254/400 sources ok. 98 hosts answered the first request with HTTP 415
and answered the `Accept: */*` retry with HTTP 200 plus an HTML page
(feedparser: ParseError: mismatched tag), so the retry gained no sources.

Cause: the feed Accept header advertised `text/html;q=0.8`, and every feed request
also carried a Referer of the site's own origin. Those hosts served their HTML page
instead of the feed. `Accept: */*` invites the same HTML.

Fix: feed requests now send a feed-only Accept
`application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5`
and no Referer. Verified from an independent host with these exact headers: 392 of 400
sources parse with entries (the Actions round was at 254).

Still failing after the fix (left in sources.json, nothing removed):
- le7tv (https://www.le7tv.ma/feed): HTTP 403
- alhurra (https://www.alhurra.com/rss): HTTP 403
- agri-mag (https://www.agri-mag.com/feed/): HTTP 500 returned by the site
- lakome (https://lakome.com/feed/): RSS body but zero entries
- chantiersdumarockeep: Google News site query returns the generic Google News feed, not site-specific

URL candidates for later review (not applied):
- themoroccopost: https://themoroccopost.com/feed -> https://themoroccopost.com/feed/
- ifada and draatafilalet parsed on retry without any URL change.

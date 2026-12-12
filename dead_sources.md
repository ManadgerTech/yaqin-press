# Dead sources

Feeds removed from `sources.json` because the publisher stopped serving them, plus the
replacements used. Kept so a dead feed is replaced on purpose, not silently dropped.

## Replaced 2026-12-10

| id (old) | name | old feed | lang | symptom | publisher still publishing? | action |
|---|---|---|---|---|---|---|
| `ecoactu-ma` | EcoActu | https://ecoactu.ma/feed/ | fr | HTTP 403 on every fetch | yes: 78 items in the last 7 days on Google News, newest 2026-12-10 09:31Z | kept the publisher, same id, switched the entry to a Google News site feed (`mode: gnews`, `site:ecoactu.ma`) |
| `tinghirnews-com` | تنغير نيوز | https://tinghirnews.com/?feed=rss2 | ar | HTTP 500 on every fetch | no: 0 items in the last 7 days on Google News | replaced by `le360-ar` (Le360, ar) |
| `alnahar24` | النهار 24 (AlNahar24) | https://alnahar24.com/feed/ | ar | HTTP 404 on every fetch | no: 2 items in 7 days, newest 2026-12-06 | replaced by `hibapress-ar` (هيبابريس, ar) |

Configured count stays 400 and the language mix is unchanged (ar 281 / fr 101 / en 18).

## Replaced 2026-12-10 (evening batch)

Seven entries that returned nothing on four refreshes in a row (19:00, 20:20, 20:36 and 21:55Z)
were handled the same way. Five publishers still publish, so their entries kept the id and name and
moved to a Google News site feed; two entries were replaced because the publisher was gone or the
entry was a duplicate.

| id | name | old feed | lang | symptom | publisher still publishing? | action |
|---|---|---|---|---|---|---|
| `barlamane` | بَرلمان.كوم | https://www.barlamane.com/feed | ar | HTTP 403 on the feed and on https://barlamane.com/rss | yes: 100 items in the last 7 days on Google News | kept the publisher, same id, switched to `mode: gnews` (`site:barlamane.com`) |
| `barlamane-com` | برلمان (Barlamane) | https://barlamane.com/feed/ | ar | HTTP 403; a second entry for the same publisher as `barlamane` | yes, but already covered by `barlamane` | replaced by `machahid24` (مشاهد 24, ar, direct feed https://www.machahid24.com/feed, 10 items on test) |
| `almostaquilla-press` | المستقلة بريس | https://www.almostaquilla-press.com/feed | fr | HTTP 403 | no: 0 items in the last 7 days on Google News | replaced by `lareleve-ma` (La Relève, fr, `site:lareleve.ma`, 100 items on test) |
| `autonews` | Autonews | https://autonews.ma/rss.xml | fr | HTTP 404 on the feed and on /feed | yes: 17 items in the last 7 days | kept the publisher, same id, switched to `mode: gnews` |
| `aemagazine` | AE Magazine (Archimedia) | https://aemagazine.ma/feed/ | fr | HTTP 503 | yes, thin: 5 items in the last 7 days | kept the publisher, same id, switched to `mode: gnews` |
| `chantiersdumaroc` | شانتييه دو ماروك (Archimedia) | https://chantiersdumaroc.com/feed/ | fr | HTTP 503 | yes, thin: 1 item in the last 7 days | kept the publisher, same id, switched to `mode: gnews` |
| `un-news-ar` | أخبار الأمم المتحدة | https://news.un.org/feed/subscribe/ar/news/all/rss.xml | ar | XML parse error on every fetch | yes: 44 items in the last 7 days | kept the publisher, same id, switched to `mode: gnews` |

Configured count stays 400 and the language mix is unchanged (ar 281 / fr 101 / en 18). Google News
entries now number 55 of 400, up from 49.

Not a dead-source case: on the 20:36Z refresh eleven Google News feeds answered HTTP 429 at once
(ar-le360-ma, sport-le360-ma, medias24-com, leconomiste-com, lopinion-ma, mapexpress-ma, mapnews-ma,
nadorcity-com, rue20-com, hibapress-ar, maroctechnologie) and all of them returned items again on the
21:53Z refresh. Left alone.


## Tested and ready to swap in

Moroccan publishers that are not in `sources.json` and returned fresh items on 2026-12-10.
Their own RSS endpoints answer 403/404 to our user agent, so these are Google News site feeds:

| publisher | lang | items (7d) | newest |
|---|---|---|---|
| Medias24 | fr | 100 | 2026-12-10 08:14Z |
| L'Economiste | fr | 100 | 2026-12-10 09:25Z |
| L'Opinion | fr | 100 | 2026-12-10 07:37Z |
| Le Matin | fr | 100 | 2026-12-10 08:20Z |
| SNRT News | ar | 11 | 2026-12-10 00:26Z |
| Bayane Al Yaoum | ar | 16 | 2026-12-09 19:50Z |
Used in the evening batch of 2026-12-10: `machahid24` (ar, direct feed) and La Relève (fr, `site:lareleve.ma`).


## Failed once, recovered on the next run (2026-12-09 10:24Z)

جريدة صفرو بريس (403), 31 أكتوبر (503), هاشمي بريس (500), ImouMedia24 (404), مملكتنا
(connection refused). Not removed: they returned items in the following refresh.

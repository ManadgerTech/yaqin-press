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

## Replaced 2026-12-12

| id (old) | name | old feed | lang | symptom | publisher still publishing? | action |
|---|---|---|---|---|---|---|
| `saharabalahafool` | الصحراء بلا حدود (Sahara Bala Hodoud) | https://saharabalahafool.com/?feed=rss2 | ar | no answer at all: 15s timeout twice from the runner and twice from an independent network. Plain http answers 301 to https in 0.02s, then the https host hangs (no response in 20s) | yes, but thin: 5 items in the last 7 days on Google News, newest 2026-12-12 13:56Z | replaced by `chouftv` (شوف تيفي, ar). Its own /feed answers 403, so the entry is a Google News site feed (`mode: gnews`, `site:chouftv.ma`): 50 items parsed through the site's own parser, newest 2026-12-12 18:22Z |

Configured count stays 400 and the language mix is unchanged (ar 281 / fr 101 / en 18).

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

## Failed once, recovered on the next run (2026-12-09 10:24Z)

جريدة صفرو بريس (403), 31 أكتوبر (503), هاشمي بريس (500), ImouMedia24 (404), مملكتنا
(connection refused). Not removed: they returned items in the following refresh.

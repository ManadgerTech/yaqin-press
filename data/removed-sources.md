# Removed sources

One entry per source removed from `sources.json`, with the evidence and the order that decided it. No source is removed silently.

## almadrpress - removed 2026-12-17 (order of Main, 20:23Z)

- id: `almadrpress`
- name: المدار الإلكترونية (almadrpress.com)
- url: `https://almadrpress.com/?feed=rss2`
- reason: the domain's own authoritative nameservers refuse queries for the domain, so it can never answer.
- evidence, gathered 2026-12-17 20:22Z from outside the GitHub runner:
  - name resolution of `almadrpress.com` fails with `gaierror: [Errno -3] Temporary failure in name resolution` after 2,664 ms, and `www.almadrpress.com` fails the same way.
  - Google Public DNS over HTTPS returns `Status 2` (SERVFAIL) with `rcode=REFUSED for almadrpress.com/a` and the comment `Name servers refused query (lame delegation?) [167.86.87.173]`.
  - the `NS` query for the same domain fails identically, so the delegation itself is broken, not just one record.
  - cumulative effect in our logs: 66 rounds counted it as a network failure (`net_fail_top`), the highest of any source.
- replacement: the same newspaper is already in `sources.json` as `almadar-news` (`https://www.almadar-news.com/?feed=rss2`), which resolves to 217.195.152.144 and returned HTTP 200 with a valid RSS document (47,650 bytes) in the same check.
- source count: 400 -> 399.

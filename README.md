# يقين الصحفي (Yaqin Press) - Moroccan news aggregator
Free stack: Python stdlib fetcher + static site. Host free on GitHub Pages / Cloudflare Pages; GitHub Actions cron runs fetch.py every 5 min (free on public repos; GitHub cron can lag a few minutes).
- sources.json: add/remove feeds. fetch.py -> data/articles.json (stable article id = sha1 of URL).
- Phase 2 (NOT built): AI rewrite. Hook: article `id`/`url` are stable; add a `rewrites/<id>.json` store and a "rewrite" action per card, behind owner-only access. Needs a free LLM source chosen later.
- Local run: python3 fetch.py && python3 -m http.server
Built by Manadger Tech.

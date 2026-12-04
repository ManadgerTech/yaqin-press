"""Builds data/embed.json: {source_id: bool} = whether the publisher's article pages allow being framed by another site.
Checks X-Frame-Options and CSP frame-ancestors on one article URL per source. Unknown/error = false (never embed).
embed_deny.json lists sources that passed the header check but failed a real frame load; they stay false."""
import json, re, sys, urllib.request, concurrent.futures as cf
UA="Mozilla/5.0 (compatible; YaqinBot/1.0)"
def allows(url, me="https://manadgertech.github.io"):
    try:
        req=urllib.request.Request(url,headers={"User-Agent":UA})
        with urllib.request.urlopen(req,timeout=12) as r:
            h={k.lower():v for k,v in r.headers.items()}
    except Exception:
        return False
    if h.get("x-frame-options"): return False
    m=re.search(r"frame-ancestors([^;]*)",h.get("content-security-policy",""),re.I)
    if m:
        v=m.group(1).strip().lower()
        return v=="*" or "manadgertech.github.io" in v or v=="https:"
    return True
def build(data_dir="data"):
    arts=json.load(open(data_dir+"/articles.json"))["articles"]
    one={}
    for a in arts: one.setdefault(a["source"],a.get("real") or a["url"])
    with cf.ThreadPoolExecutor(16) as ex: res=dict(zip(one,ex.map(allows,one.values())))
    try: deny=set(json.load(open("embed_deny.json")))
    except Exception: deny=set()
    res={k:(v and k not in deny) for k,v in res.items()}
    json.dump(res,open(data_dir+"/embed.json","w"),separators=(",",":"))
    return sum(res.values()),len(res)
if __name__=="__main__": print(build(sys.argv[1] if len(sys.argv)>1 else "data"))

#!/usr/bin/env python3
"""Yaqin Press aggregator: fetch RSS/Atom feeds -> data/articles.json. Stdlib only, free."""
import json, re, hashlib, html, sys, time, threading, urllib.request, concurrent.futures as cf
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
KEEP_DAYS, MAX_ITEMS, PER_SRC = 3, 4000, 40
def strip(s):
    s=re.sub(r"<[^>]+>"," ",html.unescape(s or "")); return re.sub(r"\s+"," ",html.unescape(s)).strip()
def local(t): return t.rsplit('}',1)[-1]
def parse_date(s):
    if not s: return None
    try:
        d=parsedate_to_datetime(s.strip())
    except Exception:
        try: d=datetime.fromisoformat(s.strip().replace("Z","+00:00"))
        except Exception: return None
    if d.tzinfo is None: d=d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)
def parse_feed(raw, src):
    root=ET.fromstring(raw); out=[]
    for it in root.iter():
        if local(it.tag) not in ("item","entry"): continue
        f={}; img=None
        for c in it:
            k=local(c.tag)
            if k=="link":
                f.setdefault("link", c.get("href") or (c.text or "").strip())
            elif k in("title","description","summary","pubDate","published","updated","date"):
                f.setdefault(k,(c.text or ""))
            elif k=="encoded": f["content"]=c.text or ""
            elif k in("thumbnail","content","enclosure") and c.get("url") and (c.get("type","image").startswith("image") or k=="thumbnail"):
                img=img or c.get("url")
        body=f.get("content") or f.get("description") or f.get("summary") or ""
        if not img:
            m=re.search(r'<img[^>]+src=["\']([^"\']+)',html.unescape(body)); img=m.group(1) if m else None
        link=(f.get("link") or "").strip(); title=strip(f.get("title"))
        if not link or not title: continue
        d=parse_date(f.get("pubDate") or f.get("published") or f.get("updated") or f.get("date"))
        if src.get("mode")=="gnews":
            title=re.sub(r"\s+-\s+[^-]{2,60}$","",title); body=""
        fc=[]
        if f.get("content") and src.get("mode")!="gnews":
            try: fc=extract_paras(html.unescape(f["content"]) if "<" not in f["content"] else f["content"],rss=True)
            except Exception: fc=[]
        out.append({"_fc":fc,"id":hashlib.sha1(link.encode()).hexdigest()[:12],"title":title,"url":link,
          "summary":("" if src.get("mode")=="gnews" else strip(f.get("description") or f.get("summary") or body)[:280]),"image":img,
          "source":src["id"],"source_name":src["name"],"lang":src["lang"],
          "published":(d or datetime.now(timezone.utc)).isoformat(),"date_guessed":d is None})
    return out
FETCH_TIMEOUT, SLOW_FETCH = 8, {"marrakechalaan-com": 25}   # this one feed answers in 8-11s every time, the rest are well under 8
def get(src):
    req=urllib.request.Request(src["url"],headers={"User-Agent":UA,"Accept":"application/rss+xml,application/xml,text/xml,*/*"})
    for a in range(2):
        if a and _breaker["fired"]: break              # the network is gone: do not spend a second attempt
        try:
            with urllib.request.urlopen(req,timeout=SLOW_FETCH.get(src["id"],FETCH_TIMEOUT)) as r: return src,parse_feed(r.read(),src),None
        except Exception as e: err=f"{type(e).__name__}: {e}"; note_conn_fail(err); time.sleep(1)
    return src,[],err
import urllib.parse, urllib.error
BUA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
import os
BAD=re.compile(r"cookie|©|copyright|all rights reserved|tous droits|اقرأ أيضا|اقرأ أيضًا|اقرأ ايضا|lire aussi|read also|read more|newsletter|abonnez|s'abonner|subscribe|whatsapp|facebook|تابعونا|تابع جديد|devine le mot|appuie sur entr|appuyez sur|joue",re.I)
def clean(t): return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",t))).strip()
def extract_paras(h,rss=False):
    h=re.sub(r"<!--.*?-->","",h,flags=re.S)
    for tag in ("script","style","noscript","svg","nav","footer","aside","form","iframe","figure","header"):
        h=re.sub(r"<%s\b.*?</%s>"%(tag,tag),"",h,flags=re.S|re.I)
    blocks=re.findall(r"<article\b.*?</article>",h,flags=re.S|re.I) or [h]
    best=max(blocks,key=lambda x:len(re.findall(r"<p\b",x,re.I)))
    ps=[m.start() for m in re.finditer(r"<p\b",best,re.I)]
    if len(ps)>3:   # cut trailing "related / more news / share" widgets
        for m in re.finditer(r"""(?:class|id)=["'][^"']*(?:related|similar|recommend|read-?more|also-?read|lire-?aussi|newsletter|comment|share|tags|popular|trending|more-?news|widget|sidebar|breadcrumb)""",best,re.I):
            if sum(1 for p in ps if p<m.start())>=max(3,0.4*len(ps)): best=best[:m.start()]; break
    out=[];seen=set();tot=0
    for p in re.findall(r"<p\b[^>]*>(.*?)</p>",best,flags=re.S|re.I):
        t=clean(p)
        if len(t)<40 or BAD.search(t) or t in seen: continue
        seen.add(t);out.append(t);tot+=len(t)
        if tot>20000: break
    return out if tot>=(300 if rss else 150) else []
def extract_best(h):
    old=extract_paras(h); new=[]
    try:
        import trafilatura
        t=trafilatura.extract(h,favor_recall=True,include_comments=False,include_tables=False) or ""
        seen=set()
        for l in t.split("\n"):
            l=re.sub(r"\s+"," ",l).strip()
            if len(l)<25 or l in seen or (len(l)<120 and BAD.search(l)): continue
            seen.add(l); new.append(l)
        if sum(map(len,new))<150: new=[]
    except Exception: new=[]
    return new if sum(map(len,new))>=sum(map(len,old)) else old
import urllib.robotparser
_RB={}
def robots_ok(url):
    """True if robots.txt allows fetching this article page for generic crawlers; unknown/unreachable robots.txt = allowed."""
    try:
        u=urllib.parse.urlsplit(url); host=u.scheme+"://"+u.netloc
        rp=_RB.get(host)
        if rp is None:
            rp=urllib.robotparser.RobotFileParser(); rp.set_url(host+"/robots.txt")
            try:
                req=urllib.request.Request(host+"/robots.txt",headers={"User-Agent":BUA})
                with urllib.request.urlopen(req,timeout=10) as r: rp.parse(r.read(200000).decode("utf-8","ignore").splitlines())
            except urllib.error.HTTPError as e:
                rp.parse([])  # 4xx/5xx: robots.txt unavailable = allowed (RFC 9309)
            except Exception: rp.parse([])
            _RB[host]=rp
        return rp.can_fetch("YaqinBot",url) and rp.can_fetch("*",url)
    except Exception: return True
def page_info(url):
    if not robots_ok(url): return "ERR:robots"
    try:
        url=urllib.parse.quote(url,safe=":/?&=%#~+@,;!$*()'[]")
        req=urllib.request.Request(url,headers={"User-Agent":BUA,"Accept":"text/html","Accept-Language":"ar,fr;q=0.8,en;q=0.6"})
        with urllib.request.urlopen(req,timeout=20) as r: h=r.read(900000).decode("utf-8","ignore")
    except urllib.error.HTTPError as e: return "ERR:%d"%e.code
    except Exception as e: return "ERR:"+type(e).__name__
    img=None
    for tag in re.findall(r"<meta[^>]+>",h,re.I):
        if re.search(r'(property|name)=["\']?(og:image|twitter:image)(:src)?["\'\s>]',tag,re.I):
            m=re.search(r'content=["\']([^"\']+)',tag,re.I)
            if m: img=urllib.parse.urljoin(url,html.unescape(m.group(1)).strip()); break
    try: p=extract_best(h)
    except Exception: p=[]
    return {"img":img,"p":p}
def apply_info(a,info):
    if isinstance(info,str):
        a["tries"]=a.get("tries",0)+1; a["berr"]=info[4:]
        if a["tries"]>=3: a["img_checked"]=True; a["body_checked"]=True; a["bv"]=2
        return False
    if not a.get("image") and not a.get("img_checked"):
        a["img_checked"]=True
        if info["img"]: a["image"]=info["img"]
    if not a.get("body_checked"):
        a["body_checked"]=True; a["bv"]=2; a.pop("berr",None)
        if info["p"]:
            os.makedirs(".cache/b",exist_ok=True)
            json.dump({"p":info["p"]},open(".cache/b/%s.json"%a["id"],"w"),ensure_ascii=False,separators=(",",":"))
            a["body"]=True
    return True
def needs(a): return (not a.get("image") and not a.get("img_checked")) or not a.get("body_checked")
def enrich(arts,cap=1200,gcap=700):
    import gdec
    arts=sorted(arts,key=lambda a:a["published"],reverse=True)  # newest first = first screens
    todo=[a for a in arts if "news.google.com" not in a["url"] and needs(a)][:cap]
    with cf.ThreadPoolExecutor(16) as ex:
        for a,info in zip(todo,ex.map(lambda a:page_info(a["url"]),todo)): apply_info(a,info)
    gt=[a for a in arts if "news.google.com" in a["url"] and needs(a)][:gcap]
    stop={"n":0}
    def g(a):
        if stop["n"]>=2: return "skip",None
        try:
            r=a.get("real")
            if not r: time.sleep(0.8); r=gdec.decode(a["url"])
        except RuntimeError: stop["n"]+=1; return "skip",None   # Google 429: back off, retry next run
        return r,(page_info(r) if r else None)
    done=0
    with cf.ThreadPoolExecutor(6) as ex:
        for a,(r,info) in zip(gt,ex.map(g,gt)):
            if r=="skip": continue
            if r: a["real"]=r
            if info is None:
                a["tries"]=a.get("tries",0)+1; a["berr"]="gnews-undecoded"
                if a["tries"]>=3: a["img_checked"]=True; a["body_checked"]=True; a["bv"]=2
            else:
                if apply_info(a,info): done+=1
    print("todo",len(todo),"gnews processed",done,"of",len(gt),"429 hits",stop["n"])
    return len(todo)+done


def validate_images(arts):
    # keep only article images a browser can actually load (image content-type); broken ones fall to the outlet logo tier
    def q(u): return urllib.parse.quote(u,safe=":/?&=%#~+@,;!$*()'[]")
    def chk(a):
        u=a["image"]
        for url in ([u] if u.startswith("https") else [u,"https://"+u[7:]]):
            try:
                with urllib.request.urlopen(urllib.request.Request(q(url),headers={"User-Agent":BUA,"Range":"bytes=0-2000"}),timeout=12) as r:
                    if r.status in (200,206) and r.headers.get("content-type","").startswith("image"): return url
            except Exception: pass
        return None
    todo=[a for a in arts if a.get("image") and a.get("imgt")!="logo" and not a.get("img_ok")]
    with cf.ThreadPoolExecutor(32) as ex:
        for a,u in zip(todo,ex.map(chk,todo)):
            if u: a["image"]=u; a["img_ok"]=True
            else: a["image"]=None; a["imgt"]=None; a["img_ok"]=False

def fallback_images(arts,srcs):
    # tier 2: outlet favicon (hotlinked, nothing stored); tier 3: client draws a branded title card
    import re as _re
    sm={s["id"]:s for s in srcs}; cache={}
    def dom(sid):
        s=sm.get(sid)
        if not s: return None
        if s.get("mode")=="gnews":
            m=_re.search(r"site%3A([^+&]+)",s["url"]); return m.group(1) if m else None
        return urllib.parse.urlparse(s["url"]).netloc
    def fav(sid):
        if sid in cache: return cache[sid]
        dm=dom(sid); r=None
        if dm:
            dm=_re.sub(r"^(www|feeds|rss)\.","",dm)
            for h in (dm,"www."+dm):
                u="https://t1.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=https://%s&size=128"%h
                try:
                    with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":BUA}),timeout=15) as x:
                        if x.status==200 and len(x.read())>300: r=u; break
                except Exception: pass
        cache[sid]=r; return r
    for a in arts:
        if a.get("imgt")=="logo" and a.get("image","").startswith("https://t1.gstatic.com/faviconV2"): pass
        if a.get("image") and a.get("imgt")!="logo": a["imgt"]="real"
        elif a.get("image"): pass
        else:
            u=fav(a["source"])
            if u: a["image"]=u; a["imgt"]="logo"
            else: a["imgt"]="card"
RETRY_CAP = 40                                       # one retry per feed, 40 per run across both pools
RETRY_DEADLINE = 20 * 60                             # stop retrying after 20 minutes so the 25-minute job timeout never ends a run
_retry_state = {"used": 0, "cap_hit": False, "skipped_cap": 0, "deadline_hit": False, "skipped_deadline": 0}
_retry_lock = threading.Lock()
_run_start = time.monotonic()
BREAKER_WINDOW = 60                                  # only connection errors inside the first minute mean the network is down
BREAKER_MIN = 20                                     # 20 of them inside that window: stop fetching, skip retries, still publish
_breaker = {"fired": False, "count": 0, "elapsed": 0.0, "retries_skipped": 0}
_breaker_lock = threading.Lock()
_conn_seen = set()
_fetch_start = 0.0
SKIP_ERR = "skipped: circuit breaker (network down)"
def conn_err(err):
    e = str(err or "")
    return ("Errno 101" in e or "Network is unreachable" in e or "timed out" in e or "TimeoutError" in e
            or "Name or service not known" in e or "Temporary failure in name resolution" in e
            or "gaierror" in e or "No route to host" in e)
def note_conn_fail(err):
    if _breaker["fired"] or not conn_err(err): return
    el = time.monotonic() - _fetch_start
    if el > BREAKER_WINDOW: return                    # scattered over a healthy run is not a dead network
    with _breaker_lock:
        if _breaker["fired"]: return
        _breaker["count"] += 1
        if _breaker["count"] >= BREAKER_MIN:
            _breaker["fired"] = True; _breaker["elapsed"] = el
def retryable(err):
    e = str(err or "")
    if not e: return False
    if "SSL" in e or "CERTIFICATE" in e: return False    # a broken certificate will not fix itself in 25 seconds
    return "429" in e or "415" in e or "URLError" in e or "TimeoutError" in e or "timed out" in e
def take_retry(src, err):
    if _breaker["fired"]:                             # breaker fired: the retry queue is skipped entirely
        with _retry_lock: _breaker["retries_skipped"] += 1
        return False
    with _retry_lock:
        if time.monotonic() - _run_start > RETRY_DEADLINE:
            _retry_state["deadline_hit"] = True
            _retry_state["skipped_deadline"] += 1
            return False
        if _retry_state["used"] >= RETRY_CAP:
            _retry_state["cap_hit"] = True
            _retry_state["skipped_cap"] += 1
            return False
        _retry_state["used"] += 1
    print(f"retry {src['name']} ({src['id']}): {err} - waited 25s", flush=True)
    return True
def get_retry(src):
    if _breaker["fired"]: return src,[],SKIP_ERR      # stop starting new fetches
    time.sleep(0.75)                                   # Google News: spaced out, Google 429s a burst
    if _breaker["fired"]: return src,[],SKIP_ERR
    r=get(src)
    if retryable(r[2]) and take_retry(src, r[2]):
        time.sleep(25)
        if not _breaker["fired"]: r=get(src)           # one retry when Google throttles or the network wobbles
    return r
def get_direct(src):
    if _breaker["fired"]: return src,[],SKIP_ERR      # stop starting new fetches
    r=get(src)
    if retryable(r[2]) and take_retry(src, r[2]):
        time.sleep(25)
        if not _breaker["fired"]: r=get(src)           # one retry when a CDN or proxy answers 415 or the network wobbles
    return r
def main():
    global _run_start, _fetch_start
    _run_start = time.monotonic(); _fetch_start = _run_start   # the breaker window counts from the start of the fetch phase
    import os; os.makedirs("data",exist_ok=True)
    srcs=json.load(open("sources.json"))["sources"]
    try: old={a["id"]:a for a in json.load(open("data/articles.json"))["articles"]}
    except Exception: old={}
    status={}; new=0
    direct=[s for s in srcs if s.get("mode")!="gnews"]
    gn=[s for s in srcs if s.get("mode")=="gnews"]
    res={}
    with cf.ThreadPoolExecutor(8) as ex:          # direct feeds, unchanged
        for r in ex.map(get_direct,direct): res[r[0]["id"]]=r
    with cf.ThreadPoolExecutor(2) as ex:
        for r in ex.map(get_retry,gn): res[r[0]["id"]]=r
    for src,items,err in [res[s["id"]] for s in srcs if s["id"] in res]:
        items=items[:PER_SRC]
        status[src["id"]]={"name":src["name"],"ok":err is None,"count":len(items),"error":err}
        for a in items:
            if a["id"] in old:
                o=old[a["id"]]; a["published"]=o["published"]  # keep first-seen date
                a["image"]=a["image"] or o.get("image"); a["img_checked"]=o.get("img_checked",False); a["real"]=o.get("real"); a["tries"]=o.get("tries",0); a["body"]=o.get("body",False); a["bv"]=o.get("bv"); a["berr"]=o.get("berr")
                a["body_checked"]=True if a["body"] else bool(o.get("bv")==2 and o.get("body_checked"))
                if not a["body"]: a["tries"]=o.get("tries",0) if o.get("bv")==2 else 0
                if a["body"]: a["bv"]=2
            else: new+=1
            old[a["id"]]=a
    for a in old.values():   # full text carried by the RSS item itself (no page fetch, works for sites that block servers)
        fc=a.pop("_fc",None)
        if fc and not a.get("body"):
            os.makedirs(".cache/b",exist_ok=True)
            json.dump({"p":fc},open(".cache/b/%s.json"%a["id"],"w"),ensure_ascii=False,separators=(",",":"))
            a["body"]=True; a["body_checked"]=True; a["bv"]=2; a["berr"]=None
    try: GR=json.load(open("gnews_real.json"))   # Google News links decoded in a real browser (Google rate-limits the server)
    except Exception: GR={}
    for a in old.values():
        if GR.get(a["id"]) and not a.get("real"): a["real"]=GR[a["id"]]
    try: BB=json.load(open("browser_bodies.json"))   # full text fetched with a real browser for sites that block servers (Cloudflare)
    except Exception: BB={}
    for a in old.values():
        p=BB.get(a["id"])
        if p and not a.get("body"):
            os.makedirs(".cache/b",exist_ok=True)
            json.dump({"p":p},open(".cache/b/%s.json"%a["id"],"w"),ensure_ascii=False,separators=(",",":"))
            a["body"]=True; a["body_checked"]=True; a["bv"]=2; a["berr"]=None
    import os as _os
    if _breaker["fired"]:                              # network is down: enrichment would only burn time
        print("og:image lookups 0 (skipped: circuit breaker)")
    else:
        n=0 if _os.environ.get("SKIP_ENRICH") else enrich(list(old.values())); print("og:image lookups",n)
        validate_images(list(old.values()))
    fallback_images(list(old.values()),srcs)
    cut=datetime.now(timezone.utc)-timedelta(days=KEEP_DAYS)
    arts=[a for a in old.values() if datetime.fromisoformat(a["published"])>=cut]
    arts.sort(key=lambda a:a["published"],reverse=True); arts=arts[:MAX_ITEMS]
    keep={a["id"]+".json" for a in arts}
    if os.path.isdir(".cache/b"):
        for fn in os.listdir(".cache/b"):
            if fn not in keep: os.remove(".cache/b/"+fn)
    cov={}
    for a in arts:
        c=cov.setdefault(a["source"],{"name":a["source_name"],"total":0,"body":0,"errors":{}})
        c["total"]+=1; c["body"]+=1 if a.get("body") else 0
        if not a.get("body"):
            k=a.get("berr") or ("pending" if not a.get("body_checked") else "no-text-found")
            c["errors"][k]=c["errors"].get(k,0)+1
    json.dump({"updated":datetime.now(timezone.utc).isoformat(),"total":len(arts),"body":sum(1 for a in arts if a.get("body")),"sources":cov},open("data/coverage.json","w"),ensure_ascii=False,separators=(",",":"))
    json.dump({"updated":datetime.now(timezone.utc).isoformat(),"new":new,"sources":status,"articles":arts},
      open("data/articles.json","w"),ensure_ascii=False,separators=(",",":"))
    import os as _os2
    if not _os2.environ.get("SKIP_INDEX"):
        try:
            import build_search; build_search.build("data")
        except Exception as e: print("search index failed:",e)
        try:
            import embed_check; print("embed",embed_check.build("data"))
        except Exception as e: print("embed check failed:",e)
    ok=sum(s["ok"] for s in status.values()); print(f"sources ok {ok}/{len(srcs)}, articles {len(arts)}, new {new}")
    if _breaker["fired"]:
        skipped=sum(1 for s in status.values() if s.get("error")==SKIP_ERR)
        print(f"circuit breaker: {_breaker['count']} connection errors within the first {BREAKER_WINDOW}s (tripped at {_breaker['elapsed']:.0f}s) - fetching stopped, {skipped} feeds not fetched, {_breaker['retries_skipped']} retries skipped", flush=True)
    if _retry_state["cap_hit"]:
        print(f"retry cap reached: {_retry_state['used']} retries used, {_retry_state['skipped_cap']} feeds went unretried", flush=True)
    if _retry_state["deadline_hit"]:
        print(f"retry deadline hit at 20m: {_retry_state['used']} retries used, {_retry_state['skipped_deadline']} feeds went unretried", flush=True)
    for k,s in status.items():
        if not s["ok"]: print("FAIL",k,s["error"])
    if ok==0 and not _breaker["fired"]: sys.exit(1)   # a tripped breaker still commits what it has; a silent zero does not
if __name__=="__main__": main()

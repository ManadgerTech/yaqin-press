#!/usr/bin/env python3
"""Yaqin Press aggregator: fetch RSS/Atom feeds -> data/articles.json. Stdlib only, free."""
import json, re, hashlib, html, sys, time, random, threading, queue, collections, urllib.request, concurrent.futures as cf
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
KEEP_DAYS, MAX_ITEMS, PER_SRC = 3, 4000, 40
NET_FLAP_THRESHOLD = 10   # a round with more network errors than this is a network flap: its parse errors say nothing about the feed, so they must not feed the quarantine counter (order of Main 2026-12-16 22:07Z)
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
        if link.startswith("//"): link="https:"+link
        if not link or not title: continue
        if not re.match(r"^https?://",link,re.I): continue   # only http(s) links ever reach the feed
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
FETCH_TIMEOUT, SLOW_FETCH = 8, {}   # no source may wait more than 8s (order 2026-12-16 06:34Z)   # this one feed answers in 8-11s every time, the rest are well under 8
FEED_ACCEPT="application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5"
def feed_headers(src,accept=None):
    h={"User-Agent":UA,"Accept":accept or FEED_ACCEPT,
       "Accept-Language":"ar,fr;q=0.9,en;q=0.8","Accept-Encoding":"identity"}
    return h
# DNS probe (order of Main 2026-12-17 17:44Z): what name resolution said at the moment of a network failure, and whether the
# resolver was answering at all during the wave. Measurement only: nothing here changes a timeout, a spacing, the concurrency or a threshold.
DNS_SAMPLE_MAX = 10
DNS_REF_HOSTS = ["manadgertech.github.io","github.com","www.google.com"]
_DNS_LOCK = threading.Lock()
_DNS_SAMPLES = []          # one entry per sampled host, filled in by its probe thread
_DNS_SEEN = set()
_DNS_RESULT = {}
_DNS_EX = cf.ThreadPoolExecutor(max_workers=4)

def _dns_lookup(host):
    import socket
    t0=time.monotonic()
    try:
        inf=socket.getaddrinfo(host,443,proto=socket.IPPROTO_TCP)
        ips=[]
        for f in inf:
            a=f[4][0]
            if a not in ips: ips.append(a)
        return {"host":host,"ok":True,"ms":int((time.monotonic()-t0)*1000),"addr":ips[:3],"n":len(ips)}
    except Exception as e:
        return {"host":host,"ok":False,"ms":int((time.monotonic()-t0)*1000),"err":f"{type(e).__name__}: {e}"}

def _dns_note(src, err):
    """fire one resolution probe the moment a network failure happens; at most DNS_SAMPLE_MAX distinct hosts per round"""
    try:
        if not _net_only(err): return
        h=urllib.parse.urlsplit(src["url"]).hostname
        if not h: return
        with _DNS_LOCK:
            if h in _DNS_SEEN or len(_DNS_SAMPLES)>=DNS_SAMPLE_MAX: return
            _DNS_SEEN.add(h); _DNS_SAMPLES.append({"host":h,"at":datetime.now(timezone.utc).isoformat()})
            i=len(_DNS_SAMPLES)-1
        def _run(i=i,h=h):
            r=_dns_lookup(h)
            with _DNS_LOCK: _DNS_SAMPLES[i].update(r)
        _DNS_EX.submit(_run)
    except Exception: pass

def _dns_ref():
    """plain resolution test of the fixed reference hosts; bounded to 6s in total so a dead resolver cannot hold the round"""
    t0=time.monotonic(); fs=[_DNS_EX.submit(_dns_lookup,h) for h in DNS_REF_HOSTS]; out=[]
    for f,h in zip(fs,DNS_REF_HOSTS):
        try: out.append(f.result(timeout=max(0.2,6.0-(time.monotonic()-t0))))
        except Exception: out.append({"host":h,"ok":None,"err":"probe_timeout","ms":None})
    return out

def _dns_report():
    """cluster or spread: did the failing hosts share one resolver answer, or did each get its own?"""
    t0=time.monotonic()
    while True:
        with _DNS_LOCK: pend=sum(1 for x in _DNS_SAMPLES if "ok" not in x)
        if not pend or time.monotonic()-t0>4: break
        time.sleep(0.2)
    with _DNS_LOCK: s=[dict(x) for x in _DNS_SAMPLES]
    ok=[x for x in s if x.get("ok") is True]; bad=[x for x in s if x.get("ok") is False]
    pend=[x for x in s if "ok" not in x]; addrs=[]
    for x in ok:
        for a in (x.get("addr") or []):
            if a not in addrs: addrs.append(a)
    shared=None
    for x in ok:
        st=set(x.get("addr") or [])
        shared=st if shared is None else (shared & st)
    shared=sorted(shared or [])
    if not s: v="no_network_failures"
    elif not ok and not bad: v="probes_unfinished"
    elif ok and len(ok)>=int(0.8*len(s)):
        v="resolved_ok: %d/%d resolved (%d distinct addresses, one shared answer: %s) - names resolved, so the block was route/egress, not the resolver"%(len(ok),len(s),len(addrs),("yes "+",".join(shared[:2])) if shared else "no")
    elif bad and len(bad)>=int(0.8*len(s)):
        v="resolved_fail: %d/%d did not resolve - the resolver itself was not answering"%(len(bad),len(s))
    else:
        v="spread: %d resolved (%d distinct addresses), %d failed"%(len(ok),len(addrs),len(bad))
    return {"samples":s,"verdict":v,"distinct_addrs":len(addrs),"shared_addrs":shared[:3],"resolved":len(ok),"failed":len(bad),"pending":len(pend)}

_fail_ts = {}          # sid -> (seconds since fetch start, error) at the FIRST time this source failed in the round (Main 2026-12-19 06:44Z:
                       # without it a wave can only be described by its end state, and "did the shared host fail all at once or over minutes" is unanswerable)
_fail_ts_lock = threading.Lock()
def get(src, tries=2):
    # Main 2026-12-19 01:44Z: the first-attempt phase makes ONE real network call per source (tries=1) - a blind second attempt
    # 8s later against a host cluster that is still angry buys almost nothing and eats the retry window. The answer-class retries
    # below (415 with a plain Accept, 403 after 2s, ParseError with more time) stay in place for every call: those are the host
    # telling us something, not a blind duplicate. Retries (live queue, serial pass) keep both tries.
    for a in range(tries):
        if a and stop_fetching(): break             # the network is gone: do not spend a second attempt
        time.sleep(STAGGER_S)                       # stagger: 400 feeds from one IP otherwise look like a burst; pacing test 2026-12-18: 0.15 -> 0.35 was reverted the same morning (see data/pacing-test-2026-12-18.md)
        req=urllib.request.Request(src["url"],headers=feed_headers(src))
        try:
            with urllib.request.urlopen(req,timeout=SLOW_FETCH.get(src["id"],FETCH_TIMEOUT)) as r: return src,parse_feed(r.read(),src),None
        except Exception as e:
            err=f"{type(e).__name__}: {e}"; note_conn_fail(src, err)
            with _fail_ts_lock:
                _fail_ts.setdefault(src["id"], (round(time.monotonic()-_fetch_start,1), err[:70]))
            if "415" in str(e):
                # some hosts reject the feed Accept header: retry the same URL once with a plain Accept
                try:
                    req2=urllib.request.Request(src["url"],headers=feed_headers(src,"*/*"))
                    with urllib.request.urlopen(req2,timeout=SLOW_FETCH.get(src["id"],FETCH_TIMEOUT)) as r:
                        print(f"415 retry ok {src['id']}",flush=True); return src,parse_feed(r.read(),src),None
                except Exception as e2:
                    err=f"{type(e2).__name__}: {e2}"; note_conn_fail(src, err)
            elif "403" in str(e):
                # a 403 here is usually rate limiting, not a permanent refusal: one polite retry after 2s
                try:
                    time.sleep(2)
                    with urllib.request.urlopen(urllib.request.Request(src["url"],headers=feed_headers(src)),timeout=SLOW_FETCH.get(src["id"],FETCH_TIMEOUT)) as r:
                        print(f"403 retry ok {src['id']}",flush=True); return src,parse_feed(r.read(),src),None
                except Exception as e3:
                    err=f"{type(e3).__name__}: {e3}"; note_conn_fail(src, err)
            elif type(e).__name__ in ("ParseError","XMLParseError") or "ParseError" in str(e):
                # a slow host that gets cut off looks exactly like a broken feed: one retry with more time, and log what came back
                raw=b""
                try:
                    with urllib.request.urlopen(urllib.request.Request(src["url"],headers=feed_headers(src)),timeout=12) as r:
                        raw=r.read()
                    print(f"parse retry ok {src['id']}",flush=True); return src,parse_feed(raw,src),None
                except Exception as e4:
                    err=f"{type(e4).__name__}: {e4}"; note_conn_fail(src, err)
                    snip=raw[:200].decode("utf-8","ignore").replace("\n"," ").replace("\r"," ")
                    print(f"parse retry fail {src['id']} payload: {snip}",flush=True)
            _dns_note(src,err)
            time.sleep(1)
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
        with urllib.request.urlopen(req,timeout=8) as r: h=r.read(900000).decode("utf-8","ignore")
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
def enrich(arts,cap=800,gcap=400):
    import gdec
    _t0=time.monotonic(); ENRICH_BUDGET=300   # full text is nice, publishing on time is not optional
    arts=sorted(arts,key=lambda a:a["published"],reverse=True)  # newest first = first screens
    todo=[a for a in arts if "news.google.com" not in a["url"] and needs(a)][:cap]
    def _pi(u):
        if time.monotonic()-_t0 > ENRICH_BUDGET: return None
        return page_info(u)
    with cf.ThreadPoolExecutor(16) as ex:
        for a,info in zip(todo,ex.map(_pi,todo)):
            if info is not None: apply_info(a,info)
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
RETRY_CAP = 120                                      # shared retry budget across both pools; a 98-feed storm must not go two thirds unretried
FETCH_BUDGET = 840                                   # hard wall clock for the fetch phase: past this the run stops fetching and publishes
# Main 2026-12-19 00:25Z: a source never asked is a hole in the product, a source asked twice is a luxury. First attempts now own the
# whole 840s and retries live on whatever is left. The 630s first-attempt cap of 2026-12-18 18:41Z is gone: on the 00:15Z round it
# stopped the pools with 41 sources never attempted while 29 retries ran - exactly the trade Main refused.
PRIMARY_BUDGET = FETCH_BUDGET
PRIMARY_FRACTION = PRIMARY_BUDGET / FETCH_BUDGET
LIVE_RETRY_MAX = 80                                  # early retries are capped so a network storm cannot turn into a retry storm
_retry_state = {"used": 0, "cap_hit": False, "skipped_cap": 0, "budget_hit": False, "skipped_budget": 0}
_skipped_order = []
_retry_lock = threading.Lock()
_run_start = time.monotonic()
BREAKER_WINDOW = 60                                  # rolling window in seconds
BREAKER_MIN = 20                                     # 20 distinct hosts failing inside one window: stop fetching, skip retries
BREAKER_IGNORE = ("Network is unreachable", "Errno 101", "No route to host")   # per-host no-route/IPv6, not the runner's own network
BREAKER_PAUSE = 60                                   # on a trip: wait this long, then continue the round instead of skipping the rest
BREAKER_MAX_PAUSES = 3                               # at most 3 pauses per run, so the 25-minute job timeout is never at risk
_breaker = {"fired": False, "count": 0, "elapsed": 0.0, "retries_skipped": 0, "pauses": 0, "paused": 0.0, "hosts": []}   # hosts: the (host, error) pairs that tripped it - without them a trip is unexplainable after the fact (2026-12-18 09:05Z)
_breaker_lock = threading.Lock()
_conn_hosts = {}                                     # host -> last failure time inside the window
_415 = {"n": 0, "hosts": {}, "seen": set()}
_415_lock = threading.Lock()
_fetch_start = 0.0
STAGGER_S = 0.15                                   # per-request stagger before each fetch; pacing test 2026-12-18 05:00Z raised it to 0.35 and REVERTED at 06:05Z on Main's order: ordinary rounds went 226-250s -> 358s (~40% slower) and a storm round published only 295/398 with 29 feeds never attempted. See data/pacing-test-2026-12-18.md
NET_PASS_CAP = 600                                  # whole sequential retry pass for network-only failures (order of Main 2026-12-17 03:37Z, raised from 150 at 03:38Z: 150s only reached ~16 sources)
NET_PASS_MIN_BUDGET = 90                            # never start the pass with less than this left in the fetch budget (Main 2026-12-17 06:45Z): waiting 25s and retrying nothing is the worst of both
RUNNER_CUT_STREAK = 8                               # order of Main 2026-12-19 08:21Z: this many consecutive Errno 101 across unrelated hosts inside RUNNER_CUT_WINDOW means the runner's own path is cut, not the hosts
RUNNER_CUT_WINDOW = 120                             # the 101 streak only counts events that follow each other inside this many seconds
CUT_415_WINDOW = 60                                 # order of Main 2026-12-19 10:13Z: a 415 is the second signature of the same egress fault, and eight of them across eight domains inside a minute trip the same cut-off
_runner_cut = {"tripped": False, "armed": False, "which": "", "streak": 0, "hosts": [], "at": 0.0, "events": 0,
               "s101": {"ev": [], "hosts": 0, "peak": 0},
               "s415": {"ev": [], "hosts": 0, "peak": 0}}
_runner_cut_lock = threading.Lock()
def _is_101(err):
    return "Errno 101" in str(err or "")
def _is_415(err):
    return "HTTP Error 415" in str(err or "")
def _sig(err):
    if _is_101(err): return "101"
    if _is_415(err): return "415"
    return ""                                       # success, timeout, parse, 403, 5xx: a genuinely different thing
def _host_of(src):
    return urllib.parse.urlsplit(src.get("url", "")).netloc or src.get("id", "?")
def note_signal(host, err):
    # orders of Main 2026-12-19 08:21Z, 10:13Z and 11:09Z. A wave is not eight failures in a row: it is a stream of
    # different domains alternating two signatures, so each signature counts DISTINCT DOMAINS inside its own window,
    # whatever is interleaved between them. A 101 never resets the 415 window and a 415 never resets the 101 window;
    # a timeout, a ParseError, a 403, a 5xx or a success clears both, because it is a different thing.
    # ORDER OF MAIN 2026-12-19 11:58Z: MEASUREMENT ONLY. These counters stop nothing and no caller may branch on them.
    # Evidence (round 841, 2026-12-19 11:49Z): the only callers are the retry loops, which are exactly what a wave starves
    # - that round's serial pass was skipped_no_budget and the live loop managed 24 spaced retries - so a counter fed only
    # from there can never reach eight distinct domains inside a window; and wiring the primary pool into it would end a
    # wave round at ~t=76s with dozens of sources unasked, trading coverage for a saving we do not need. What handles a
    # wave is the honest partial publish and the next round's recovery. The numbers stay for the record.
    now = time.monotonic()
    sig = _sig(err)
    with _runner_cut_lock:
        if sig == "":                                   # a genuinely different answer: both windows start over
            for key in ("s101", "s415"):
                _runner_cut[key]["ev"] = []; _runner_cut[key]["hosts"] = 0
            return False
        key, window = ("s101", RUNNER_CUT_WINDOW) if sig == "101" else ("s415", CUT_415_WINDOW)
        st = _runner_cut[key]
        st["ev"] = [e for e in st["ev"] if now - e[0] <= window]
        st["ev"].append((now, host))
        hosts = set(e[1] for e in st["ev"])
        st["hosts"] = len(hosts)
        if len(hosts) > st.get("peak", 0):              # record the widest window this round saw; nothing acts on it
            st["peak"] = len(hosts)
            if len(hosts) >= _runner_cut["streak"]:     # keep the widest window of either signature, with the domains that made it
                _runner_cut["which"] = sig; _runner_cut["streak"] = len(hosts)
                _runner_cut["at"] = now; _runner_cut["events"] = len(st["ev"]); _runner_cut["hosts"] = sorted(hosts)
        return False

ENRICH_DEADLINE = 1200                            # if the fetch phase already took this long, skip enrichment and publish (Main 2026-12-17 06:47Z): worst case must stay clear of the 25-min job timeout
def _net_only(err):
    # a source that failed because the runner lost the network, not because the source answered badly
    e = str(err or "")
    if not e: return False
    if e.startswith("HTTPError") and "503" in e: return True          # 503 is temporary server-side state, not a verdict on the feed (Main 2026-12-17 06:45Z: 503 alone; 429/403/404/500 stay out)
    if e.startswith("HTTPError") or "ParseError" in e: return False   # 403/404/500/parse is the source's own answer: never retried in this pass
    return "URLError" in e or "TimeoutError" in e or "timed out" in e or "Errno 101" in e or "Errno 104" in e or "Connection reset" in e
SKIP_ERR = "skipped: circuit breaker (network down)"
SKIP_BUDGET = "skipped: fetch budget reached"
def breaker_signal(err):
    e = str(err or "")
    if any(x in e for x in BREAKER_IGNORE): return False        # a host with no route says nothing about the runner's network
    if re.search(r"HTTP Error 403\b", e): return False   # Main 2026-12-18 09:10Z: a 403 is the site answering, not the network failing - it must never feed the breaker streak (415/5xx keep counting exactly as before)
    if "Errno 111" in e or "Connection refused" in e: return True
    if "Errno 104" in e or "Connection reset" in e: return True
    if "timed out" in e or "TimeoutError" in e: return True
    if re.search(r"HTTP Error 415\b", e): return False  # Main 2026-12-18 23:38Z: a 415 is a media-type rejection from the host answering us, exactly like a 403 - it must not trip the breaker. It still counts in last_http_wall and those hosts stay in the retry queue; real timeouts and 5xx still trip it.
    if re.search(r"HTTP Error 5\d\d", e): return True
    return False
def note_conn_fail(src, err):
    if _breaker["fired"] or not breaker_signal(err): return
    host = urllib.parse.urlsplit(src.get("url", "")).netloc or src["id"]
    now = time.monotonic()
    pause = False
    with _breaker_lock:
        if _breaker["fired"]: return
        _conn_hosts[host] = (now, str(err or "")[:120])       # one host counts once, however many attempts it costs; keep the error so a trip can be explained
        for h, v in list(_conn_hosts.items()):
            if now - v[0] > BREAKER_WINDOW: del _conn_hosts[h]
        if len(_conn_hosts) >= BREAKER_MIN:
            if _breaker["pauses"] < BREAKER_MAX_PAUSES:
                _breaker["pauses"] += 1; n = len(_conn_hosts); _conn_hosts.clear()
                _breaker["paused"] += BREAKER_PAUSE; pause = True
                print(f"circuit breaker: {n} distinct hosts failing within a rolling {BREAKER_WINDOW}s - pausing {BREAKER_PAUSE}s then continuing the round (pause {_breaker['pauses']}/{BREAKER_MAX_PAUSES})", flush=True)
            else:
                _breaker["fired"] = True; _breaker["count"] = len(_conn_hosts); _breaker["elapsed"] = now - _fetch_start
                _breaker["hosts"] = sorted(({"host": h, "err": v[1]} for h, v in _conn_hosts.items()), key=lambda x: x["host"])[:30]
    if pause:
        time.sleep(BREAKER_PAUSE)                            # outside the lock: other workers keep going during the pause
def note_415(src, err):
    if "415" not in str(err or "") or src["id"] in _415["seen"]: return
    host = urllib.parse.urlsplit(src.get("url", "")).netloc or src["id"]
    with _415_lock:
        _415["seen"].add(src["id"]); _415["n"] += 1
        _415["hosts"][host] = _415["hosts"].get(host, 0) + 1
    print(f"415 {src['id']} {host} at {datetime.now(timezone.utc).strftime('%H:%M')}Z", flush=True)
def over_budget():
    if time.monotonic() - _fetch_start - _breaker["paused"] > FETCH_BUDGET:
        _retry_state["budget_hit"] = True
        return True
    return False
def stop_fetching():
    return _breaker["fired"] or over_budget()
def mark_not_attempted(src):
    with _retry_lock:
        if len(_skipped_order) < 10: _skipped_order.append(src["id"])
_primary_hit = {"hit": False, "at": 0.0}
def past_primary():
    if time.monotonic() - _fetch_start - _breaker["paused"] > PRIMARY_BUDGET:
        _primary_hit["hit"] = True; _primary_hit["at"] = time.monotonic() - _fetch_start
        return True
    return False
def stop_primary():
    # the pools stop at the primary deadline; the retry machinery may keep going to the full FETCH_BUDGET
    return _breaker["fired"] or past_primary()
_live_q = queue.Queue()
_live_stop = threading.Event()
_live_lock = threading.Lock()
_live = {"queued": 0, "retried": 0, "recovered": 0, "stopped": "", "started": 0.0}
_live_done = {}      # sid -> result tuple from an early retry that succeeded (applied to res after the pools finish)
_live_closed = {"closed": False, "frozen": False}   # closed: the pools have finished, so an empty queue means done; frozen: main has read the recoveries, stop writing
_live_queued = set()  # sid already queued for an early retry (dedupe on offer)
_first_done = threading.Event()   # set the moment both pools have finished: only then may a retry start (Main 2026-12-19 00:25Z)
_live_tried = set()   # sid actually retried early: only then may the sequential pass skip it, so nothing is lost if the early worker stops
def _queue_eligible(err):
    # what a retry may touch, unchanged in substance: network-only failures, plus the two classes where the host itself asks us to come
    # back (415 media-type rejection, 429 rate limit). 403/404/500/ParseError stay out: a verdict is not weather.
    if _net_only(err): return True
    return bool(re.search(r"HTTP Error (415|429)\b", str(err or "")))
def offer_live_retry(src, err):
    # order of Main 2026-12-18 18:41Z + 2026-12-19 00:25Z: the failures of this round are queued as they happen, and the queue drains
    # once every source has had its one attempt (see _first_done), so a retry can never take the slot of a source never asked.
    if not _queue_eligible(err): return
    sid = src["id"]
    with _live_lock:
        if sid in _live_queued: return
        _live_queued.add(sid); _live["queued"] += 1
    try: _live_q.put_nowait(sid)
    except Exception: pass
def _live_retry_loop(byid):
    # order of Main 2026-12-18 23:38Z: the early retry runs to the end of its window (the 840s fetch budget),
    # not to the end of the pools - the reserve exists so a wave's failures get retried, not to sit idle.
    while True:
        if _live_stop.is_set(): return
        if not _first_done.is_set():                 # Main 2026-12-19 00:25Z: no retry while a source has not been asked once
            if _live_closed["closed"]: return
            time.sleep(0.5); continue
        try: sid = _live_q.get(timeout=1.0)
        except queue.Empty:
            if _live_closed["closed"]: return
            continue
        if sid is None: return
        if _breaker["fired"]:
            _live["stopped"] = _live["stopped"] or "breaker"; return
        if over_budget():
            _live["stopped"] = _live["stopped"] or "budget"; return
        with _live_lock:
            if _live["retried"] >= LIVE_RETRY_MAX:
                _live["stopped"] = _live["stopped"] or "cap"; return
            _live_tried.add(sid)
        time.sleep(1.0)          # one at a time and spaced: an early retry must not add to the burst that caused the failure
        s = byid.get(sid)
        if not s: continue
        r = get(s)
        note_signal(_host_of(s), r[2])       # measurement only: stops nothing (Main 2026-12-19 11:58Z)
        with _live_lock:
            _live["retried"] += 1
            if r[2] is None and not _live_closed["frozen"]:
                _live_done[sid] = r; _live["recovered"] += 1
def retryable(err):
    e = str(err or "")
    if not e: return False
    if "SSL" in e or "CERTIFICATE" in e: return False    # a broken certificate will not fix itself in 25 seconds
    if any(x in e for x in BREAKER_IGNORE): return False  # no route will not heal in 25s either: next round, not this one
    return "429" in e or "415" in e or "URLError" in e or "TimeoutError" in e or "timed out" in e
def take_retry(src, err, wait=25):
    if _breaker["fired"]:                             # breaker fired: the retry queue is skipped entirely
        with _retry_lock: _breaker["retries_skipped"] += 1
        return False
    remaining = FETCH_BUDGET - (time.monotonic() - _fetch_start - _breaker["paused"])
    if remaining < wait + 15:                         # never start a wait the budget cannot cover
        with _retry_lock:
            _retry_state["skipped_budget"] += 1; _retry_state["budget_hit"] = True
        return False
    with _retry_lock:
        if _retry_state["used"] >= RETRY_CAP:
            _retry_state["cap_hit"] = True
            _retry_state["skipped_cap"] += 1
            return False
        _retry_state["used"] += 1
    print(f"retry {src['name']} ({src['id']}): {err} - waited {wait}s", flush=True)
    return True
def get_retry(src):
    if stop_primary(): mark_not_attempted(src); return src,[],(SKIP_ERR if _breaker["fired"] else SKIP_BUDGET)
    time.sleep(0.75)                                   # Google News: spaced out, Google 429s a burst
    if stop_primary(): mark_not_attempted(src); return src,[],(SKIP_ERR if _breaker["fired"] else SKIP_BUDGET)
    r=get(src, tries=1)                               # exactly one network call: see get_direct
    note_415(src, r[2]); offer_live_retry(src, r[2])
    return r
def get_direct(src):
    if stop_primary(): mark_not_attempted(src); return src,[],(SKIP_ERR if _breaker["fired"] else SKIP_BUDGET)
    r=get(src, tries=1)                               # exactly one network call: a retry here would hold a pool slot a source never asked needs
    note_415(src, r[2]); offer_live_retry(src, r[2])
    return r
def main():
    global _run_start, _fetch_start, _DNS_RESULT
    _run_start = time.monotonic(); _fetch_start = _run_start   # the breaker window counts from the start of the fetch phase
    _DNS_BASE_F=[_DNS_EX.submit(_dns_lookup,h) for h in DNS_REF_HOSTS]   # plain resolution test at the start of the round (Main 2026-12-17 17:44Z)
    import os; os.makedirs("data",exist_ok=True)
    srcs=json.load(open("sources.json"))["sources"]
    try: QUAR=json.load(open("data/quarantine.json"))
    except Exception: QUAR={}
    try: BUDGET_FIRST=json.load(open("data/budget_skipped.json"))
    except Exception: BUDGET_FIRST=[]
    try: NETFAILS=json.load(open("data/net-fails.json"))   # how many rounds each source has failed with a network error: the retry pass goes where recovery is likeliest
    except Exception: NETFAILS={}
    _nowq=datetime.now(timezone.utc)
    def _quarantined(sid):
        q=QUAR.get(sid)
        if not q: return False
        try: return datetime.fromisoformat(str(q.get("until","")))>_nowq
        except Exception: return False
    active=[s for s in srcs if not _quarantined(s["id"])]
    if len(active)!=len(srcs): print(f"quarantine: {len(srcs)-len(active)} feeds held out of this round",flush=True)
    _first=set(BUDGET_FIRST)
    try: old={a["id"]:a for a in json.load(open("data/articles.json"))["articles"]}
    except Exception: old={}
    status={}; new=0
    direct=[s for s in active if s.get("mode")!="gnews"]
    direct=sorted(direct,key=lambda s:0 if s["id"] in _first else 1)   # feeds skipped on the last budget go first
    gn=[s for s in active if s.get("mode")=="gnews"]
    res={}
    _byid={s["id"]:s for s in active}
    _live["started"]=time.monotonic()
    _live_th=threading.Thread(target=_live_retry_loop,args=(_byid,),daemon=True); _live_th.start()
    with cf.ThreadPoolExecutor(6) as ex:          # direct feeds: 6 workers, small stagger (403 rate-limit fix 2026-12-16); back from the 4-worker A/B (2026-12-16 18:45Z): the URLError wall hit 4 workers too
        for r in ex.map(get_direct,direct): res[r[0]["id"]]=r
    with cf.ThreadPoolExecutor(2) as ex:
        for r in ex.map(get_retry,gn): res[r[0]["id"]]=r
    _first_attempts_s=time.monotonic()-_fetch_start-_breaker["paused"]
    _first_done.set()                    # every source has now been asked once: the retry queue may start spending what is left
    _live_closed["closed"]=True          # no more failures will be queued: an empty queue now means done
    _join_for=max(0.0, FETCH_BUDGET - (time.monotonic()-_fetch_start-_breaker["paused"])) + 60
    _live_th.join(timeout=_join_for)     # bounded by the fetch budget, so this can never outrun the round
    if _live_th.is_alive():
        _live_stop.set()
        try: _live_q.put_nowait(None)
        except Exception: pass
        _live_th.join(timeout=20)
    with _live_lock:
        _live_closed["frozen"]=True
        _recovered_live=dict(_live_done)
    for _sid,_r in _recovered_live.items(): res[_sid]=_r    # an early retry that succeeded wins over the pool's failure entry
    if _live["queued"]:
        _lstop=(", stopped early: "+_live["stopped"]) if _live["stopped"] else ""
        _handed=max(0,_live["queued"]-_live["retried"])
        print(f"live retry: {_live['queued']} network failures retried as they happened, retried {_live['retried']}, recovered {_live['recovered']}{_lstop}"
              + (f", {_handed} handed to the sequential pass" if _handed else ""), flush=True)
    # network-only retry pass (order of Main 2026-12-17 03:37Z): one retry per source, sequential - parallelism is what takes sites down.
    # One jittered wait at the start of the pass, not before every source: a 20-30s wait per source would eat the whole cap in waiting.
    # The queue is ordered by how many rounds each source has failed with a network error, so the time goes where recovery is likeliest.
    _netpass={"candidates":0,"retried":0,"recovered":0,"capped":False,"stopped":"","runner_cut":False}
    _cand=[s for s in active if s["id"] in res and _net_only(res[s["id"]][2]) and s["id"] not in _live_tried]
    _cand.sort(key=lambda s:(0 if _is_101(res[s["id"]][2]) else 1, -int(NETFAILS.get(s["id"],0) or 0), s["id"]))   # order of Main 2026-12-19 08:21Z: Errno 101 goes ahead of everything else (the one failure where a second attempt seconds later has a real chance); timeouts and parse errors keep their place behind it, then most-persistent first (2026-12-17 03:38Z)
    if _cand: print("retry queue: %d candidates, %d of them Errno 101 and sent first"%(len(_cand),sum(1 for s in _cand if _is_101(res[s["id"]][2]))),flush=True)
    _netpass["candidates"]=len(_cand)
    _passwait=random.uniform(20,30)
    _netpass["budget_left"]=int(max(0, FETCH_BUDGET - (time.monotonic()-_fetch_start-_breaker["paused"]))) if _cand else None
    if _cand and _breaker["fired"]:
        _netpass["stopped"]="skipped_breaker"
    elif _cand and _netpass["budget_left"] < max(NET_PASS_MIN_BUDGET, _passwait+30):
        # order of Main 2026-12-17 06:45Z + 06:47Z: the wait and the retries are fetch time like any other, so the pass only starts if it fits
        _netpass["stopped"]="skipped_no_budget"
    elif _cand:
        _pt0=time.monotonic()
        time.sleep(_passwait)
        for s in _cand:
            if time.monotonic()-_pt0 >= NET_PASS_CAP:
                _netpass["capped"]=True; _netpass["stopped"]="cap"; break
            if stop_fetching():
                _netpass["capped"]=True; _netpass["stopped"]=("breaker" if _breaker["fired"] else "budget"); break
            r=get(s); _netpass["retried"]+=1
            if r[2] is None: res[s["id"]]=r; _netpass["recovered"]+=1
            note_signal(_host_of(s), r[2])   # measurement only: stops nothing (Main 2026-12-19 11:58Z)
    if _cand:
        if _netpass["stopped"]=="cap": _stopmsg=", stopped at the %ds cap"%NET_PASS_CAP
        elif _netpass["stopped"]=="skipped_no_budget": _stopmsg=", skipped_no_budget: only %ds of fetch budget left (<%ds)"%(int(_netpass["budget_left"] or 0),NET_PASS_MIN_BUDGET)
        elif _netpass["stopped"]=="skipped_breaker": _stopmsg=", skipped_breaker: circuit breaker fired"
        elif _netpass["stopped"]: _stopmsg=", stopped early: "+_netpass["stopped"]
        else: _stopmsg=""
        print(f"network retry pass: {_netpass['candidates']} network-only failures, retried {_netpass['retried']}, recovered {_netpass['recovered']}"+_stopmsg, flush=True)
    if _runner_cut["streak"]:
        print("signal counters (measurement only - they stop nothing): up to %d distinct domains on %s inside the window (%d events)" % (_runner_cut["streak"], _runner_cut["which"], _runner_cut["events"]), flush=True)
    # DNS evidence for the wave (Main 2026-12-17 17:44Z): the moment-of-failure probes, plus a plain resolution test run right now.
    _dns_base=[]
    for f,h in zip(_DNS_BASE_F,DNS_REF_HOSTS):
        try: _dns_base.append(f.result(timeout=0.05))
        except Exception: _dns_base.append({"host":h,"ok":None,"err":"unfinished","ms":None})
    _dns_netfail=[k for k,v in res.items() if _net_only(v[2])]
    _dns_during=_dns_ref() if _dns_netfail else []
    _dns_rep=_dns_report()
    _DNS_RESULT={"baseline":_dns_base,"during":_dns_during,"net_fail_hosts":len(set((urllib.parse.urlsplit(s["url"]).hostname or "") for s in active if s["id"] in res and _net_only(res[s["id"]][2])))}
    _DNS_RESULT.update(_dns_rep)
    if _dns_rep["samples"] or _dns_during:
        _fmt=lambda xs: ", ".join("%s=%s"%(x.get("host"),("ok" if x.get("ok") else (x.get("err") or "pending"))) for x in xs)
        print("dns: reference hosts at round start: "+_fmt(_dns_base), flush=True)
        if _dns_during: print("dns: reference hosts during the wave: "+_fmt(_dns_during), flush=True)
        for x in _dns_rep["samples"][:DNS_SAMPLE_MAX]:
            _ans=(",".join(x.get("addr") or [])+" (%sms)"%x.get("ms")) if x.get("ok") else (x.get("err") or "pending")
            print("dns sample %s -> %s"%(x.get("host"),_ans), flush=True)
        print("dns verdict: "+_dns_rep["verdict"], flush=True)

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
        if GR.get(a["id"]) and not a.get("real"):
            _r=str(GR[a["id"]]).strip()
            if re.match(r"^https?://",_r,re.I): a["real"]=_r
    try: BB=json.load(open("browser_bodies.json"))   # full text fetched with a real browser for sites that block servers (Cloudflare)
    except Exception: BB={}
    for a in old.values():
        p=BB.get(a["id"])
        if p and not a.get("body"):
            os.makedirs(".cache/b",exist_ok=True)
            json.dump({"p":p},open(".cache/b/%s.json"%a["id"],"w"),ensure_ascii=False,separators=(",",":"))
            a["body"]=True; a["body_checked"]=True; a["bv"]=2; a["berr"]=None
    import os as _os
    _elapsed_end=time.monotonic()-_run_start
    _enrich_skipped=bool(_elapsed_end > ENRICH_DEADLINE)
    if _enrich_skipped:                                # order of Main 2026-12-17 06:47Z: publishing without enrichment beats losing the round to the job timeout
        print(f"enrich skipped: {int(_elapsed_end)}s elapsed (> {ENRICH_DEADLINE}s deadline) - writing and publishing what we have", flush=True)
    elif _breaker["fired"]:                            # network is down: enrichment would only burn time
        print("og:image lookups 0 (skipped: circuit breaker)")
    else:
        n=0 if _os.environ.get("SKIP_ENRICH") else enrich(list(old.values())); print("og:image lookups",n)
        validate_images(list(old.values()))
    fallback_images(list(old.values()),srcs)
    cut=datetime.now(timezone.utc)-timedelta(days=KEEP_DAYS)
    arts=[a for a in old.values() if datetime.fromisoformat(a["published"])>=cut]
    arts.sort(key=lambda a:a["published"],reverse=True)
    seen_u=set(); seen_t=set(); ded=[]                     # one per URL, one per identical title per day
    for a in arts:
        u=(a.get("url") or "").split("#")[0].strip()
        t=(a.get("title") or "").strip()
        d=(a.get("published") or "")[:10]
        if u and u in seen_u: continue
        if t and (t,d) in seen_t: continue
        if u: seen_u.add(u)
        if t: seen_t.add((t,d))
        ded.append(a)
    arts=ded[:MAX_ITEMS]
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
    ok_now=sum(1 for s in status.values() if s.get("ok"))
    prev_ok=None
    prev_n=None
    try:
        if os.path.exists("data/articles.json"):
            with open("data/articles.json",encoding="utf-8") as _pf: _prev=json.load(_pf)
            prev_ok=sum(1 for s in _prev.get("sources",{}).values() if s.get("ok"))
            prev_n=len(_prev.get("articles") or [])
    except Exception as e: print("previous dataset unreadable:",e)
    keep_prev = prev_ok is not None and (ok_now < 300 or (prev_ok > 0 and ok_now < 0.6*prev_ok))
    target = "data/articles.partial.json" if keep_prev else "data/articles.json"
    # failover: a thin fresh round beats a stale live dataset (order of 2026-12-16 01:42Z)
    if keep_prev:
        prev_updated=None
        try: prev_updated=datetime.fromisoformat(str(_prev.get("updated")))
        except Exception: pass
        if prev_updated is not None and prev_updated.tzinfo is None: prev_updated=prev_updated.replace(tzinfo=timezone.utc)
        age_s=(datetime.now(timezone.utc)-prev_updated).total_seconds() if prev_updated else 0
        if prev_updated is not None and age_s > 2400:
            if prev_n and len(arts) >= 0.9*prev_n and ok_now >= 300 and ok_now >= 0.9*(prev_ok or 0):
                target="data/articles.json"
                print(f"FAILOVER: live dataset was {int(age_s/60)} min old and this round holds {len(arts)}/{prev_n} articles; publishing instead of holding",flush=True)
            else:
                print(f"FAILOVER SKIPPED: live dataset {int(age_s/60)} min old but this round holds only {len(arts)} articles vs {prev_n} live; keeping the fuller dataset",flush=True)
    # order of Main 2026-12-17 17:59Z: a round blocked by the breaker still publishes what it collected instead of freezing the live
    # dataset - the pool is kept (nothing older replaces anything newer) and the dataset carries round.mode=partial_breaker plus the
    # honest count (ok_now of len(active) sources), so the page can say "238 of 400" rather than a number we invented.
    _blocked_publish=bool(keep_prev)   # order of Main 2026-12-17 22:27Z: EVERY blocked round publishes what it collected with the honest
    _breaker_partial=bool(keep_prev and _breaker["fired"])   # count - the 300 floor now decides the label ("complete"), not publishing
    if _blocked_publish:
        target="data/articles.json"
        _why=("circuit breaker fired" if _breaker_partial else "ok %d < 300 or < 60%% of previous %d"%(ok_now,prev_ok or 0))
        print(f"BLOCKED PARTIAL PUBLISH: {_why}; publishing this round's {ok_now}/{len(active)} sources with the honest count",flush=True)
    json.dump({"updated":datetime.now(timezone.utc).isoformat(),"total":len(arts),"body":sum(1 for a in arts if a.get("body")),"sources":cov},open("data/coverage.json","w"),ensure_ascii=False,separators=(",",":"))
    _pub_ns=len({a.get("source") for a in arts})
    _pub_mode=("partial_breaker" if _breaker_partial else ("partial_blocked" if keep_prev else "full"))
    _round_meta={"ok":ok_now,"total":len(active),"sources_in_data":_pub_ns,"mode":_pub_mode,
                 "reason":(("circuit breaker fired" if _breaker_partial else ("held: ok %d < 300 or < 60%% of previous %d"%(ok_now,prev_ok or 0))) if keep_prev else ""),"at":datetime.now(timezone.utc).isoformat()}
    json.dump({"updated":datetime.now(timezone.utc).isoformat(),"new":new,"round":_round_meta,"sources":status,"articles":arts},
      open(target,"w"),ensure_ascii=False,separators=(",",":"))
    _w503=sorted(k for k,st in status.items() if str(st.get("error") or "").startswith("HTTPError") and "503" in str(st.get("error")))
    _w429=sorted(k for k,st in status.items() if str(st.get("error") or "").startswith("HTTPError") and "429" in str(st.get("error")))
    _w403=sorted(k for k,st in status.items() if str(st.get("error") or "").startswith("HTTPError") and "403" in str(st.get("error")))
    if _w503 or _w429 or _w403:
        print(f"http wall: {len(_w503)} sources answered 503, {len(_w429)} answered 429, {len(_w403)} answered 403 | 503: "+(", ".join(_w503) or "-")+" | 429: "+(", ".join(_w429) or "-")+" | 403: "+(", ".join(_w403) or "-"), flush=True)
    _net_err=sum(1 for s in status.values() if s.get("error") and ("URLError" in str(s["error"]) or "TimeoutError" in str(s["error"])))
    _pn=sum(1 for s in status.values() if not s.get("ok") and "ParseError" in str(s.get("error") or ""))
    _flap_reason=("network errors %d > %d"%( _net_err, NET_FLAP_THRESHOLD)) if _net_err>NET_FLAP_THRESHOLD else ("circuit breaker fired" if _breaker["fired"] else "")
    _network_flap=bool(_flap_reason)   # Main 2026-12-17 15:07Z: the breaker firing is stronger evidence of a wave than a counter that only counts what it managed to classify; a flap round must not park healthy feeds for 24h
    # guard status: a small record of every hold so we can see how often the guard held (order 2026-12-16 16:52Z)
    try:
        _not_attempted=sum(1 for s in status.values() if s.get("error") in (SKIP_BUDGET, SKIP_ERR))
        _reserve_s=int(max(0, FETCH_BUDGET-_first_attempts_s))
        _gp="data/guard-status.json"
        try: _gs=json.load(open(_gp))
        except Exception: _gs={"holds":[]}
        _holds=_gs.get("holds") or []
        _gs["updated"]=datetime.now(timezone.utc).isoformat()
        _gs["last_ok"]=ok_now; _gs["last_total"]=len(active); _gs["last_prev_ok"]=prev_ok
        _gs["last_articles"]=len(arts); _gs["last_target"]=target
        _gs["last_elapsed_s"]=round(time.monotonic()-_run_start,1)
        _gs["last_budget_hit"]=bool(_retry_state["budget_hit"])
        _gs["last_budget_skipped"]=sum(1 for s in status.values() if s.get("error")==SKIP_BUDGET)
        _gs["last_network_errors"]=_net_err; _gs["last_network_flap"]=_network_flap
        _gs["last_flap_reason"]=_flap_reason
        if _network_flap:
            _fh=_gs.get("flap_history") or []
            _fh.append({"at":_gs["updated"],"reason":_flap_reason,"parse_skipped":_pn})   # Main 2026-12-17 15:07Z: every round where counting was skipped, with the reason
            _gs["flap_history"]=_fh[-20:]
        _netpass["runner_cut"]=False          # Main 2026-12-19 11:58Z: instrumentation only, it stops nothing
        _gs["last_net_pass"]=_netpass
        _gs["last_runner_cut"]={"tripped":False,"armed":False,"which":_runner_cut["which"],"domains":_runner_cut["streak"],"events":_runner_cut["events"],"window_s":{"101":RUNNER_CUT_WINDOW,"415":CUT_415_WINDOW},"at_s":round(max(0.0,_runner_cut["at"]-_run_start),1) if _runner_cut["at"] else None,"peak_101":_runner_cut["s101"].get("peak",0),"peak_415":_runner_cut["s415"].get("peak",0),"hosts_101":_runner_cut["s101"]["hosts"],"hosts_415":_runner_cut["s415"]["hosts"],"hosts":_runner_cut["hosts"][:20],"note":"measurement only - these counters stop nothing (order of Main 2026-12-19 11:58Z)"}
        _gs["last_live_retry"]={"queued":_live["queued"],"retried":_live["retried"],"recovered":_live["recovered"],"stopped":_live["stopped"],
                                "primary_capped":bool(_not_attempted),"primary_budget_s":PRIMARY_BUDGET,"reserve_s":_reserve_s,
                                "not_attempted":_not_attempted,"first_attempts_s":round(_first_attempts_s,1)}
        _gs["last_enrich_skipped"]=_enrich_skipped
        _gs["net_fail_top"]=sorted(((k,v) for k,v in NETFAILS.items()), key=lambda kv:-kv[1])[:5]
        _gs["last_fail_timing"]=[{"id":k,"t":v[0],"err":v[1]} for k,v in sorted(_fail_ts.items(), key=lambda kv:kv[1][0])][:120]
        _gs["last_http_wall"]={"503":_w503,"429":_w429,"403":_w403}
        _w5xx=sorted(k for k,st in status.items() if str(st.get("error") or "").startswith("HTTPError") and re.search(r"HTTP Error 5\d\d", str(st.get("error") or "")))
        _w415=sorted(k for k,st in status.items() if str(st.get("error") or "").startswith("HTTPError") and "415" in str(st.get("error")))
        _gs["last_http_wall"]["5xx"]=_w5xx; _gs["last_http_wall"]["415"]=_w415   # both feed the breaker, so a trip must never be invisible again
        _gs["last_breaker"]={"fired":bool(_breaker["fired"]),"count":_breaker["count"],"pauses":_breaker["pauses"],"paused_s":round(_breaker["paused"],1),"hosts":_breaker.get("hosts") or []}
        _gs["last_dns"]=_DNS_RESULT   # Main 2026-12-17 17:44Z: resolver answer at the moment of failure, and whether the failures clustered
        if _DNS_RESULT.get("samples") or _DNS_RESULT.get("during"):
            _dh=_gs.get("dns_history") or []   # keep the last 10 rounds that had network failures: the next round used to overwrite the evidence within minutes
            _dh.append({"at":_gs["updated"],"verdict":_DNS_RESULT.get("verdict"),"resolved":_DNS_RESULT.get("resolved"),"failed":_DNS_RESULT.get("failed"),
                        "distinct_addrs":_DNS_RESULT.get("distinct_addrs"),"shared_addrs":_DNS_RESULT.get("shared_addrs"),"net_fail_hosts":_DNS_RESULT.get("net_fail_hosts"),
                        "samples":[{k:v for k,v in x.items() if k in ("host","ok","ms","addr","err")} for x in (_DNS_RESULT.get("samples") or [])]})
            _gs["dns_history"]=_dh[-10:]
        _wall=_gs.get("http_wall_history") or []
        _wall.append({"at":_gs["updated"],"n503":len(_w503),"n429":len(_w429),"n403":len(_w403),"ids503":_w503,"ids429":_w429,"ids403":_w403})
        _gs["http_wall_history"]=_wall[-20:]   # rolling 20 rounds: is the same set of domains repeating?
        if keep_prev:
            _why=[]
            if ok_now<300: _why.append("ok %d < 300"%ok_now)
            if prev_ok and ok_now<0.6*prev_ok: _why.append("ok %d < 60%% of previous %d"%(ok_now,prev_ok))
            _holds.append({"at":_gs["updated"],"ok":ok_now,"total":len(active),"prev_ok":prev_ok,"articles":len(arts),"reason":"; ".join(_why) or "hold","published_to":target,"mode":("partial_breaker" if _breaker_partial else ("partial_blocked" if keep_prev else "hold")),"elapsed_s":_gs["last_elapsed_s"],"budget_skipped":_gs["last_budget_skipped"]})
            _gs["holds"]=_holds[-50:]
        _gs["last_hold"]=(_gs.get("holds") or [None])[-1]
        _gs["last_publish"]={"at":_gs["updated"],"mode":_round_meta["mode"],"ok":ok_now,"total":len(active),"articles":len(arts),"sources_in_data":_pub_ns,"target":target}
        _ph=_gs.get("publish_history") or []
        _ph.append(_gs["last_publish"]); _gs["publish_history"]=_ph[-20:]
        json.dump(_gs,open(_gp,"w"),ensure_ascii=False,separators=(",",":"))
    except Exception as e: print("guard-status write failed:",e)
    if keep_prev and not _blocked_publish:
        print(f"GUARD: kept the previous dataset - this run has {ok_now}/{len(active)} ok sources, previous had {prev_ok}; wrote {target} instead of data/articles.json", flush=True)
    import os as _os2
    if not _os2.environ.get("SKIP_INDEX"):
        try:
            import build_search; build_search.build("data")
        except Exception as e: print("search index failed:",e)
        try:
            import embed_check; print("embed",embed_check.build("data"))
        except Exception as e: print("embed check failed:",e)
    ok=sum(s["ok"] for s in status.values()); print(f"sources ok {ok}/{len(active)}, articles {len(arts)}, new {new}")
    if _breaker["fired"]:
        skipped=sum(1 for s in status.values() if s.get("error")==SKIP_ERR)
        print(f"circuit breaker: {_breaker['count']} distinct hosts failing within a rolling {BREAKER_WINDOW}s (tripped at {_breaker['elapsed']:.0f}s) - fetching stopped, {skipped} feeds not fetched, {_breaker['retries_skipped']} retries skipped", flush=True)
        print("circuit breaker hosts: "+"; ".join(f"{x['host']} <- {x['err']}" for x in (_breaker.get('hosts') or [])), flush=True)
    if _breaker["pauses"]:
        print(f"circuit breaker pauses: {_breaker['pauses']} x {BREAKER_PAUSE}s (fetch budget extended by {_breaker['paused']:.0f}s)", flush=True)
    if _primary_hit["hit"]:
        _pb=sum(1 for s in status.values() if s.get("error")==SKIP_BUDGET)
        print(f"first attempts ran to the {FETCH_BUDGET}s ceiling: {_pb} feeds never asked, nothing left for retries (first attempts outrank retries - Main 2026-12-19 00:25Z)", flush=True)
    else:
        print(f"first attempts finished in {int(_first_attempts_s)}s with 0 feeds never asked; {int(max(0,FETCH_BUDGET-_first_attempts_s))}s left for retries", flush=True)
    if _retry_state["budget_hit"]:
        skippedb=sum(1 for s in status.values() if s.get("error")==SKIP_BUDGET)
        print(f"fetch budget hit at {FETCH_BUDGET}s: {_retry_state['used']} retries used, {skippedb} feeds not fetched, {_retry_state['skipped_budget']} retries skipped, first not attempted: "+(", ".join(_skipped_order) or "-"), flush=True)
    if _415["n"]:
        top=sorted(_415["hosts"].items(), key=lambda kv:-kv[1])[:6]
        print(f"415 storm: {_415['n']} feeds answered 415 this run, top hosts: "+", ".join(f"{h}({n})" for h,n in top), flush=True)
    if _retry_state["cap_hit"]:
        print(f"retry cap reached: {_retry_state['used']} retries used, {_retry_state['skipped_cap']} feeds went unretried", flush=True)
    for k,s in status.items():
        if not s["ok"]:
            _t=_fail_ts.get(k)
            print("FAIL",k,s["error"], ("t=%ss"%_t[0]) if _t else "t=?", flush=True)
    # HTTP wall timing (Main 2026-12-19 06:44Z): every source that answered 4xx/5xx, in the order it answered, with the second it answered
    _wall_t=sorted(((v[0],k,v[1]) for k,v in _fail_ts.items() if re.search(r"HTTP Error [45]\d\d", v[1])), key=lambda x:(x[0],x[1]))
    if _wall_t:
        _first=_wall_t[0][0]; _last=_wall_t[-1][0]
        print("fail timing: %d sources answered 4xx/5xx between t=%ss and t=%ss (spread %ss): "%(len(_wall_t),_first,_last,round(_last-_first,1))
              + ", ".join("%s@%ss"%(_sid,_t) for _t,_sid,_e in _wall_t[:60]), flush=True)
    for k,s in status.items():
        e=str(s.get("error") or "")
        if s["ok"]:
            QUAR.pop(k,None); continue
        if "ParseError" in e and not _network_flap:
            q=QUAR.get(k) or {"fails":0}
            q["fails"]=int(q.get("fails",0))+1
            if q["fails"]>=3:
                q["until"]=(datetime.now(timezone.utc)+timedelta(hours=24)).isoformat(); q["fails"]=0
                print(f"quarantine: {k} parked for 24h after 3 parse failures",flush=True)
            QUAR[k]=q
    try: json.dump(QUAR,open("data/quarantine.json","w"),ensure_ascii=False,separators=(",",":"))
    except Exception as e: print("quarantine write failed:",e)
    for k,s in status.items():
        if s.get("ok"): NETFAILS.pop(k,None)
        elif _net_only(s.get("error")): NETFAILS[k]=int(NETFAILS.get(k,0) or 0)+1
    try: json.dump(NETFAILS,open("data/net-fails.json","w"),ensure_ascii=False,separators=(",",":"))
    except Exception as e: print("net-fails write failed:",e)
    if _network_flap and _pn:
        print(f"quarantine: {_pn} parse failures not counted - network flap ({_flap_reason})",flush=True)
    _skipped=[k for k,s in status.items() if s.get("error")==SKIP_BUDGET]
    try: json.dump(_skipped,open("data/budget_skipped.json","w"),ensure_ascii=False,separators=(",",":"))
    except Exception as e: print("budget-skip write failed:",e)
    if _skipped: print(f"budget skipped {len(_skipped)} feeds; they go first next round",flush=True)
    if keep_prev and not _blocked_publish:
        print(f"GUARD compare: data/articles.json keeps {prev_ok} ok sources, {target} holds {ok_now} ok sources", flush=True)
    if ok==0 and not _breaker["fired"]: sys.exit(1)   # a tripped breaker still commits what it has; a silent zero does not
if __name__=="__main__": main()

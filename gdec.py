import re,json,base64,urllib.request,urllib.parse,urllib.error
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
def b64(url):
    try:
        gid=urllib.parse.urlparse(url).path.rstrip("/").split("/")[-1]
        raw=base64.urlsafe_b64decode(gid+"="*(-len(gid)%4))
        if raw.startswith(b"\x08\x13\x22"):
            s=raw[3:].decode("latin1")
            if s.startswith("AU_yqL"): return None
            m=re.search(r"https?://[\x21-\x7e]+",s)
            return m.group(0) if m else None
    except Exception: pass
def decode(url):
    u=b64(url)
    if u: return u
    gid=urllib.parse.urlparse(url).path.rstrip("/").split("/")[-1]
    try:
        for base in ("https://news.google.com/articles/","https://news.google.com/rss/articles/"):
            req=urllib.request.Request(base+gid,headers={"User-Agent":UA})
            h=urllib.request.urlopen(req,timeout=15).read().decode("utf-8","ignore")
            sg=re.search(r'data-n-a-sg="([^"]+)"',h); ts=re.search(r'data-n-a-ts="([^"]+)"',h)
            if sg and ts: break
        else: return None
        inner=json.dumps(["garturlreq",[["X","X",["X","X"],None,None,1,1,"US:en",None,1,None,None,None,None,None,0,1],"X","X",1,[1,1,1],1,1,None,0,0,None,0],gid,int(ts.group(1)),sg.group(1)],separators=(",",":"))
        body="f.req="+urllib.parse.quote(json.dumps([[["Fbv4je",inner,None,"generic"]]],separators=(",",":")))
        req=urllib.request.Request("https://news.google.com/_/DotsSplashUi/data/batchexecute",data=body.encode(),
          headers={"User-Agent":UA,"Content-Type":"application/x-www-form-urlencoded;charset=UTF-8"})
        r=urllib.request.urlopen(req,timeout=15).read().decode("utf-8","ignore")
        m=re.search(r'garturlres\\",\\"(https?://[^"\\]+)',r)
        return m.group(1) if m else None
    except urllib.error.HTTPError as e:
        if e.code==429: raise RuntimeError('429')
        return None
    except Exception as e: return None
if __name__=="__main__":
    import sys
    d=json.load(open("/downloads/news/data/articles.json"))["articles"]
    g=[a for a in d if "news.google.com" in a["url"]][:8]
    for a in g: print(a["url"][-20:],"->",decode(a["url"]))

"""Builds data/search.json: an inverted keyword index over title + summary + full text of every article in data/articles.json.
Run at the end of each refresh so ids and index stay consistent. Free, static, no AI."""
import json, re, unicodedata, os, sys
AMAP = str.maketrans({"أ":"ا","إ":"ا","آ":"ا","ٱ":"ا","ى":"ي","ة":"ه","ؤ":"و","ئ":"ي","٠":"0","١":"1","٢":"2","٣":"3","٤":"4","٥":"5","٦":"6","٧":"7","٨":"8","٩":"9"})
WORD = re.compile(r"[^\W_]+", re.U)
def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if not unicodedata.category(c).startswith("M"))
    return s.replace("ـ", "").translate(AMAP)
def build(data_dir="data"):
    arts = json.load(open(os.path.join(data_dir, "articles.json")))["articles"]
    ids = [a["id"] for a in arts]; post = {}
    for i, a in enumerate(arts):
        txt = a.get("title", "") + " " + a.get("summary", "")
        bp = os.path.join(".cache", "b", a["id"] + ".json")
        if a.get("body") and os.path.exists(bp):
            try: txt += " " + " ".join(json.load(open(bp)).get("p", []))
            except Exception: pass
        for w in set(WORD.findall(norm(txt))):
            if 2 <= len(w) <= 24: post.setdefault(w, []).append(i)
    n = len(ids); cut = int(n * 0.5)
    w = {k: v for k, v in post.items() if len(v) <= cut}
    json.dump({"ids": ids, "w": w}, open(os.path.join(data_dir, "search.json"), "w"), ensure_ascii=False, separators=(",", ":"))
    return len(ids), len(w)
if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else "data"))

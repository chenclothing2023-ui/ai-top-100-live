"""Tìm tài liệu đối chiếu ở những nguồn mở cho phép máy đọc: Wikipedia, arXiv, OpenAlex, Hacker News, GDELT và trang tin chính thức của các hãng AI."""
import re
import xml.etree.ElementTree as X
from datetime import datetime

from .net import Lost, Refused
from .ranking import words

WIKI = "https://en.wikipedia.org/w/api.php"
ARXIV = "https://export.arxiv.org/api/query"
OPENALEX = "https://api.openalex.org/works"
HN = "https://hn.algolia.com/api/v1/search"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
ATOM = "{http://www.w3.org/2005/Atom}"


def plain(s): return re.sub(r"\s+", " ", re.sub(r"&[a-z#0-9]+;", " ", re.sub(r"<[^>]+>", " ", s or ""))).strip()


class Facts:
    def __init__(self, net, store, feeds, now, log): self.net, self.store, self.feeds, self.now, self.log, self.down, self.last = net, store, feeds, now, log, set(), {}
    GAP = {"GDELT": 5.5, "arXiv": 3.1, "Wikipedia": 1.0} # các nguồn này xin mỗi lượt hỏi cách nhau vài giây

    def _get(self, name, url, params=None, as_json=True, hours=24 * 7):
        """Mỗi câu hỏi giống nhau chỉ gọi mạng một lần trong hours giờ. Nguồn nào hỏng thì bỏ qua nguồn ấy trong lượt này."""
        import json
        if name in self.down: return None
        k = name + "|" + url + json.dumps(params or {}, sort_keys=True); old = self.store.cached(k)
        if old and (self.now - datetime.fromisoformat(old["at"])).total_seconds() < hours * 3600: return json.loads(old["body"]) if as_json else old["body"]
        wait = self.GAP.get(name, 0) - (self.net.clock() - self.last.get(name, -1e9))
        if wait > 0: self.net.sleep(wait)
        self.last[name] = self.net.clock()
        try: _, _, t = self.net.call(url, params, timeout=20)
        except (Lost, Refused) as e: self.down.add(name); self.log(f"Nguồn {name} không trả lời: {e}"); return json.loads(old["body"]) if old and as_json else old["body"] if old else None
        try: out = json.loads(t) if as_json else t
        except ValueError: return None
        self.store.keep(k, "", t, self.now); return out

    def wikipedia(self, q):
        b = self._get("Wikipedia", WIKI, dict(action="query", format="json", generator="search", gsrsearch=q, gsrlimit=3, prop="extracts|info", exintro=0, explaintext=1, exchars=1800, exlimit=3, inprop="url")) or {}
        return [doc("Wikipedia", p.get("title", ""), p.get("fullurl", ""), p.get("extract", "")) for p in (b.get("query") or {}).get("pages", {}).values()]

    def arxiv(self, q):
        t = self._get("arXiv", ARXIV, dict(search_query=" AND ".join("all:" + w for w in list(dict.fromkeys(re.findall(r"[A-Za-z0-9\-]{3,}", q)))[:5]), max_results=3, sortBy="relevance"), as_json=False)
        try: root = X.fromstring(t) if t else None
        except X.ParseError: return []
        return [doc("arXiv", plain(e.findtext(ATOM + "title")), (e.findtext(ATOM + "id") or "").replace("http://", "https://"), plain(e.findtext(ATOM + "summary")), (e.findtext(ATOM + "published") or "")[:10]) for e in root.findall(ATOM + "entry")] if root is not None else []

    def openalex(self, q):
        b = self._get("OpenAlex", OPENALEX, {"search": q, "per-page": 3, "select": "id,doi,title,publication_date,abstract_inverted_index"}) or {}
        def abstract(ix): return " ".join(w for _, w in sorted((i, w) for w, at in (ix or {}).items() for i in at))
        return [doc("OpenAlex", w.get("title") or "", w.get("doi") or w.get("id") or "", abstract(w.get("abstract_inverted_index")), w.get("publication_date") or "") for w in b.get("results", [])]

    def hackernews(self, q):
        b = self._get("Hacker News", HN, dict(query=q, tags="story", hitsPerPage=4), hours=24) or {}
        return [doc("Hacker News", h.get("title") or "", h.get("url") or "", "", (h.get("created_at") or "")[:10]) for h in b.get("hits", []) if h.get("url") and not re.match(r"(Show|Ask|Launch|Tell) HN", h.get("title") or "")]

    def gdelt(self, q):
        b = self._get("GDELT", GDELT, dict(query=" ".join(re.findall(r"[A-Za-z0-9.\-]{2,}", q)[:6]) + " sourcelang:english", mode="ArtList", format="json", maxrecords=5, timespan="3m", sort="HybridRel"), hours=24) or {}
        return [doc(a.get("domain", "Báo chí"), a.get("title", ""), a.get("url", ""), "", (a.get("seendate") or "")[:8]) for a in b.get("articles", [])]

    def official(self, q):
        """Trang tin chính thức của các hãng AI (RSS hoặc Atom)."""
        want, out = words(q), []
        for name, url in self.feeds.items():
            t = self._get(name, url, as_json=False, hours=3)
            try: root = X.fromstring(t) if t else None
            except X.ParseError: root = None
            if root is None: continue
            for e in list(root.iter("item")) + list(root.iter(ATOM + "entry")):
                g = lambda n: plain(e.findtext(n) or e.findtext(ATOM + n) or ""); title, body = g("title"), g("description") or g("summary") or g("content")
                link = g("link") or next((l.get("href", "") for l in e.iter(ATOM + "link")), ""); hit = len(want & words(title + " " + body[:600]))
                if hit >= max(2, .4 * len(want)): out.append((hit, doc(name, title, link, body, (g("pubDate") or g("updated"))[:16])))
        return [d for _, d in sorted(out, key=lambda x: -x[0])[:3]]

    def repos(self, names):
        """README của từng repo trên GitHub. Repo không có thật thì README không tồn tại, nên bị bỏ qua thay vì được nhắc tới như thật."""
        out = []
        for name in names:
            t = self.readme(name)
            if t: t = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)|!\[[^\]]*\]\([^)]*\)|<!--.*?-->", " ", t, flags=re.S); t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t); out.append(doc("GitHub", name, "https://github.com/" + name, re.sub(r"[#*`>|]+|-{3,}", " ", t)))
        return out

    def readme(self, name):
        if "GitHub" in self.down: return ""
        k = "GitHub|" + name.lower(); old = self.store.cached(k)
        if old and (self.now - datetime.fromisoformat(old["at"])).total_seconds() < 24 * 7 * 3600: return old["body"]
        for f in ("README.md", "readme.md"):
            try: _, _, t = self.net.call(f"https://raw.githubusercontent.com/{name}/HEAD/{f}", timeout=20); self.store.keep(k, "", t[:20000], self.now); return t[:20000]
            except Refused as e:
                if e.code != 404: self.down.add("GitHub"); self.log(f"Nguồn GitHub không trả lời: {e}"); return old["body"] if old else ""
            except Lost as e: self.down.add("GitHub"); self.log(f"Nguồn GitHub không trả lời: {e}"); return old["body"] if old else ""
        self.store.keep(k, "", "", self.now); return ""

    def collect(self, claims, most=14):
        """Gom tài liệu cho các ý cần đối chiếu, bỏ trùng, xếp theo mức hợp. Trả về danh sách đánh số từ 1."""
        found = {}
        for c in claims:
            q = c.get("query") or c["claim"]; want = words(q + " " + c["claim"])
            for src in (self.official, self.wikipedia, self.hackernews, self.gdelt) + ((self.arxiv, self.openalex) if c["type"] in ("benchmark", "research") else ()):
                for d in src(q):
                    hit = fit(want, d)
                    if d["url"].startswith("http") and hit >= .35: found[d["url"]] = max(found.get(d["url"], (0, d)), (hit, d), key=lambda x: x[0])
        docs = [d for _, d in sorted(found.values(), key=lambda x: -x[0])[:most]]
        return [{**d, "n": i + 1} for i, d in enumerate(docs)]


def fit(want, d):
    """Tài liệu hợp với ý cần đối chiếu tới đâu: tiêu đề nặng hơn phần chữ, bài dài không được lợi chỉ vì nhiều chữ."""
    t, b = words(d["title"]), words(d["text"]); return (len(want & t) / max(4, len(t)) + len(want & t) / max(1, len(want)) + .5 * len(want & b) / max(1, len(want))) if want else 0


def doc(source, title, url, text, date=""): return {"source": source, "title": title.strip()[:200], "url": url, "text": plain(text)[:1800], "date": date}


def quoted(quote, d):
    """Câu trích có thật trong tài liệu hay không. AI hay nhớ nhầm, nên trích dẫn nào không tìm thấy nguyên văn thì không tính."""
    n = lambda s: " ".join(re.findall(r"[a-z0-9]+", s.lower())); q = n(quote)
    return len(q.split()) >= 4 and q in n(d["title"] + " " + d["text"])

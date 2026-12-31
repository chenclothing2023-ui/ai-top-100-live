"""Tìm tài liệu đối chiếu ở những nguồn mở cho phép máy đọc: Wikipedia, arXiv, OpenAlex, Hacker News, GDELT và trang tin và tài liệu chính thức của các hãng AI."""
import math
import re
import urllib.robotparser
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


def plain(s, keep=False):
    s = re.sub(r"&[a-z#0-9]+;", " ", re.sub(r"<[^>]+>", " ", s or "")); return re.sub(r"[ \t]+", " ", s) if keep else re.sub(r"\s+", " ", s).strip()
def stems(s): return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words(s)} - COMMON
COMMON = set("the and are for with that this from you your can use using how what when which into has have was were not but its will more than all one get our out about them they their there also each any own may new docs guide overview claude.com http https www com html".split())
def passages(t, size=380):
    """Cắt trang thành các đoạn liền ý, mỗi đoạn dưới khoảng 400 chữ cái, để chỉ đưa cho AI đúng chỗ cần đọc."""
    out = []
    for p in re.split(r"\n\s*\n", t):
        p = re.sub(r"\s+", " ", re.sub(r"^[#> \-]+", "", p)).strip()
        while len(p) > size + 60: cut = max(p.rfind(". ", 80, size) + 1, 0) or p.rfind(" ", 80, size); cut = cut if cut > 0 else size; out.append(p[:cut].strip()); p = p[cut:].strip()
        if len(p) > 40: out.append(p)
    return out


class Facts:
    def __init__(self, net, store, feeds, now, log, manuals=None): self.net, self.store, self.feeds, self.now, self.log, self.down, self.last, self.manuals, self.index = net, store, feeds, now, log, set(), {}, manuals or {}, None
    GAP = {"GDELT": 5.5, "arXiv": 3.1, "Wikipedia": 1.0, "Tài liệu": .5} # các nguồn này xin mỗi lượt hỏi cách nhau vài giây

    def _get(self, name, url, params=None, as_json=True, hours=24 * 7, group=None, most=None):
        """Mỗi câu hỏi giống nhau chỉ gọi mạng một lần trong hours giờ. Nguồn nào hỏng thì bỏ qua nguồn ấy trong lượt này."""
        import json
        group = group or name
        if name in self.down: return None
        k = name + "|" + url + json.dumps(params or {}, sort_keys=True); old = self.store.cached(k)
        if old and (self.now - datetime.fromisoformat(old["at"])).total_seconds() < hours * 3600: return json.loads(old["body"]) if as_json else old["body"]
        for turn in (1, 2):
            wait = self.GAP.get(group, 0) * turn - (self.net.clock() - self.last.get(group, -1e9))
            if wait > 0: self.net.sleep(wait)
            self.last[group] = self.net.clock()
            try: _, _, t = self.net.call(url, params, timeout=20); break
            except (Lost, Refused) as e:
                if turn == 1 and getattr(e, "code", 0) == 429 and group in self.GAP: continue # máy khác dùng chung địa chỉ vừa hỏi: chờ thêm rồi thử lại một lần
                if group != name and getattr(e, "code", 0) in (404, 410): self.store.keep(k, "", "", self.now); return None # một trang không còn thì các trang khác vẫn dùng được
                self.down.add(name); self.log(f"Nguồn {name} không trả lời: {e}"); return json.loads(old["body"]) if old and as_json else old["body"] if old else None
        if most: t = t[:most]
        try: out = json.loads(t) if as_json else t
        except ValueError: return None
        self.store.keep(k, "", t, self.now); return out

    def wikipedia(self, q):
        ask = lambda s: self._get("Wikipedia", WIKI, dict(action="query", format="json", generator="search", gsrsearch=s, gsrlimit=3, prop="extracts|info", exintro=0, explaintext=1, exchars=1800, exlimit=3, inprop="url")) or {}
        b = ask(q); w = re.findall(r"[A-Za-z0-9.\-]{3,}", q)
        if not b.get("query") and len(w) > 2: b = ask(" OR ".join(w[:6])) # Wikipedia đòi có đủ mọi từ; không ra gì thì nới, bài lạc đề sẽ bị loại ở bước xếp hạng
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

    def allowed(self, url):
        """Trang cấm máy đọc trong robots.txt thì không đọc. Không hỏi được robots.txt cũng coi như cấm."""
        host = "/".join(url.split("/")[:3]); k = "robots|" + host; old = self.store.cached(k)
        if not old or (self.now - datetime.fromisoformat(old["at"])).total_seconds() > 24 * 7 * 3600:
            try: _, _, t = self.net.call(host + "/robots.txt", timeout=15)
            except Refused as e: t = "" if e.code in (404, 410) else "User-agent: *\nDisallow: /"
            except Lost: return False
            self.store.keep(k, "", t[:50_000], self.now)
        else: t = old["body"]
        r = urllib.robotparser.RobotFileParser(); r.parse(t.splitlines()); return r.can_fetch(self.net.AGENT, url)

    def shelf(self):
        """Mục lục các bộ tài liệu chính thức: tệp llms.txt (viết ra cho máy đọc) hoặc sitemap.xml. Chỉ giữ liên kết cùng máy chủ với mục lục."""
        if self.index is None:
            self.index = []
            for name, url in self.manuals.items():
                host = "/".join(url.split("/")[:3]) + "/"
                if not self.allowed(url): self.log(f"Nguồn {name} không cho máy đọc hoặc không trả lời, bỏ qua"); self.down.add(name); continue
                t = self._get(name, url, as_json=False, hours=24 * 3, most=1_500_000) or ""; new = {}
                for u in re.findall(r"<loc>\s*(https://[^<\s]+)", t): new[u] = (re.sub(r"[-_]+", " ", u.rstrip("/").rsplit("/", 1)[-1]), "") if u.count("/") > 3 else None
                for a, u, b in re.findall(r"\[([^\]\n]+)\]\((https://[^)\s]+)\)[ :\-–]*([^\n]*)", t): new[u] = (a, b[:300])
                self.index += [(name, u, x[0], stems(x[0]), stems(x[1])) for u, x in new.items() if x and u.startswith(host)]
            n = len(self.index); c = {}
            for *_, a, b in self.index:
                for w in a | b: c[w] = c.get(w, 0) + 1
            self.rare = lambda w: math.log(1 + n / c[w]) if w in c else 0.0
        return self.index

    def manual(self, q, claim=""):
        """Tài liệu chính thức nói gì: chọn tối đa ba trang hợp nhất theo mục lục, rồi lấy đúng những đoạn liên quan."""
        want, out, seen = stems(q + " " + claim), [], set(); pages = self.shelf(); total = sum(self.rare(w) for w in want) if pages else 0; near = [x for x in pages if want & x[3]]
        for _ in range(3): # trang sau được ưu tiên khi nói về phần mà trang trước chưa nói
            rate = lambda x: sum(self.rare(w) * (1 if w in x[3] else .5) * (.3 if w in seen else 1) for w in want & (x[3] | x[4])) - .15 * len(x[3] - want)
            near = [x for x in near if x[0] not in self.down]; top = max(near, key=rate, default=None)
            if not top or rate(top) < .1 * total: break
            near.remove(top); name, u, title, a, _ = top; seen |= want & a
            if not self.allowed(u): continue
            t = self._get(name, u, as_json=False, group="Tài liệu", most=300_000)
            if not t: continue
            if re.search(r"<(html|body)\b", t[:3000], re.I): t = plain(re.sub(r"<(script|style|nav|header|footer|svg)\b.*?</\1>", " ", re.sub(r"</(p|li|h\d|div)>", "\n\n", t, flags=re.S | re.I), flags=re.S | re.I), keep=True)
            else: t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"[*`|]+|<[^>\n]+>", " ", re.sub(r"\A---\n.*?\n---\n|```.*?```", "", t, flags=re.S)))
            parts = passages(t); best = sorted(sorted(range(len(parts)), key=lambda i: -sum(self.rare(w) or 1 for w in want & stems(parts[i])))[:3]); out.append(doc(name, title, re.sub(r"\.md(\.txt)?$", "", u), " … ".join(parts[i] for i in best)))
        return out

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
            for d in self.manual(q, c["claim"]): found[d["url"]] = max(found.get(d["url"], (0, d)), (max(fit(want, d), .5), d), key=lambda x: x[0])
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
    """
    Phần câu trích có thật trong tài liệu, hoặc chuỗi rỗng. AI hay nhớ nhầm, nên trích dẫn nào không tìm thấy nguyên văn thì không tính.
    AI chép lệch một hai chữ ở đầu hay cuối thì chỉ giữ lại đoạn đúng nguyên văn, và đoạn ấy phải chiếm phần lớn câu trích.
    """
    n = lambda s: " ".join(re.findall(r"[a-z0-9]+", s.lower())); text = " " + n(d["title"] + " " + d["text"]) + " "; q = quote.split(); real = lambda a, b: len(n(" ".join(q[a:b])).split()) >= 4 and " " + n(" ".join(q[a:b])) + " " in text
    if real(0, len(q)): return quote.strip()
    for size in range(len(q) - 1, max(7, math.ceil(.6 * len(q))) - 1, -1):
        for a in range(len(q) - size + 1):
            if real(a, a + size): return " ".join(q[a:a + size])
    return ""

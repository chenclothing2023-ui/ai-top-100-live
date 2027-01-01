"""Tìm video bằng cổng dữ liệu chính thức của YouTube (YouTube Data API v3). Không quét trang web, không lấy phụ đề lậu."""
import json
import re
from datetime import timedelta

from .net import Lost, Refused

API = "https://youtube.googleapis.com/youtube/v3/"


class NoQuota(Exception): pass


def seconds(s):
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", s or "")
    return sum(int(x or 0) * k for x, k in zip(m.groups(), (86400, 3600, 60, 1))) if m else 0


def number(x): return int(x) if str(x or "").isdigit() else None


class YouTube:
    def __init__(self, net, store, key, day, budget=8000, searches=48, api=API):
        self.net, self.store, self.key, self.day, self.budget, self.searches, self.api = net, store, key, day, budget, searches, api

    def ask(self, what, cost, now, tag=True, **p):
        """Hỏi có kèm dấu lần trước (ETag): chưa có gì mới thì máy chủ trả lời rỗng, dùng lại bản đã lưu."""
        if self.store.used(self.day, "yt") + cost > self.budget: raise NoQuota("đã dùng hết hạn mức YouTube tự đặt cho hôm nay")
        if what == "search" and self.store.used(self.day, "yt_search") >= self.searches: raise NoQuota("đã hết lượt tìm của hôm nay")
        k = what + "?" + json.dumps(p, sort_keys=True); old = self.store.cached(k) if tag else None
        self.store.use(self.day, "yt", cost)
        if what == "search": self.store.use(self.day, "yt_search")
        try: code, h, b = self.net.json(self.api + what, p, headers={"X-Goog-Api-Key": self.key, **({"If-None-Match": old["tag"]} if old and old["tag"] else {})})
        except Refused as e:
            if "quota" in e.body.lower() and e.code in (403, 429): self.store.use(self.day, "yt", self.budget); raise NoQuota("YouTube báo đã hết hạn mức trong ngày") from None
            raise
        if code == 304 and old: return json.loads(old["body"])
        if tag: self.store.keep(k, b.get("etag", ""), json.dumps(b), now)
        return b

    def uploads(self, channel_id, now, n=15):
        """Video mới đăng của một kênh, 1 đơn vị hạn mức."""
        try: b = self.ask("playlistItems", 1, now, part="contentDetails", playlistId="UU" + channel_id[2:], maxResults=n)
        except Refused as e:
            if e.code == 404: return []
            raise
        return [(i["contentDetails"]["videoId"], i["contentDetails"].get("videoPublishedAt", "")) for i in b.get("items", [])]

    def search(self, q, now, days=None, length=None):
        p = dict(part="id", type="video", q=q, maxResults=50, order="relevance", relevanceLanguage="en", safeSearch="moderate", videoEmbeddable="true")
        if length: p["videoDuration"] = length
        if days: p["publishedAfter"] = (now - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00Z")
        return [i["id"]["videoId"] for i in self.ask("search", 100, now, **p).get("items", []) if "videoId" in i.get("id", {})]

    def details(self, ids, now):
        """Thông tin video, 50 video một đơn vị. Video bị xoá hay chuyển riêng tư thì không có trong câu trả lời."""
        out = {}
        for k in range(0, len(ids), 50):
            b = self.ask("videos", 1, now, tag=False, part="snippet,contentDetails,status,statistics,liveStreamingDetails", id=",".join(ids[k:k + 50]))
            for i in b.get("items", []):
                s, st, n, on = i["snippet"], i.get("status", {}), i.get("statistics", {}), i.get("liveStreamingDetails", {}); th = s.get("thumbnails", {})
                out[i["id"]] = {"id": i["id"], "title": s.get("title", ""), "channel": s.get("channelTitle", ""), "channel_id": s.get("channelId", ""), "published": s.get("publishedAt", ""),
                    "seconds": seconds(i.get("contentDetails", {}).get("duration")), "lang": (s.get("defaultAudioLanguage") or s.get("defaultLanguage") or "").split("-")[0].lower(), "descr": s.get("description", "")[:3000],
                    "thumb": (th.get("medium") or th.get("high") or th.get("default") or {}).get("url", ""), "live": s.get("liveBroadcastContent", "none") != "none",
                    "views": number(n.get("viewCount")), "comments": number(n.get("commentCount")), "likes": number(n.get("likeCount")), "dislikes": number(n.get("dislikeCount")), "watching": number(on.get("concurrentViewers")),
                    "ok": st.get("privacyStatus", "public") == "public" and st.get("embeddable", True) and st.get("uploadStatus", "processed") in ("processed", "uploaded")}
        return out


def asks(cfg):
    """Hai danh sách câu tìm: những người nổi bật nhất và bốn công ty, rồi tới những người còn lại."""
    stars = cfg["stars"]; rest = [n for l in cfg["people"].values() for n in l if n not in stars]
    return [f'"{n}" interview' for n in stars] + cfg["queries"], [f'"{n}" interview AI' for n in rest]


def turn(c, cfg):
    """Câu tìm thứ c: cứ ba câu thì hai câu cho nhóm đầu. Mỗi câu luân phiên: một vòng tìm buổi dài trong cả năm, một vòng tìm buổi mới trong 30 ngày. Trả về (câu, số ngày, độ dài)."""
    first, rest = asks(cfg); l, j = (rest, c // 3) if c % 3 == 2 and rest else (first, c - c // 3)
    return l[j % len(l)], *((cfg["max_age_days"], "long") if (j // len(l) + j % len(l)) % 2 == 0 else (30, None))


def find(yt, cfg, now, log, short=False):
    """Một lượt tìm: mọi kênh trong danh sách, thêm vài câu tìm theo tên người, xoay vòng. short: bảng còn thiếu video thì tìm nhiều hơn. Trả về {mã: nguồn}. Lỗi ở một nguồn không làm hỏng cả lượt."""
    got = {}; fails = 0
    for name, cid in cfg["channels"].items():
        try:
            for i, at in yt.uploads(cid, now):
                if at and at >= (now - timedelta(days=cfg["max_age_days"])).isoformat()[:10]: got.setdefault(i, "kênh " + name)
        except NoQuota as e: log(str(e)); return got
        except (Refused, Lost) as e:
            fails += 1; log(f"Kênh {name}: {e}")
            if fails >= 5 and not got: raise Lost("không gọi được YouTube Data API: " + str(e))
    at = yt.store.note("câu tìm") or 0
    for _ in range(cfg["searches_when_short"] if short else cfg["searches_per_run"]):
        q, days, length = turn(at, cfg)
        try:
            for i in yt.search(q, now, days=days, length=length): got.setdefault(i, "tìm " + q)
        except NoQuota as e: log(str(e)); break
        except (Refused, Lost) as e: log(f"Tìm {q}: {e}")
        at += 1; yt.store.note("câu tìm", at)
    return got

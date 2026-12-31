"""Máy chủ giả cho kiểm thử: YouTube, Gemini và các nguồn đối chiếu. Không gọi mạng thật."""
import json
import re
from datetime import datetime, timedelta, timezone

from top100.net import Lost, Net, Refused

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
CFG = {"channels": {"Kênh A": "UC" + "a" * 22, "Kênh B": "UC" + "b" * 22}, "queries": ["ai agents", "agi", "paper"], "searches_per_run": 1, "max_age_days": 60, "min_seconds": 180, "max_seconds": 14400, "languages": ["en", "vi"], "triage_batches": 2,
       "interests": {"topics": ["agents", "coding", "models"], "companies": ["OpenAI"], "people": ["Sam Altman"]}, "feeds": {"OpenAI": "https://openai.com/news/rss.xml"},
       "limits": {"youtube_units_per_day": 8000, "youtube_searches_per_day": 48, "ai_calls_per_run": 200, "ai_calls_per_day": 5000, "video_minutes_per_run": 600, "video_minutes_per_day": 6000}}


def vid(n, title=None, seconds=600, age=2, channel="Kênh A", **k):
    i = f"vid{n:08d}"; return i, {"title": title or f"AI topic {n} explained", "seconds": seconds, "published": (NOW - timedelta(days=age)).strftime("%Y-%m-%dT%H:%M:%SZ"), "channel": channel, "descr": "about AI", "lang": "en", "privacy": "public", "embed": True, "live": "none", "score": 75, "points": None, **k}


class World(Net):
    """videos: {mã: thông tin}. Đặt down thành tập tên dịch vụ để giả lập mất mạng."""
    def __init__(self, videos): super().__init__(sleep=self._nap, tries=2); self.videos, self.down, self.log, self.naps, self.hook, self.docs, self.t = dict(videos), set(), [], [], None, True, 0.0
    def _nap(self, s): self.naps.append(s); self.t += s
    def clock(self): return self.t

    def call(self, url, params=None, body=None, headers=None, timeout=None, tries=None):
        p = params or {}; self.sent += 1; self.log.append((url, p, body, dict(headers or {})))
        if self.hook:
            out = self.hook(url, p, body, headers or {})
            if out is not None:
                if isinstance(out, Exception): raise out
                return out
        if "youtube/v3" in url:
            if "youtube" in self.down: raise Lost("mất mạng")
            return 200, {}, json.dumps(self.youtube(url.rsplit("/", 1)[1], p))
        if "generativelanguage" in url:
            if "gemini" in self.down: raise Lost("mất mạng")
            if url.endswith("/models"): return 200, {}, json.dumps({"models": [{"name": "models/" + m, "supportedGenerationMethods": ["generateContent"]} for m in ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.1-pro", "gemini-3.5-flash-lite-image")]})
            return 200, {}, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(self.gemini(url, body), ensure_ascii=False)}]}, "finishReason": "STOP"}], "usageMetadata": {"totalTokenCount": 1000}})
        if "facts" in self.down: raise Lost("mất mạng")
        if "openai.com" in url: return 200, {}, "<rss><channel>" + "".join(f"<item><title>Claim {i:08d} number confirmed</title><link>https://openai.com/{i}</link><description>We confirm that claim {i:08d} number one is right in every detail today.</description></item>" for i in range(130) if self.docs) + "</channel></rss>"
        if "raw.githubusercontent.com" in url:
            if "github" in self.down: raise Lost("mất mạng")
            name = "/".join(url.split("/")[3:5]); t = self.readmes.get(name)
            if t is None or not url.endswith("README.md"): raise Refused(404, "Not Found")
            return 200, {}, t
        return 200, {}, "{}"

    readmes = {}
    def youtube(self, what, p):
        if what == "playlistItems":
            ch = "Kênh A" if p["playlistId"].endswith("a" * 22) else "Kênh B"; return {"etag": "e", "items": [{"contentDetails": {"videoId": i, "videoPublishedAt": v["published"]}} for i, v in self.videos.items() if v["channel"] == ch]}
        if what == "search": return {"etag": "s", "items": [{"id": {"videoId": i}} for i, v in self.videos.items() if v["channel"] not in ("Kênh A", "Kênh B")]}
        def item(i, v): h, m, s = v["seconds"] // 3600, v["seconds"] % 3600 // 60, v["seconds"] % 60; return {"id": i, "snippet": {"title": v["title"], "channelTitle": v["channel"], "channelId": "UCx", "publishedAt": v["published"], "defaultAudioLanguage": v["lang"], "description": v["descr"], "liveBroadcastContent": v["live"], "thumbnails": {"medium": {"url": f"https://i.ytimg.com/vi/{i}/mqdefault.jpg"}}}, "contentDetails": {"duration": f"PT{h}H{m}M{s}S"}, "status": {"privacyStatus": v["privacy"], "embeddable": v["embed"], "uploadStatus": "processed"}, "statistics": {k: str(v[a]) for k, a in (("viewCount", "views"), ("commentCount", "comments")) if v.get(a) is not None}, **({"liveStreamingDetails": {"concurrentViewers": str(v["watching"])}} if v.get("watching") else {})}
        return {"items": [item(i, self.videos[i]) for i in p["id"].split(",") if i in self.videos and self.videos[i]["privacy"] == "public"]}

    def of(self, t, k, other): return (self.by_title(t) or {}).get(k, other)
    def by_title(self, t): return next((v | {"id": i} for i, v in self.videos.items() if v["title"] in t), None)
    def gemini(self, url, body):
        parts = body["contents"][0]["parts"]; text = parts[-1]["text"]; keys = set(body["generationConfig"]["responseJsonSchema"]["properties"])
        if "This is a first, quick score." in text: # chấm nhanh
            seen = [p["fileData"]["fileUri"][-11:] for p in parts if "fileData" in p]; self.clips = max(getattr(self, "clips", 0), len(seen)); out = []
            for n, t in re.findall(r"(?m)^Video (\d+): <<<(.*?)>>>", text): v = self.by_title(t); out.append({"n": int(n), "about_ai": "cooking" not in t, "shelf": v.get("shelf", "slow"), "format": v.get("format", "lecture"), "topics": ["agents"], "companies": ["OpenAI"], "people": [], "criteria": {k: v.get("glance", 60) for k in "AKINUETO"}, "headline": "Có vẻ đáng xem vì chủ đề rõ ràng"})
            return {"videos": out}
        if "fileData" in parts[0]:
            i = parts[0]["fileData"]["fileUri"][-11:]; v = self.videos[i]; pts = v["points"] or [f"Point {k} of {i}: mechanism alpha{i} beta{k}{i} gamma{k}{i}" for k in range(8)]
            return {"lang": "en", "format": v.get("format", "lecture"), "shelf": v.get("shelf", "slow"), "topics": v.get("topics", ["agents"]), "companies": ["OpenAI"], "people": ["Sam Altman"], "guests": v.get("guests", []), "repos": v.get("repos", []), "points": [{"t": 5, "text": x} for x in pts],
                "claims": [{"t": 9, "claim": f"Claim {i[3:]} number {k} is right", "type": v.get("type", "fact"), "cited": v.get("cited", True), "weight": 5 - k, "query": f"claim {i[3:]} number"} for k in ("one",) for k in (1, 2)], "ads_seconds": 0, "speech": v.get("speech", True)}
        if "videos" in keys: return {"videos": [{"n": int(n), "about_ai": "cooking" not in t, "k": 70, "i": 60, "u": self.of(t, "u", 60), "hype": 10, "topics": ["agents"], "format": self.of(t, "format", "lecture"), "guest": (self.of(t, "guests", []) + [""])[0], "why": "có vẻ đáng xem"} for n, t in re.findall(r"(?m)^(\d+)\. <<<(.*?)>>>", text)]}
        if "results" in keys:
            idx = re.search(r"Claim (\d{8}) number", text)[1]; v = self.videos["vid" + idx]; docs = re.findall(r"(?m)^\[(\d+)\] .*?<<<(.*?)>>>", text); mode = v.get("facts", "supported"); n = next((int(a) for a, t in docs if idx in t), 0)
            return {"results": [{"n": k, "verdict": mode, "material": mode == "contradicted", "doc": n, "quote": f"We confirm that claim {idx} number one is right" if not v.get("lie") else "words that are not there at all", "note": "có nguồn"} for k in (1, 2)]}
        if "wrong" in keys: return {"wrong": True, "why": "sai thật"}
        if "pairs" in keys: return {"pairs": [{"n": int(n), "verdict": "different", "why": "khác đề tài"} for n in re.findall(r"(?m)^Video ([1-9]):", text)]}
        if "criteria" in keys:
            v = self.by_title(text) or next(v | {"id": i} for i, v in self.videos.items() if i in text); blind = "Channel:" not in text; s = v["score"]; s = s[1 if blind else 0] if isinstance(s, (tuple, list)) and len(s) == 2 else s[self.turn(v["id"])] if isinstance(s, (tuple, list)) else s
            return {"criteria": {k: {"score": s, "why": "lý do " + k} for k in "AKINUETO"}, "defects": v.get("defects", []), "headline": "Đáng xem vì có số liệu rõ ràng", "summary": "Tóm tắt nội dung chính của video này bằng tiếng Việt.", "learn": ["Điều một"], "watch": ["Hay"], "skip": ["Dài"], "against": "Có thể sai."}
        raise AssertionError(keys)
    def turn(self, i): self.turns = getattr(self, "turns", {}); self.turns[i] = self.turns.get(i, -1) + 1; return self.turns[i]

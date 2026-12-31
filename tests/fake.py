"""Máy chủ giả cho kiểm thử: YouTube, Gemini và GitHub. Không gọi mạng thật."""
import json
import random
import re
from datetime import datetime, timedelta, timezone

from top100.net import Lost, Net, Refused

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
CFG = {"channels": {"Kênh A": "UC" + "a" * 22, "Kênh B": "UC" + "b" * 22}, "queries": ["ai agents", "agi", "paper"], "searches_per_run": 1, "max_age_days": 60, "min_seconds": 180, "max_seconds": 14400, "languages": ["en", "vi"], "triage_batches": 2,
       "interests": {"topics": ["agents", "coding", "models"], "companies": ["OpenAI"], "people": ["Sam Altman"]},
       "limits": {"youtube_units_per_day": 8000, "youtube_searches_per_day": 48, "ai_calls_per_day": 5000, "video_minutes_per_day": 6000}}


def vid(n, title=None, seconds=600, age=2, channel="Kênh A", **k):
    i = f"vid{n:08d}"; return i, {"title": title or f"AI topic {n} explained", "seconds": seconds, "published": (NOW - timedelta(days=age)).strftime("%Y-%m-%dT%H:%M:%SZ"), "channel": channel, "descr": "about AI", "lang": "en", "privacy": "public", "embed": True, "live": "none", "score": 75, "points": None, **k}


class World(Net):
    """videos: {mã: thông tin}. Đặt down thành tập tên dịch vụ để giả lập mất mạng."""
    def __init__(self, videos): super().__init__(sleep=self._nap, tries=2); self.videos, self.down, self.log, self.naps, self.hook, self.t = dict(videos), set(), [], [], None, 0.0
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
            return 200, {}, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(self.gemini(url, body), ensure_ascii=False)}]}, "finishReason": "STOP"}], "usageMetadata": {"totalTokenCount": 1000, "promptTokenCount": 900, "candidatesTokenCount": 100}})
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
        def item(i, v): h, m, s = v["seconds"] // 3600, v["seconds"] % 3600 // 60, v["seconds"] % 60; return {"id": i, "snippet": {"title": v["title"], "channelTitle": v["channel"], "channelId": "UCx", "publishedAt": v["published"], "defaultAudioLanguage": v["lang"], "description": v["descr"], "liveBroadcastContent": v["live"], "thumbnails": {"medium": {"url": f"https://i.ytimg.com/vi/{i}/mqdefault.jpg"}}}, "contentDetails": {"duration": f"PT{h}H{m}M{s}S"}, "status": {"privacyStatus": v["privacy"], "embeddable": v["embed"], "uploadStatus": "processed"}, "statistics": {k: str(v[a]) for k, a in (("viewCount", "views"), ("commentCount", "comments"), ("likeCount", "likes"), ("dislikeCount", "dislikes")) if v.get(a) is not None}, **({"liveStreamingDetails": {"concurrentViewers": str(v["watching"])}} if v.get("watching") else {})}
        return {"items": [item(i, self.videos[i]) for i in p["id"].split(",") if i in self.videos and self.videos[i]["privacy"] == "public"]}

    def of(self, t, k, other): return (self.by_title(t) or {}).get(k, other)
    def by_title(self, t): return next((v | {"id": i} for i, v in self.videos.items() if v["title"] in t), None)
    def gemini(self, url, body):
        parts = body["contents"][0]["parts"]; text = parts[-1]["text"]; keys = set(body["generationConfig"]["responseJsonSchema"]["properties"])
        if "You score YouTube videos" in text: # một lượt chấm
            clips = [(p["fileData"]["fileUri"][-11:], p["videoMetadata"]["startOffset"]) for p in parts if "fileData" in p]; self.clips = max(getattr(self, "clips", 0), len(clips)); self.lots = getattr(self, "lots", []) + [[i for i, _ in clips]]; out = []; model = url.split("models/")[1].split(":")[0]
            for n, t in re.findall(r"(?m)^Video (\d+): <<<(.*?)>>>", text):
                v = self.by_title(t); k = self.turn(v["id"]); s = v["score"]; s = s[min(k, len(s) - 1)] if isinstance(s, (tuple, list)) else s; s = max(0, min(100, s + self.habit.get(model, 0)))
                self.seen = getattr(self, "seen", {}); self.seen.setdefault(v["id"], []).append((model, dict(clips).get(v["id"])))
                kind = {"about_ai": "gardening" not in t, "shelf": v.get("shelf", "slow"), "format": v.get("format", "lecture"), "topics": v.get("topics", ["agents"]), "companies": ["OpenAI"], "people": ["Sam Altman"]} if "about_ai" in body["generationConfig"]["responseJsonSchema"]["properties"]["videos"]["items"]["properties"] else {}
                out.append({"n": int(n), "note": f"Chỉ rõ cách làm từng bước của mục số {int(v['id'][3:])}, có số liệu thật", **kind, **{c: s for c in "AKINUETO"}, "flaws": v.get("flaws", [])})
            return {"videos": out}
        if "compact factual profiles" in text: # lập hồ sơ: sức mạnh của video giấu trong bằng chứng để trọng tài giả đọc được
            self.films = getattr(self, "films", []); out = []; clips = {}
            for p in parts:
                if "text" in p and p is not parts[-1]: at = int(re.match(r"Video (\d+), clip", p["text"])[1])
                if "fileData" in p: clips.setdefault(at, []).append(p["videoMetadata"]); self.films.append(p["fileData"]["fileUri"][-11:])
            for n, t, rest in re.findall(r"(?ms)^Video (\d+): <<<(.*?)>>>(.*?)(?=^Video \d+: |\Z)", text):
                v = self.by_title(t); k = len(clips.get(int(n), [])) or len(re.findall(r"(?m)^clip \d+ \(", rest)); s = v.get("true", 50); self.noted = getattr(self, "noted", []) + ([] if int(n) in clips else [v["id"]]); w = f"subject{int(v['id'][3:])}"
                out.append({"n": int(n), "english": v.get("spoken", "en") == "en", "about_ai": "gardening" not in t, "reused": v.get("reused", False), "topic": f"{w} shown", "claims": [f"{w} beats {w}x in {w}y", f"{w} costs {w}z"], "evidence": [] if v.get("empty") else [{"c": min(k, c), "kind": "data", "text": f"measures level {round(s * 10)} with {w} run {c}, a long plain English sentence without any accented letters whatsoever"} for c in (1, 2, 3)] + [{"c": 9, "kind": "demo", "text": "đoạn không có thật"}], "novel": f"{w} is new", "value": "usable", "limits": "one test", "why": f"Có số đo thật về chủ đề số {int(v['id'][3:])}"})
            return {"videos": out}
        if "You are the referee" in text:
            out = []; r = random.Random(text); self.asked = getattr(self, "asked", []) + [text]; self.lots2 = getattr(self, "lots2", []) + [text.count("=== match_id")]
            for i, a, b in re.findall(r"=== match_id (\d+)\n(\[A\].*?)\n(\[B\].*?)(?=\n\n=== |\Z)", text, re.S):
                x, y = (int(re.search(r"level (\d+)", z)[1]) / 10 for z in (a, b)); crit = []
                for _ in range(6): d = x - y + r.gauss(self.lean, self.shake); crit.append("A" if d > 2 else "B" if d < -2 else "T")
                win = "A" if crit.count("A") >= crit.count("B") else "B"
                d = {"match_id": int(i), "criteria": crit, "evidence": [f"{win}01"], "reason": f"{win} có số đo rõ ràng hơn hẳn bên kia"}; out.append(self.odd(d) if self.odd else d)
            return {"matches": [d for d in out if d]}
        if "videos" in keys: return {"videos": [{"n": int(n), "about_ai": "cooking" not in t, "k": self.of(t, "k", 70), "i": 60, "u": self.of(t, "u", 60), "hype": 10, "topics": self.of(t, "topics", ["agents"]), "format": self.of(t, "format", "lecture"), "guest": (self.of(t, "guests", []) + [""])[0], "why": "có vẻ đáng xem"} for n, t in re.findall(r"(?m)^(\d+)\. <<<(.*?)>>>", text)]}
        raise AssertionError(keys)
    habit = {}; lean, shake, odd = 0, 3, None # trọng tài giả: thiên về bên đứng trước, độ run tay, và cách làm sai
    def turn(self, i): self.turns = getattr(self, "turns", {}); self.turns[i] = self.turns.get(i, -1) + 1; return self.turns[i]

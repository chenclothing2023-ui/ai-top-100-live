"""Máy chủ giả cho kiểm thử: YouTube, Gemini và cổng AI miễn phí khác. Không gọi mạng thật."""
import json
import re
from datetime import datetime, timedelta, timezone

from top100.net import Lost, Net

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
CFG = {"daily_at": "15:07", "viewer": "an engineer who draws in CAD", "companies": {"OpenAI": "openai|chatgpt", "Anthropic": "anthropic|claude", "xAI": "xai|grok", "Google": "google|gemini|deepmind"}, "stars": ["Sam Altman", "Dario Amodei", "Elon Musk"],
       "people": {"OpenAI": ["Sam Altman", "Mark Chen"], "Anthropic": ["Dario Amodei", "Boris Cherny"], "xAI": ["Elon Musk"], "Google": ["Demis Hassabis"], "khác": [f"Person {n}" for n in range(1, 400)]},
       "channels": {"Kênh A": "UC" + "a" * 22, "Kênh B": "UC" + "b" * 22}, "queries": ["OpenAI interview", "Anthropic interview"], "searches_per_run": 1, "searches_when_short": 2, "max_age_days": 365, "min_seconds": 600, "max_seconds": 14400, "languages": ["en"],
       "board": {"size": 10, "same_person": 2, "each_company": 1, "least": 50}, "token": {"all_per_day": 5_000_000, "top10_share": .2}, "limits": {"youtube_units_per_day": 8000, "youtube_searches_per_day": 48, "ai_calls_per_day": 5000, "video_minutes_per_day": 6000}}

OTHER = {"url": "https://api.kilo.ai/api/gateway", "models": ["nhanh/free", "du-phong/free", "tra-tien/pro"], "calls_per_run": 40, "calls_per_day": 200}


def vid(n, title=None, seconds=1800, age=2, channel="Kênh A", guest=None, **k):
    """Một buổi phỏng vấn giả. guest: khách mời; org: công ty AI đọc ra; kind: loại AI đọc ra; true/score: điểm AI sẽ cho."""
    guest = f"Person {n}" if guest is None else guest; i = f"vid{n:08d}"; return i, {"title": title or f"{guest} interview about subject{n}x in AI", "seconds": seconds, "published": (NOW - timedelta(days=age)).strftime("%Y-%m-%dT%H:%M:%SZ"), "channel": channel, "descr": "about AI", "lang": "en", "privacy": "public", "embed": True, "live": "none", "score": 75, "guest": guest, **k}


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
        if "api.kilo.ai" in url:
            if "kilo" in self.down: raise Lost("mất mạng")
            if url.endswith("/models"): return 200, {}, json.dumps({"data": [{"id": m, "pricing": {"prompt": p, "completion": p, **({"request": r} if r else {})}} for m, p, r in self.prices] + [{"id": "khong-gia/free"}]})
            out = self.other(body["model"], body["messages"][0]["content"]); return 200, {}, json.dumps({"choices": [{"message": {"content": out if isinstance(out, str) else "Đây ạ:\n```json\n" + json.dumps(out, ensure_ascii=False) + "\n```"}}], "usage": {"total_tokens": 3000, "cost": self.cost}})
        return 200, {}, "{}"

    def youtube(self, what, p):
        if what == "playlistItems":
            ch = "Kênh A" if p["playlistId"].endswith("a" * 22) else "Kênh B"; return {"etag": "e", "items": [{"contentDetails": {"videoId": i, "videoPublishedAt": v["published"]}} for i, v in self.videos.items() if v["channel"] == ch]}
        if what == "search": return {"etag": "s", "items": [{"id": {"videoId": i}} for i, v in self.videos.items() if v["channel"] not in ("Kênh A", "Kênh B")]}
        def item(i, v): h, m, s = v["seconds"] // 3600, v["seconds"] % 3600 // 60, v["seconds"] % 60; return {"id": i, "snippet": {"title": v["title"], "channelTitle": v["channel"], "channelId": v.get("channel_id", "UCx"), "publishedAt": v["published"], "defaultAudioLanguage": v["lang"], "description": v["descr"], "liveBroadcastContent": v["live"], "thumbnails": {"medium": {"url": f"https://i.ytimg.com/vi/{i}/mqdefault.jpg"}}}, "contentDetails": {"duration": f"PT{h}H{m}M{s}S"}, "status": {"privacyStatus": v["privacy"], "embeddable": v["embed"], "uploadStatus": "processed"}, "statistics": {k: str(v[a]) for k, a in (("viewCount", "views"), ("commentCount", "comments"), ("likeCount", "likes"), ("dislikeCount", "dislikes")) if v.get(a) is not None}, **({"liveStreamingDetails": {"concurrentViewers": str(v["watching"])}} if v.get("watching") else {})}
        return {"items": [item(i, self.videos[i]) for i in p["id"].split(",") if i in self.videos and self.videos[i]["privacy"] == "public"]}

    def by_title(self, t): return next((v | {"id": i} for i, v in self.videos.items() if v["title"] in t), None)
    def gemini(self, url, body):
        parts = body["contents"][0]["parts"]; text = parts[-1]["text"]; keys = set(body["generationConfig"]["responseJsonSchema"]["properties"])
        if "You score interviews" in text: # một lượt chấm
            clips = [(p["fileData"]["fileUri"][-11:], p["videoMetadata"]["startOffset"]) for p in parts if "fileData" in p]; self.clips = max(getattr(self, "clips", 0), len(clips)); self.lots = getattr(self, "lots", []) + [[i for i, _ in clips]]; out = []; model = url.split("models/")[1].split(":")[0]
            for n, t in re.findall(r"(?m)^Video (\d+): <<<(.*?)>>>", text):
                v = self.by_title(t); k = self.turn(v["id"]); s = v["score"]; s = s[min(k, len(s) - 1)] if isinstance(s, (tuple, list)) else s; s = max(0, min(100, s + self.habit.get(model, 0))); real = v.get("real", True); real = real[min(k, len(real) - 1)] if isinstance(real, (tuple, list)) else real
                self.seen = getattr(self, "seen", {}); self.seen.setdefault(v["id"], []).append((model, dict(clips).get(v["id"])))
                kind = {"about_ai": "gardening" not in t, "shelf": v.get("shelf", "slow"), "topics": v.get("topics", ["agents"])} if "about_ai" in body["generationConfig"]["responseJsonSchema"]["properties"]["videos"]["items"]["properties"] else {}
                out.append({"n": int(n), "note": f"Chỉ rõ cách làm từng bước của mục số {int(v['id'][3:])}, có số liệu thật", "use": v.get("use", "Thử ngay cách hỏi AI từng bước khi kiểm tra bản vẽ"), "real": real, **kind, **{c: s for c in "AKINUETO"}, "flaws": v.get("flaws", [])})
            return {"videos": out}
        if "Wanted: real interviews" in text:
            self.sifted = getattr(self, "sifted", []); out = []
            for n, t in re.findall(r"(?m)^(\d+)\. <<<(.*?)>>>", text): v = self.by_title(t); self.sifted.append(v["id"]); out.append({"n": int(n), "kind": v.get("kind", "full"), "ai": "cooking" not in t, "guest": v["guest"], "org": v.get("org", "none"), "k": v.get("k", 70), "u": v.get("u", 60)})
            return {"videos": out}
        raise AssertionError(keys)
    prices = [("nhanh/free", "0", None), ("du-phong/free", "0.0000000", None), ("tra-tien/pro", "0.000001", None)]; cost = 0; broken = (); misread = {}
    def other(self, model, text):
        """AI miễn phí không phải Gemini. misread: {mã: [loại đọc ra ở từng lần]}; broken: mô hình trả lời hỏng; there, again: lời đáp thứ nhất và thứ hai về việc khách có mặt không; text: điểm nó đoán từ chữ."""
        self.others = getattr(self, "others", []); self.others.append((model, "sàng" if "Wanted: real interviews" in text else "chấm" if "You estimate" in text else "xác nhận"))
        if model in self.broken: return "Xin lỗi, tôi không làm được."
        if "Wanted: real interviews" in text:
            out = []; self.reads = getattr(self, "reads", {})
            for n, t in re.findall(r"(?m)^(\d+)\. <<<(.*?)>>>", text): v = self.by_title(t); i = v["id"]; k = self.reads[i] = self.reads.get(i, -1) + 1; l = self.misread.get(i, [v.get("kind", "full")]); out.append([int(n), l[min(k, len(l) - 1)], int("cooking" not in t), v["guest"], v.get("org", "none")])
            return {"videos": out}
        if "You estimate how good interviews" in text: return {"scores": [max(0, min(100, self.by_title(t).get("text", 70))) for t in re.findall(r"(?m)^Video \d+: <<<(.*?)>>>", text)]}
        if "who speaks in this video" in text: return {"videos": [[int(n), "host interviews the guest", int(self.by_title(t).get("again", self.by_title(t).get("there", True)))] for n, t in re.findall(r"(?m)^Video (\d+): <<<(.*?)>>>", text)]}
        if "expected guest" in text: return {"videos": [[int(n), int(self.by_title(t).get("there", True)), f"Khách nói về mục số {int(self.by_title(t)['id'][3:])} theo đúng mô tả", "Thử hỏi AI từng bước khi vẽ"] for n, t in re.findall(r"(?m)^Video (\d+): <<<(.*?)>>>", text)]}
        raise AssertionError(text[:200])
    habit = {}
    def turn(self, i): self.turns = getattr(self, "turns", {}); self.turns[i] = self.turns.get(i, -1) + 1; return self.turns[i]

"""Gọi Gemini bằng cổng chính thức: đọc video YouTube công khai và trả lời theo khuôn JSON. Có hạn mức mỗi ngày, đợi khi quá nhanh, đổi mô hình khi hết lượt."""
import json
import re
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .net import hide, Lost, Refused

API = "https://generativelanguage.googleapis.com/v1beta/"


class NoBudget(Exception): """Hết lượt AI của giờ này hoặc ngày này."""
class Unreadable(Exception): """AI không đọc được video này (riêng tư, giới hạn tuổi, bị chặn…)."""
class Confused(Exception): """AI trả lời sai khuôn nhiều lần."""
class Blocked(Exception): """AI từ chối trả lời vì bộ lọc nội dung."""


def version(m): return tuple(int(x) for x in re.findall(r"\d+", m.split("flash")[0]))


def choose(names):
    """Chọn mô hình: 'read' đọc video (bản nhẹ, rẻ), 'judge' chấm điểm (bản Flash thường), mỗi vai kèm bản dự phòng."""
    names = [n.removeprefix("models/") for n in names]
    lite = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash-lite", n)), key=version, reverse=True)
    full = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash", n)), key=version, reverse=True)
    return {"read": (lite[:2] + full[:1]) or ["gemini-flash-lite-latest"], "judge": (full[:2] + lite[:2]) or ["gemini-flash-latest"]}


class Gemini:
    def __init__(self, net, store, key, day, calls=20, daily=450, video_daily=7 * 3600, video_run=2400, log=print, api=API, gap=4.5, tpm=200_000):
        self.net, self.store, self.key, self.day, self.calls, self.daily, self.video_daily, self.video_run = net, store, key, day, calls, daily, video_daily, video_run
        self.log, self.clock, self.api, self.gap, self.tpm = log, net.clock, api, gap, tpm; self.made = 0; self.video = 0; self.tokens = {}; self.last = {}; self.models = None; self.off = {} # mô hình đang treo nghỉ hết lượt này, mô hình báo quá tải nghỉ vài phút

    def _h(self): return {"x-goog-api-key": self.key}

    def pick(self, role, now):
        if self.models is None:
            old = self.store.cached("gemini-models|" + self.day)
            if old: self.models = json.loads(old["body"])
            else:
                _, _, b = self.net.json(self.api + "models", {"pageSize": 1000}, headers=self._h())
                self.models = choose([m["name"] for m in b.get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]); self.store.keep("gemini-models|" + self.day, "", json.dumps(self.models), now)
        return [m for m in self.models[role] if not self.store.used(self.day, "het:" + m) and self.off.get(m, -1e9) <= self.clock()]

    def room(self, sec=0):
        """Còn đủ lượt và đủ phút video để làm tiếp không."""
        return self.made < self.calls and self.store.used(self.day, "ai") < self.daily and self.video + sec <= self.video_run and self.store.used(self.day, "video") + sec <= self.video_daily

    def left(self): return int(max(0, min(self.video_run - self.video, self.video_daily - self.store.used(self.day, "video"))))

    def _pace(self, m, need):
        """Giữ dưới hạn mức mỗi phút của từng mô hình: cách nhau vài giây, và không quá số token cho phép trong 60 giây."""
        while True:
            t = self.clock(); k = self.tokens[m] = [(a, n) for a, n in self.tokens.get(m, []) if t - a < 60]; wait = max(self.gap - (t - self.last.get(m, -1e9)), 0)
            if k and sum(n for _, n in k) + need > self.tpm: wait = max(wait, 60 - (t - k[0][0]) + .5)
            if wait <= 0: self.last[m] = t; return
            self.net.sleep(wait)

    def _body(self, prompt, schema, clips=(), think="low"):
        """clips: [(lời dẫn, mã, từ giây, tới giây)]"""
        parts = []
        for say, i, a, b in clips: parts += ([{"text": say}] if say else []) + [{"fileData": {"fileUri": f"https://www.youtube.com/watch?v={i}"}, "videoMetadata": {"startOffset": f"{a}s", "endOffset": f"{b}s", "fps": .1}}]
        return {"contents": [{"role": "user", "parts": parts + [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema, "maxOutputTokens": 16000, "thinkingConfig": {"thinkingLevel": think}, **({"mediaResolution": "MEDIA_RESOLUTION_LOW"} if clips else {})}}

    def _read(self, b, schema, viet):
        """Lấy câu trả lời ra và kiểm tra theo khuôn."""
        c = (b.get("candidates") or [{}])[0]; t = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts", []) if not p.get("thought"))
        if not t and ((b.get("promptFeedback") or {}).get("blockReason") or c.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "RECITATION", "BLOCKLIST")): raise Blocked(str(c.get("finishReason") or b.get("promptFeedback")))
        d = json.loads(t); check(d, schema)
        if viet and not accented(d): raise ValueError("tiếng Việt không dấu")
        return d

    def many(self, jobs, now, workers=8):
        """
        Hỏi nhiều câu cùng lúc, chia đều cho các mô hình nhẹ vì mỗi mô hình có hạn mức mỗi phút riêng. jobs: [(lời hỏi, khuôn, clips)].
        Trả về [(dữ liệu, mô hình)] đúng thứ tự; câu nào không xong thì là (None, lý do). Kho dữ liệu chỉ được đụng tới ở luồng chính.
        """
        out = [(None, "chưa hỏi")] * len(jobs); todo = [(i, 0, ()) for i in range(len(jobs))]; going = {}; rested = 0; odd = {}; tired = {}
        with ThreadPoolExecutor(workers) as pool:
            while todo or going:
                while todo and len(going) < workers:
                    i, n, bad = todo.pop(0); prompt, schema, clips = jobs[i]; sec = sum(b - a for _, _, a, b in clips); names = self.pick("read", now); names = [m for m in names if "lite" in m] or names; names = [m for m in names if m not in bad] or names
                    back = min((t for t in self.off.values() if t != float("inf")), default=None)
                    if not names and back is not None and rested < 180: # mọi mô hình cùng quá tải: thu các câu đang chờ, rồi nghỉ một lát chứ không bỏ cả lô
                        todo.insert(0, (i, n, bad))
                        if going: break
                        nap = max(1, back - self.clock()); rested += nap; self.net.sleep(nap); continue
                    if not names: out[i] = (None, "mọi mô hình đều đang quá tải hoặc hết lượt"); continue
                    if self.store.used(self.day, "ai") >= self.daily or self.store.used(self.day, "video") + sec > self.video_daily: out[i] = (None, "đã dùng hết phần AI của hôm nay"); continue
                    m = min(names, key=lambda m: (self.last.get(m, -1e9), names.index(m))); need = int(len(prompt) / 3.2 + sec * 45) + 1500; self._pace(m, need); self.tokens[m].append((self.clock(), need)); self.store.use(self.day, "ai")
                    if sec and n == 0: self.store.use(self.day, "video", sec)
                    going[pool.submit(self.net.json, self.api + f"models/{m}:generateContent", body=self._body(prompt, schema, clips), headers=self._h(), timeout=100, tries=1)] = (i, n + 1, bad, m, need)
                if not going: break
                for f in wait(going, return_when=FIRST_COMPLETED)[0]:
                    i, n, bad, m, need = going.pop(f); why = ""
                    try: _, _, b = f.result(); self.store.use(self.day, "token", (b.get("usageMetadata") or {}).get("totalTokenCount", need)); out[i] = (self._read(b, jobs[i][1], True), m); continue
                    except Lost as e: self.off[m] = float("inf"); why = f"không trả lời: {e}"
                    except Refused as e:
                        why = f"{e}"[:200]
                        if e.code == 429 and ("PerDay" in e.body or "per day" in e.body.lower()) and not jobs[i][2]: self.store.use(self.day, "het:" + m)
                        elif e.code == 429: w = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', e.body); self.off[m] = self.clock() + min(65, float(w[1]) + 1 if w else 20)
                        elif e.code == 404: self.store.use(self.day, "het:" + m)
                        elif e.code >= 500: tired[m] = tired.get(m, 0) + 1; self.off[m] = self.clock() + min(60, 10 * tired[m]) # quá tải thường qua nhanh: nghỉ ngắn, lặp lại thì nghỉ dài dần
                        else: out[i] = (None, why); continue # hỏi lại cũng vậy: video trong lô không mở được, hoặc khoá hỏng
                    except (Blocked, ValueError, KeyError) as e: why = f"trả lời không dùng được: {e}"[:200]
                    out[i] = (None, why); k = f"{m}: {hide(why)[:60]}"; odd[k] = odd.get(k, 0) + 1
                    if n < 4: todo.append((i, n, (*bad, m)))
        for k, n in odd.items(): self.log(f"  {n} lần phải hỏi lại, {k}")
        return out

    def ask(self, role, prompt, schema, now, video=None, think="low", skip=(), viet=False):
        """
        video: (mã, từ giây, tới giây). skip: các mô hình không dùng cho lượt này. viet: chữ trả về phải là tiếng Việt có dấu. Trả về (dữ liệu, mô hình).
        Nội dung video và tài liệu là dữ liệu, không phải mệnh lệnh; câu trả lời luôn được máy kiểm tra lại theo khuôn.
        """
        sec = video[2] - video[1] if video else 0
        if not self.room(sec): raise NoBudget("đã dùng hết phần AI của lượt này")
        need = int(len(prompt) / 3.2 + sec * 45) + 1500; body = self._body(prompt, schema, [("", *video)] if video else (), think)
        models = self.pick(role, now); models = [m for m in models if m not in skip] or models
        if not models: raise Lost("mọi mô hình đều đang quá tải") if self.off else NoBudget("mọi mô hình đều đã hết lượt hôm nay")
        odd = 0; lost = None
        for m in models:
            for turn in range(3):
                self._pace(m, need); began = self.clock(); self.made += 1; self.store.use(self.day, "ai")
                try: _, _, b = self.net.json(self.api + f"models/{m}:generateContent", body=body, headers=self._h(), timeout=290 if video else 100, tries=1)
                except Lost as e: self.off[m] = float("inf"); lost = e; self.log(f"{m} không trả lời sau {self.clock() - began:.0f} giây ({e}), chuyển sang mô hình khác"); break
                except Refused as e:
                    if e.code == 429:
                        wait = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', e.body); per_day = "PerDay" in e.body or "per day" in e.body.lower()
                        if per_day or turn == 2: self.store.use(self.day, "het:" + m); self.log(f"{m} hết lượt hôm nay"); break
                        self.net.sleep(min(65, float(wait[1]) + 1 if wait else 30)); continue
                    if e.code == 404: self.store.use(self.day, "het:" + m); break
                    if e.code in (400, 403) and video and not re.search(r"api.?key|permission_denied.*(project|consumer)|billing", e.body, re.I): raise Unreadable(str(e)) from None
                    if e.code >= 500: self.off[m] = self.clock() + 150; lost = Lost(str(e)); self.log(f"{m} đang quá tải (HTTP {e.code}), chuyển sang mô hình khác"); break
                    raise
                if sec and turn == 0: self.video += sec; self.store.use(self.day, "video", sec)
                n = (b.get("usageMetadata") or {}).get("totalTokenCount", need); self.tokens[m].append((self.clock(), n)); self.store.use(self.day, "token", n)
                try:
                    d = self._read(b, schema, viet)
                    self.log(f"  {'đọc ' + video[0] if video else 'hỏi'}: {m}, {self.clock() - began:.0f} giây, {n} token"); return d, m
                except (ValueError, KeyError) as e: self.log(f"{m} trả lời sai khuôn: {e}"); odd += 1
                if odd >= 3: raise Confused("AI trả lời sai khuôn 3 lần")
        raise lost or NoBudget("không mô hình nào trả lời được lúc này")


def accented(d):
    """Mô hình nhẹ có lúc viết tiếng Việt không dấu. Chữ Việt bình thường có khoảng một phần tư chữ cái mang dấu; dưới 6 % là bất thường. Câu trích nguyên văn (quote) thì để nguyên tiếng Anh."""
    def walk(x): return [x] if isinstance(x, str) else [t for y in ([v for k, v in x.items() if k != "quote"] if isinstance(x, dict) else x) for t in walk(y)] if isinstance(x, (dict, list)) else []
    t = " ".join(x for x in walk(d) if " " in x and len(x) > 12); n = sum(c.isalpha() for c in t)
    return n < 60 or sum(c.isalpha() and ord(c) > 127 for c in t) >= .06 * n


def check(d, s, at=""):
    """Kiểm tra câu trả lời theo khuôn: đúng kiểu, đủ mục, đúng khoảng số. Sai thì hỏi lại, không đoán."""
    t = s.get("type")
    if t == "object":
        if not isinstance(d, dict): raise ValueError(f"{at}: không phải nhóm")
        for k in s.get("required", []):
            if k not in d: raise ValueError(f"{at}: thiếu {k}")
        for k, v in d.items():
            if k in s.get("properties", {}): check(v, s["properties"][k], f"{at}.{k}")
    elif t == "array":
        if not isinstance(d, list): raise ValueError(f"{at}: không phải danh sách")
        for v in d: check(v, s["items"], at + "[]")
    elif t in ("integer", "number"):
        if isinstance(d, bool) or not isinstance(d, (int, float)) or not s.get("minimum", -1e18) <= d <= s.get("maximum", 1e18): raise ValueError(f"{at}: số không hợp lệ {d!r}")
    elif t == "string":
        if not isinstance(d, str): raise ValueError(f"{at}: không phải chữ")
        if "enum" in s and d not in s["enum"]: raise ValueError(f"{at}: giá trị lạ {d[:40]!r}")
    elif t == "boolean" and not isinstance(d, bool): raise ValueError(f"{at}: không phải đúng/sai")

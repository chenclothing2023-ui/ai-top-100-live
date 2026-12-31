"""Gọi Gemini bằng cổng chính thức: xem các đoạn video YouTube công khai và trả lời theo khuôn JSON. Hỏi nhiều câu cùng lúc, giữ dưới hạn mức, đổi mô hình khi quá tải, đếm token đã dùng."""
import json
import re
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .net import hide, Lost, Refused

API = "https://generativelanguage.googleapis.com/v1beta/"


def quotas(body):
    """Hạn mức mà chính Google ghi trong lời từ chối 429: [(tên, con số)]. Đây là số thật của khoá đang dùng, không phải số đoán."""
    try: d = json.loads(body); return [(str(v.get("quotaId", "")), int(v["quotaValue"]) if str(v.get("quotaValue", "")).isdigit() else None) for x in d["error"].get("details", []) for v in x.get("violations", [])]
    except (ValueError, KeyError, TypeError, AttributeError): return []


class Blocked(Exception): """AI từ chối trả lời vì bộ lọc nội dung."""


def version(m): return tuple(int(x) for x in re.findall(r"\d+", m.split("flash")[0]))


def choose(names):
    """Chọn mô hình: 'read' cho các lượt đầu (bản nhẹ, rẻ, nhanh), 'judge' phân xử khi các lượt đầu lệch nhau (bản Flash thường), mỗi vai kèm bản dự phòng."""
    names = [n.removeprefix("models/") for n in names]
    lite = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash-lite", n)), key=version, reverse=True)
    full = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash", n)), key=version, reverse=True)
    return {"read": (lite[:2] + full[:1]) or ["gemini-flash-lite-latest"], "judge": (full[:2] + lite[:2]) or ["gemini-flash-latest"]}


class Gemini:
    def __init__(self, net, store, key, day, daily=450, video_daily=7 * 3600, log=print, api=API, gap=4.5, tpm=200_000):
        self.net, self.store, self.key, self.day, self.daily, self.video_daily = net, store, key, day, daily, video_daily
        self.log, self.clock, self.api, self.gap, self.tpm = log, net.clock, api, gap, tpm; self.tokens = {}; self.last = {}; self.models = None; self.off = {} # mô hình đang treo nghỉ hết lượt này, mô hình báo quá tải nghỉ ít giây
        self.spent = {"câu": 0, "vào": 0, "ra": 0, "nghĩ": 0, "giây": 0}
        self.by, self.caps, self.paid = {}, {}, False # số đã dùng và mức trần của từng loại việc; khoá thuộc gói trả phí thì ngừng hẳn

    def limit(self, m):
        """Hạn mức Google đã báo cho mô hình này: {"rpd", "rpm", "tpm"}, chưa từng bị báo thì rỗng."""
        r = self.store.cached("han-muc|" + m); return json.loads(r["body"]) if r else {}

    def _learn(self, m, body, now):
        """Ghi lại hạn mức thật trong lời từ chối, để lượt sau tự giữ dưới mức ấy."""
        old = self.limit(m); new = dict(old)
        for name, n in quotas(body):
            if "PaidTier" in name: self.paid = True
            if n: new["rpd" if "RequestsPerDay" in name else "rpm" if "RequestsPerMinute" in name else "tpm" if "Token" in name and "PerMinute" in name else "khac"] = n
        if new != old: self.store.keep("han-muc|" + m, "", json.dumps(new), now); self.log(f"  Hạn mức Google báo cho {m}: {new}")

    def spare(self):
        """Số câu còn hỏi được hôm nay theo hạn mức Google đã báo. Còn mô hình nào chưa rõ hạn mức thì trả về None."""
        n = 0
        for m in {x for v in (self.models or {}).values() for x in v}:
            r = self.limit(m).get("rpd")
            if self.store.used(self.day, "het:" + m): continue
            if r is None: return None
            n += max(0, r - self.store.used(self.day, "luot:" + m))
        return int(n) if self.models else None

    def _h(self): return {"x-goog-api-key": self.key}

    def pick(self, role, now):
        if self.models is None:
            old = self.store.cached("gemini-models|" + self.day)
            if old: self.models = json.loads(old["body"])
            else:
                _, _, b = self.net.json(self.api + "models", {"pageSize": 1000}, headers=self._h())
                self.models = choose([m["name"] for m in b.get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]); self.store.keep("gemini-models|" + self.day, "", json.dumps(self.models), now)
        return [m for m in self.models[role] if not self.store.used(self.day, "het:" + m) and self.off.get(m, -1e9) <= self.clock() and self.store.used(self.day, "luot:" + m) < self.limit(m).get("rpd", 1e9)]

    def left(self): return int(max(0, self.video_daily - self.store.used(self.day, "video")))

    def _pace(self, m, need):
        """Giữ dưới hạn mức mỗi phút của từng mô hình: cách nhau vài giây, và không quá số token cho phép trong 60 giây."""
        q = self.limit(m); gap = max(self.gap, 66 / q["rpm"]) if q.get("rpm") else self.gap; tpm = min(self.tpm, .85 * q["tpm"]) if q.get("tpm") else self.tpm
        while True:
            t = self.clock(); k = self.tokens[m] = [(a, n) for a, n in self.tokens.get(m, []) if t - a < 60]; wait = max(gap - (t - self.last.get(m, -1e9)), 0)
            if k and sum(n for _, n in k) + need > tpm: wait = max(wait, 60 - (t - k[0][0]) + .5)
            if wait <= 0: self.last[m] = t; return
            self.net.sleep(wait)

    def _body(self, prompt, schema, clips=(), think="low"):
        """clips: [(lời dẫn, mã, từ giây, tới giây)]"""
        parts = []
        for say, i, a, b in clips: parts += ([{"text": say}] if say else []) + [{"fileData": {"fileUri": f"https://www.youtube.com/watch?v={i}"}, "videoMetadata": {"startOffset": f"{a}s", "endOffset": f"{b}s", "fps": .1}}]
        return {"contents": [{"role": "user", "parts": parts + [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema, "maxOutputTokens": 16000, "thinkingConfig": {"thinkingLevel": think}, **({"mediaResolution": "MEDIA_RESOLUTION_LOW"} if clips else {})}}

    def _read(self, b, schema, viet=()):
        """Lấy câu trả lời ra và kiểm tra theo khuôn."""
        c = (b.get("candidates") or [{}])[0]; t = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts", []) if not p.get("thought"))
        if not t and ((b.get("promptFeedback") or {}).get("blockReason") or c.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "RECITATION", "BLOCKLIST")): raise Blocked(str(c.get("finishReason") or b.get("promptFeedback")))
        d = json.loads(t); check(d, schema)
        if not accented(d, viet): raise ValueError("tiếng Việt không dấu")
        return d

    def many(self, jobs, now, workers=8, tag="core", viet=()):
        """
        Hỏi nhiều câu cùng lúc, chia đều cho các mô hình vì mỗi mô hình có hạn mức mỗi phút riêng.
        jobs: [(lời hỏi, khuôn, clips, các mô hình nên tránh, vai)]; hai mục cuối bỏ trống được. Vai "read": chỉ dùng mô hình nhẹ khi còn; "judge": ưu tiên mô hình tốt hơn.
        viet: chỉ những mục này viết bằng tiếng Việt (trống là mọi mục), để kiểm tra dấu. tag: loại việc, để đếm riêng và giữ dưới mức trần self.caps[tag] của loại ấy. Trả về [(dữ liệu, mô hình)] đúng thứ tự; câu nào không xong thì là (None, lý do). Kho dữ liệu chỉ được đụng tới ở luồng chính.
        """
        jobs = [(*j, *((), "read")[len(j) - 3:]) for j in jobs]; out = [(None, "chưa hỏi")] * len(jobs); todo = [(i, 0, ()) for i in range(len(jobs))]; going = {}; rested = 0; odd = {}; tired = {}
        with ThreadPoolExecutor(workers) as pool:
            while todo or going:
                while todo and len(going) < workers:
                    i, n, bad = todo.pop(0); prompt, schema, clips, avoid, role = jobs[i]; sec = sum(b - a for _, _, a, b in clips); names = self.pick(role, now); names = [m for m in names if ("lite" in m) == (role == "read")] or names
                    names = [m for m in names if m not in avoid] or names; names = [m for m in names if m not in bad] or names
                    back = min((t for t in self.off.values() if t != float("inf")), default=None)
                    if not names and back is not None and rested < 180: # mọi mô hình cùng quá tải: thu các câu đang chờ, rồi nghỉ một lát chứ không bỏ cả lô
                        todo.insert(0, (i, n, bad))
                        if going: break
                        nap = max(1, back - self.clock()); rested += nap; self.net.sleep(nap); continue
                    if self.paid: out[i] = (None, "khoá Gemini này thuộc gói trả phí nên máy tự dừng, không gọi thêm"); continue
                    if not names: out[i] = (None, "mọi mô hình đều đang quá tải hoặc hết lượt"); continue
                    if self.store.used(self.day, "ai") >= self.daily or self.store.used(self.day, "video") + sec > self.video_daily: out[i] = (None, "đã dùng hết phần AI của hôm nay"); continue
                    if self.store.used(self.day, "ai:" + tag) >= self.caps.get(tag, 1e9): out[i] = (None, "đã dùng hết phần AI của việc này hôm nay"); continue
                    m = min(names, key=lambda m: (self.last.get(m, -1e9), names.index(m))); need = int(len(prompt) / 3.2 + sec * 45) + 1500; self._pace(m, need); self.tokens[m].append((self.clock(), need)); self.store.use(self.day, "ai"); self.store.use(self.day, "ai:" + tag); self.store.use(self.day, "luot:" + m); self.spent["câu"] += 1; mine = self.by.setdefault(tag, {"câu": 0, "vào": 0, "ra": 0}); mine["câu"] += 1
                    if sec and n == 0: self.store.use(self.day, "video", sec); self.store.use(self.day, "video:" + tag, sec); self.spent["giây"] += sec
                    going[pool.submit(self.net.json, self.api + f"models/{m}:generateContent", body=self._body(prompt, schema, clips, self.think), headers=self._h(), timeout=100, tries=1)] = (i, n + 1, bad, m, need)
                if not going: break
                for f in wait(going, return_when=FIRST_COMPLETED)[0]:
                    i, n, bad, m, need = going.pop(f); why = ""
                    try: _, _, b = f.result(); self._count(b.get("usageMetadata") or {}, need, tag); out[i] = (self._read(b, jobs[i][1], viet), m); continue
                    except Lost as e: self.off[m] = float("inf"); why = f"không trả lời: {e}"
                    except Refused as e:
                        why = f"{e}"[:200]
                        if e.code == 429: self._learn(m, e.body, now)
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

    think = "low"
    def _count(self, u, need, tag):
        """Token vào, token ra và token suy nghĩ của từng câu, để biết mỗi video tốn bao nhiêu và có rẻ dần theo thời gian không."""
        self.store.use(self.day, "token", u.get("totalTokenCount", need))
        for k, a in (("vào", "promptTokenCount"), ("ra", "candidatesTokenCount"), ("nghĩ", "thoughtsTokenCount")): self.spent[k] += u.get(a) or 0; self.by[tag]["ra" if k == "nghĩ" else k] += u.get(a) or 0


def accented(d, only=()):
    """Mô hình nhẹ có lúc viết tiếng Việt không dấu. Chữ Việt bình thường có khoảng một phần tư chữ cái mang dấu; dưới 6 % là bất thường. Câu trích nguyên văn (quote) thì để nguyên tiếng Anh. only: chỉ xét những mục này."""
    if only:
        def find(x): return [t for k, v in x.items() for t in ([v] if k in only and isinstance(v, str) else find(v))] if isinstance(x, dict) else [t for y in x for t in find(y)] if isinstance(x, list) else []
        d = find(d)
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

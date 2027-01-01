"""
AI miễn phí không phải Gemini: lo mọi việc chỉ cần đọc chữ, để phần Gemini dành cho việc dịch phim và xem đoạn video (chỉ Gemini mở được video YouTube bằng liên kết).
Cổng Kilo cho hỏi các mô hình miễn phí mà không cần khoá, nên ở đây không có khoá nào để lộ và không có cách nào bị tính tiền. Mỗi ngày đọc lại danh sách, chỉ dùng mô hình đang ghi giá 0.
"""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

from .net import Lost, Refused, hide

TIRED = 3 # một mô hình hỏng liền chừng này câu thì thôi dùng trong lượt này


def zero(m):
    """Mô hình này có đang miễn phí hoàn toàn không. Không ghi giá thì coi là không."""
    p = m.get("pricing") or {}
    try: return "prompt" in p and "completion" in p and all(float(x or 0) == 0 for x in p.values() if not isinstance(x, (dict, list)))
    except (TypeError, ValueError): return False


class Free:
    def __init__(self, net, store, day, cfg, log=print):
        self.net, self.store, self.day, self.log = net, store, day, log; self.url = cfg.get("url", ""); self.want = cfg.get("models", []); self.run, self.daily, self.secs = cfg.get("calls_per_run", 0), cfg.get("calls_per_day", 0), cfg.get("seconds_per_run", 300)
        self.names = None; self.bad = {}; self.spent = {"câu": 0, "token": 0, "giây": 0.0}; self.lock = threading.Lock()

    def left(self): return 0 if self.spent["giây"] >= self.secs else int(max(0, min(self.run - self.spent["câu"], self.daily - self.store.used(self.day, "khac"))))

    def models(self, now):
        """Các mô hình trong cấu hình mà hôm nay vẫn miễn phí, theo thứ tự ưu tiên."""
        if self.names is None:
            old = self.store.cached("mien-phi|" + self.day)
            if old: self.names = json.loads(old["body"])
            else:
                try: _, _, b = self.net.json(self.url + "/models", timeout=30, tries=2); ok = {m["id"] for m in b["data"] if zero(m)}
                except (Lost, Refused, KeyError, TypeError) as e: self.log(f"Không hỏi được danh sách AI miễn phí: {hide(e)[:150]}"); self.names = []; return []
                self.names = [m for m in self.want if m in ok]; self.store.keep("mien-phi|" + self.day, "", json.dumps(self.names), now); self.log("AI miễn phí dùng hôm nay: " + (", ".join(self.names) or "không có"))
        return [m for m in self.names if self.bad.get(m, 0) < TIRED]

    def _ask(self, prompt, parse, names):
        """Hỏi một câu, lần lượt từng mô hình tới khi có câu trả lời dùng được (parse không báo lỗi). Chạy ở luồng phụ nên không đụng kho dữ liệu. Trả về (dữ liệu, mô hình hoặc lý do, số câu đã gửi, token)."""
        sent = token = 0; why = "không có AI miễn phí nào trả lời"
        for m in names:
            for n in range(3):
                if self.bad.get(m, 0) >= TIRED: break
                sent += 1
                try:
                    _, _, b = self.net.json(self.url + "/chat/completions", body={"model": m, "messages": [{"role": "user", "content": prompt}], "max_tokens": 8000, "temperature": 0}, timeout=60, tries=1); u = b.get("usage") or {}; token += u.get("total_tokens") or 0
                    if float(u.get("cost") or 0) > 0: self._fail(m, TIRED); why = f"{m} báo có tính tiền nên ngừng dùng"; break
                    s = b["choices"][0]["message"].get("content") or ""; d = parse(json.loads(s[s.index("{"):s.rindex("}") + 1])); self.bad[m] = 0; return d, m, sent, token
                except Refused as e:
                    why = f"{m}: {e}"[:200]
                    if e.code != 429 and e.code < 500 or "LIMIT_REACHED" in e.body: self._fail(m, TIRED); break # mô hình đã bị gỡ, hết miễn phí, hoặc địa chỉ mạng này đã dùng hết phần của giờ này
                    self.net.sleep(3 + 3 * n)
                except Lost as e: why = f"{m} không trả lời: {e}"[:200]; break
                except (ValueError, KeyError, IndexError, TypeError) as e: why = f"{m} trả lời không dùng được: {e}"[:200]; break # hỏi lại y như cũ thì thường vẫn hỏng, chỉ tốn token
            self._fail(m)
        return None, why, sent, token

    def _fail(self, m, n=1):
        with self.lock: self.bad[m] = self.bad.get(m, 0) + n

    def many(self, jobs, now, workers=4, spread=False):
        """jobs: [(lời hỏi, cách đọc lời đáp)]. Trả về [(dữ liệu, mô hình)] đúng thứ tự, câu nào không xong thì là (None, lý do). spread: mỗi câu bắt đầu từ một mô hình khác, để có ý kiến độc lập."""
        out = []
        for k in range(0, len(jobs), workers): # từng nhóm nhỏ, để trần số câu hỏi luôn được giữ
            lot = jobs[k:k + workers]; names = self.models(now) if self.left() >= len(lot) else []
            if not names: out += [(None, "AI miễn phí khác đã hết phần của lượt này" if self.names else "không có AI miễn phí khác")] * len(lot); continue
            t = self.net.clock()
            with ThreadPoolExecutor(workers) as pool: got = list(pool.map(lambda x: self._ask(*x[1], names[x[0] % len(names):] + names[:x[0] % len(names)] if spread else names), enumerate(lot)))
            self.spent["giây"] += self.net.clock() - t
            for d, m, sent, token in got:
                out.append((d, m)); self.spent["câu"] += sent; self.spent["token"] += token; self.store.use(self.day, "khac", sent); self.store.use(self.day, "token:khac", token)
                if d is None: self.log(f"  AI miễn phí chưa trả lời được: {hide(m)[:160]}")
        return out

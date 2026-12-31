"""Gọi mạng: thử lại khi lỗi tạm thời, không bao giờ để khoá lọt vào nhật ký hay lời báo lỗi."""
import gzip
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request


class Refused(Exception):
    """Máy chủ trả lời nhưng từ chối."""
    def __init__(self, code, body, headers=None): super().__init__(f"HTTP {code}: {hide(body)[:300]}"); self.code, self.body, self.headers = code, body, headers or {}
class Lost(Exception):
    """Mất mạng, hoặc máy chủ hỏng liên tục."""


def hide(s): return re.sub(r"(AIza|AQ\.|ghp_|github_pat_|sk-)[A-Za-z0-9_\-.]{6,}", r"\1…", str(s))


class Net:
    AGENT = "ai-top-100-live/1.0"

    def __init__(self, sleep=time.sleep, tries=3, timeout=60): self.sleep, self.tries, self.timeout, self.sent = sleep, tries, timeout, 0
    clock = staticmethod(time.monotonic)

    def call(self, url, params=None, body=None, headers=None, timeout=None, tries=None):
        """Trả về (mã, đầu trả lời, nội dung). 304 là câu trả lời hợp lệ (chưa có gì mới)."""
        if params: url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
        h = {"User-Agent": self.AGENT, "Accept-Encoding": "gzip", **(headers or {})}; data = None
        if body is not None: data = json.dumps(body, ensure_ascii=False).encode(); h["Content-Type"] = "application/json"
        why = ""; tries = tries or self.tries
        for n in range(tries):
            if n: self.sleep(min(30, 2 ** n))
            self.sent += 1
            try:
                with urllib.request.urlopen(urllib.request.Request(url, data, h), timeout=timeout or self.timeout) as r: return r.status, dict(r.headers), text(r.read(), r.headers)
            except urllib.error.HTTPError as e:
                if e.code == 304: return 304, dict(e.headers), ""
                b = text(e.read(), e.headers)
                if e.code in (500, 502, 503, 504, 408) and n + 1 < tries: why = f"HTTP {e.code}"; continue
                raise Refused(e.code, b, dict(e.headers)) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e: why = f"{type(e).__name__}: {hide(getattr(e, 'reason', e))}"
        raise Lost(why)

    def json(self, *a, **k):
        code, h, t = self.call(*a, **k)
        try: return code, h, json.loads(t) if t else {}
        except ValueError: raise Lost("máy chủ trả lời không đúng dạng JSON") from None


def text(b, h):
    if (h.get("Content-Encoding") or "").lower() == "gzip": b = gzip.decompress(b)
    return b.decode("utf-8", "replace")

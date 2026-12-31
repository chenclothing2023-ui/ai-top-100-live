"""Repo được nhắc trong mô tả video: chỉ giữ repo có thật trên GitHub, kèm vài chữ đầu của README. Không dùng AI."""
import re
from datetime import datetime

from .net import Lost, Refused

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
LINK = re.compile(r"github\.com/(?!(?:features|topics|orgs|sponsors|marketplace|settings|apps|search|collections|trending|login|about|pricing|enterprise|blog)/)(" + NAME.pattern + ")", re.I)


def names(descr):
    """Tên repo trong mô tả, không lặp, giữ thứ tự."""
    out = {}
    for x in LINK.findall(descr or ""):
        x = x.rstrip(".").removesuffix(".git")
        if NAME.fullmatch(x): out.setdefault(x.lower(), x)
    return list(out.values())[:4]


class Repos:
    def __init__(self, net, store, now, log): self.net, self.store, self.now, self.log, self.down = net, store, now, log, False

    def real(self, descr):
        """Repo không có thật thì README không tồn tại, nên bị bỏ qua thay vì được nhắc tới như thật."""
        out = []
        for n in names(descr):
            t = self.readme(n)
            if t: out.append({"name": n, "url": "https://github.com/" + n, "about": about(t)})
        return out

    def readme(self, name):
        if self.down: return ""
        k = "GitHub|" + name.lower(); old = self.store.cached(k)
        if old and (self.now - datetime.fromisoformat(old["at"])).total_seconds() < 24 * 7 * 3600: return old["body"]
        for f in ("README.md", "readme.md"):
            try: t = self.net.call(f"https://raw.githubusercontent.com/{name}/HEAD/{f}", timeout=20)[2]; self.store.keep(k, "", t[:6000], self.now); return t[:6000]
            except Refused as e:
                if e.code != 404: break
            except Lost: break
        else: self.store.keep(k, "", "", self.now); return ""
        self.down = True; self.log("GitHub không trả lời, lượt này dùng thông tin repo đã lưu"); return old["body"] if old else ""


def about(t):
    """Vài chữ đầu của README, bỏ ảnh, liên kết và ký hiệu trình bày."""
    t = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)|!\[[^\]]*\]\([^)]*\)|<!--.*?-->|<[^>]+>", " ", t, flags=re.S); t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    return re.sub(r"\s+", " ", re.sub(r"[#*`>|]+|-{3,}", " ", t)).strip()[:200]

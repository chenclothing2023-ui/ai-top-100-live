"""Xếp hạng, biến động, các bảng phụ và chống trùng. Biến động thứ hạng không bao giờ được cộng vào điểm."""
import re
import unicodedata
from datetime import timedelta

from .scoring import when

SIZE = 100
WINDOWS = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}


def order(items):
    """Đồng điểm thì xét lần lượt: chất lượng, độ tin cậy, mới hơn, rồi tới mã video, để thứ hạng luôn ổn định."""
    return sorted(items, key=lambda v: (-round(v["score"], 2), -round(v["q"], 2), -v["confidence"], -when(v["published"]).timestamp(), v["id"]))


def words(s): return {w for w in re.findall(r"[a-z0-9]+", unicodedata.normalize("NFD", s.lower())) if len(w) > 2 or w.isdigit()}


def alike(a, b):
    """0 tới 1: hai video giống nhau tới đâu, theo các ý chính đã rút ra và tiêu đề."""
    def j(x, y): return len(x & y) / len(x | y) if x and y else 0.0
    text = lambda v: words(" ".join(v.get("points", [])))
    return max(j(words(a["title"]), words(b["title"])) * (.9 if abs(a["seconds"] - b["seconds"]) <= max(20, .05 * a["seconds"]) else .6), j(text(a), text(b)))


def dedupe(items, same=.62, judged=()):
    """Nội dung trùng: giữ video xếp trên. judged là các cặp AI đã so trực tiếp và kết luận là trùng. Trả về (giữ, {bỏ: giữ thay})."""
    pairs = {frozenset(p) for p in judged}; keep, gone = [], {}
    for v in order(items):
        twin = next((k for k in keep if frozenset((k["id"], v["id"])) in pairs or alike(k, v) >= same), None)
        if twin: gone[v["id"]] = twin["id"]
        else: keep.append(v)
    return keep, gone


def change(prev, cur): return prev - cur


def moves(ranks, now, snaps, seen):
    """
    ranks: {id: hạng hiện tại}; snaps: hàm (mốc thời gian) -> {id: (hạng, điểm)} của bảng gần nhất trước mốc ấy, None nếu chưa có;
    seen: {id: lần đầu có mặt trong bảng}. Mỗi khoảng cho ra {"state": up|down|same|new|re|none, "by": số hạng, "score": đổi điểm}.
    """
    out = {i: {} for i in ranks}
    for name, back in WINDOWS.items():
        old = snaps(now - back, name)
        for i, r in ranks.items():
            if old is None: out[i][name] = {"state": "new" if name == "1h" else "none"}; continue
            if i in old:
                by = change(old[i][0], r); out[i][name] = {"state": "up" if by > 0 else "down" if by < 0 else "same", "by": abs(by)}
            else: out[i][name] = {"state": "re" if i in seen and when(seen[i]) < now - back else "new"}
    return out


def gone(ranks, old):
    """Các video vừa rời bảng, kèm hạng cũ."""
    return [{"id": i, "was": r[0]} for i, r in sorted((old or {}).items(), key=lambda x: x[1][0]) if i not in ranks]


def boards(rows, now):
    """Các bảng phụ, mỗi bảng là danh sách mã video. rows đã xếp hạng và có 'moves'."""
    top = lambda f, n=10, key=None: [v["id"] for v in (sorted(filter(f, rows), key=key) if key else list(filter(f, rows)))[:n]]
    has = lambda t: lambda v: t in v["tags"].get("topics", [])
    move = lambda v: v["moves"]["24h"] if v["moves"]["24h"]["state"] in ("up", "down", "same") else v["moves"]["1h"]
    fresh = lambda v, h: now - when(v["published"]) <= timedelta(hours=h)
    return {
        "live": [v["id"] for v in rows],
        "must": top(lambda v: v["score"] >= 80 and v["confidence"] >= 75),
        "research": top(has("research"), SIZE), "agents": top(has("agents"), SIZE), "coding": top(has("coding"), SIZE),
        "howto": top(lambda v: v["format"] in ("tutorial", "tips", "repo") and v["criteria"]["U"] >= 50, SIZE),
        "interviews": top(lambda v: v["format"] == "interview", SIZE), "agi": top(has("agi"), SIZE),
        "risers": top(lambda v: move(v)["state"] == "up", key=lambda v: (-move(v)["by"], v["rank"])),
        "fallers": top(lambda v: move(v)["state"] == "down", key=lambda v: (-move(v)["by"], v["rank"])),
        "new": top(lambda v: v["moves"]["1h"]["state"] in ("new", "re") or v["moves"]["24h"]["state"] == "new", 20),
        "breaking": top(lambda v: fresh(v, 72) and v["shelf"] in ("news", "fast") and v["criteria"]["I"] >= 60, key=lambda v: (-v["criteria"]["I"], v["rank"])),
        "valuable": top(lambda v: True, key=lambda v: (-worth(v), v["rank"])),
    }


def worth(v):
    """Most Valuable: kiến thức thu được trên thời gian bỏ ra."""
    c = v["criteria"]; return .5 * c["K"] + .3 * c["T"] + .2 * c["U"]

"""Xếp hạng, chọn 10 video vào bảng, biến động và chống trùng. Biến động thứ hạng không bao giờ được cộng vào điểm."""
import re
import unicodedata
from datetime import timedelta

from .scoring import when

# "1h" là so với lượt cập nhật ngay trước. Tên giữ từ hồi bảng chạy mỗi giờ, để app bản cũ vẫn đọc được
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


def again(a, b):
    """Cùng một buổi nói chuyện đăng lại ở kênh khác: cùng khách chính, dài gần bằng nhau và đăng cách nhau không quá hai tuần."""
    return bool(a.get("key")) and a["key"] == b.get("key") and abs(a["seconds"] - b["seconds"]) <= max(20, .02 * a["seconds"]) and abs(when(a["published"]) - when(b["published"])) <= timedelta(days=14)


def dedupe(items, same=.62):
    """Nội dung trùng: giữ video xếp trên. Trả về (giữ, {bỏ: giữ thay})."""
    keep, gone = [], {}
    for v in order(items):
        twin = next((k for k in keep if again(k, v) or alike(k, v) >= same), None)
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


def choose(items, size, same, companies, seats, least):
    """
    Chọn video vào bảng từ danh sách đã bỏ trùng. Lấy từ điểm cao xuống, mỗi khách mời không quá `same` video. Công ty nào trong `companies` chưa có đủ `seats` chỗ
    mà có video từ `least` điểm trở lên thì được nhường chỗ của video thấp điểm nhất không phải đại diện duy nhất của công ty khác. Thứ hạng cuối cùng vẫn xếp theo điểm.
    """
    pick, n = [], {}
    def fits(v): return n.get(v["key"], 0) < same
    def add(v): pick.append(v); n[v["key"]] = n.get(v["key"], 0) + 1
    l = order(items)
    for v in l:
        if len(pick) < size and fits(v): add(v)
    for c in companies:
        for v in [v for v in l if v["company"] == c and v["score"] >= least and v not in pick]:
            have = {x: sum(p["company"] == x for p in pick) for x in companies}
            if have[c] >= seats: break
            if not fits(v): continue
            if len(pick) >= size:
                out = next((p for p in reversed(order(pick)) if have.get(p["company"], seats + 1) > seats), None)
                if out is None: break
                pick.remove(out); n[out["key"]] -= 1
            add(v)
    return order(pick)


def need(v, pick, size, same, companies, seats):
    """Điểm mà video v phải vượt qua để vào bảng; None là còn chỗ cho nó."""
    mine = [p["score"] for p in pick if p["key"] == v["key"] and p["id"] != v["id"]]
    if len(mine) >= same: return min(mine)
    if len(pick) < size or v["company"] in companies and sum(p["company"] == v["company"] and p["id"] != v["id"] for p in pick) < seats: return None
    return min(p["score"] for p in pick)

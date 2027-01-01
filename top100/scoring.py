"""Công thức chấm điểm V4.0. Chỉ có phép tính, không gọi mạng, để kiểm thử được từng con số."""
import math
from datetime import datetime

# Tỉ trọng theo việc AI chấm được tới đâu khi chỉ xem vài đoạn ngắn. Đo trên 108 lượt xem của 49 buổi phỏng vấn: dùng được vào việc là điều các lượt chấm đồng ý với nhau nhất,
# còn đúng hay sai thì gần như mỗi lượt nói một kiểu, vì nghe 30 giây không kiểm chứng được. Đời trước lại cho phần ấy nặng nhất (25 %).
WEIGHTS = {"A": .10, "K": .20, "I": .10, "N": .10, "U": .25, "E": .10, "T": .05, "O": .10}
NAMES = {
    "A": "Độ chính xác và bằng chứng", "K": "Giá trị kiến thức chuyên sâu", "I": "Tầm quan trọng với ngành AI", "N": "Tính mới của kiến thức",
    "U": "Khả năng ứng dụng thực tế", "E": "Chiều sâu chuyên môn", "T": "Hiệu quả thời gian xem", "O": "Tính độc lập và khách quan",
}
GAP = 10            # các lượt chấm lệch quá mức này thì bỏ lượt cao nhất và thấp nhất khi gộp tám tiêu chí
MIN_CONFIDENCE = 70 # độ tin cậy thấp hơn thì chưa vào bảng, phải chấm thêm
# Lỗi được phép trừ thẳng vào điểm xếp hạng, kèm mức trừ tối đa. Lỗi khác phải nằm trong điểm của tám tiêu chí.
PENALTIES = {"title_mismatch": 10, "reused": 10, "ads": 6, "hidden_ai": 6, "no_risk_note": 5}
PENALTY_NAMES = {"title_mismatch": "Tiêu đề hứa điều nội dung không có", "reused": "Lấy lại nội dung của người khác", "ads": "Quảng cáo chiếm nhiều thời gian",
                 "hidden_ai": "Dùng giọng hay hình do AI làm mà không nói", "no_risk_note": "Hướng dẫn việc rủi ro mà không cảnh báo"}
MAX_PENALTY = 20
# Kiến thức còn hữu ích một nửa sau bao nhiêu ngày
HALF_LIFE = {"news": 21, "fast": 180, "slow": 365, "timeless": 1460}


def clamp(x, lo=0.0, hi=100.0):
    x = float(x)
    if x != x: raise ValueError("điểm không phải là số")
    return max(lo, min(hi, x))


def quality(c):
    """Q = 0.10A + 0.20K + 0.10I + 0.10N + 0.25U + 0.10E + 0.05T + 0.10O"""
    return sum(w * clamp(c[k]) for k, w in WEIGHTS.items())


class Scale:
    """
    Đổi điểm AI chấm sang thang so sánh giữa các buổi phỏng vấn: buổi trung bình là 78, nhóm hay nhất là 99. Đường thẳng, nên buổi nào hay hơn vẫn hơn.
    Vì sao cần: AI được dặn chấm gắt, lại chỉ xem vài đoạn, nên điểm của hàng trăm buổi chen nhau trong vài điểm quanh 59. Để nguyên thì chất lượng trên giấy nặng 70 % mà chỉ quyết định 28 % thứ hạng, ngày đăng quyết định 52 %.
    Các mốc ghi cố định trong cau_hinh.json (scale), không tính lại mỗi giờ, để điểm không tự nhúc nhích khi danh sách dài ra.
    """
    def __init__(self, cfg=None):
        c = {"average": 50, "best": 100, "shown_average": 50, "shown_best": 100, "usual": {}, **(cfg or {})}
        self.a, self.mid = float(c["average"]), float(c["shown_average"]); self.gain = (c["shown_best"] - c["shown_average"]) / (c["best"] - c["average"]); self.top = float(c["shown_best"]); self.usual = c["usual"]
        if not self.gain > 0: raise ValueError("scale trong cau_hinh.json: mốc hay nhất phải cao hơn mốc trung bình")
    def __call__(self, q): return clamp(self.mid + (float(q) - self.a) * self.gain)
    def criteria(self, c, q):
        """Tám tiêu chí trên thang mới: mỗi tiêu chí so với mức thường gặp của chính nó ở các buổi phỏng vấn, rồi cùng nhích một mức sao cho tính theo công thức thì đúng bằng q."""
        base = {k: self.mid + x - self.usual.get(k, self.a) for k, x in c.items()}; lo, hi = -250.0, 250.0
        for _ in range(60):
            d = (lo + hi) / 2
            if quality({k: x + d for k, x in base.items()}) < q: lo = d
            else: hi = d
        return {k: round(clamp(x + hi), 1) for k, x in base.items()}


def rank_score(q, f, m, p, h=None, w=0.0):
    """
    R = MAX(0, MIN(100, (0.8 − w)Q + 0.1F + 0.1M + wH − P))
    H là sức hút (tỷ lệ lượt thích, lượt xem, lượt xem trực tiếp, bình luận), w là tỉ trọng đặt trong cau_hinh.json. Video không có số liệu thì không được lợi cũng không bị thiệt: phần w trả về cho Q.
    """
    if h is None: h = q
    return max(0.0, min(100.0, (.8 - w) * clamp(q) + .1 * clamp(f) + .1 * clamp(m) + w * clamp(h) - max(0.0, float(p))))


def popularity(stats, published, now, cfg):
    """
    H: sức hút 0–100. Tính theo bậc mười, vì hơn nhau một triệu hay hai triệu lượt xem không nói lên gì nhiều.
    Lượt xem: nửa theo tổng (1 triệu là đủ điểm), nửa theo mỗi ngày (30 nghìn là đủ điểm) để video mới không thua thiệt. Bình luận: 5 nghìn là đủ điểm. Người xem trực tiếp cùng lúc, lấy mức cao nhất đo được: 20 nghìn là đủ điểm.
    Tỷ lệ lượt thích trên lượt xem: 1 % là mức giữa của các buổi phỏng vấn, được 81 điểm; từ 2 % là đủ điểm; 0,1 % chỉ được 19 điểm. Nó không phụ thuộc kênh lớn hay nhỏ, và lộ ra những video nhiều lượt xem nhờ quảng cáo mà ít ai thích.
    Ít lượt xem thì tỷ lệ còn hên xui, nên coi như đã có sẵn 1.000 lượt xem ở mức giữa.
    Con số nào không có (không phát trực tiếp, tắt bình luận, ẩn lượt thích) thì chia lại tỉ trọng cho những con số còn lại.
    """
    if not stats or stats.get("views") is None: return None
    log = lambda n, full: 100 * min(1.0, math.log10(1 + max(0, n)) / math.log10(1 + full)); days = max(1.0, (now - published).total_seconds() / 86400)
    got = {"views": (log(stats["views"], 1e6) + log(stats["views"] / days, 3e4)) / 2}
    if stats.get("comments") is not None: got["comments"] = log(stats["comments"], 5e3)
    if stats.get("likes") is not None and stats["views"] > 0: r = (stats["likes"] + 10) / (stats["views"] + 1000); got["likes"] = 100 * max(0.0, min(1.0, math.log(r / .0005) / math.log(40)))
    if stats.get("live"): got["live"] = log(stats["live"], 2e4)
    total = sum(cfg.get(k, 0) for k in got)
    return round(sum(x * cfg.get(k, 0) for k, x in got.items()) / total, 1) if total else None


def tier(score):
    """Xếp hạng theo đúng con số hiện ra (một chữ số lẻ), để không có chuyện hiện 90,0 mà lại là hạng A."""
    s = round(score + 1e-9, 1)
    return "S" if s >= 90 else "A" if s >= 80 else "B" if s >= 70 else "C" if s >= 60 else "D" if s >= 50 else "F"


def panel(rounds):
    """Gộp các lượt chấm: lệch nhau không quá 10 điểm thì lấy trung bình. Lệch hơn thì ba lượt lấy lượt đứng giữa, từ bốn lượt trở lên bỏ lượt cao nhất và thấp nhất rồi lấy trung bình. Trả về (tiêu chí, cách tính)."""
    n = len(rounds); s = sorted(rounds, key=quality); how = "single" if n == 1 else "average"
    if n > 2 and quality(s[-1]) - quality(s[0]) > GAP: s = s[1:-1]; how = "median" if n == 3 else "trimmed"
    return {k: sum(clamp(c[k]) for c in s) / len(s) for k in WEIGHTS}, how


def flaws(votes):
    """Điểm phạt: mỗi lượt chấm nêu các lỗi nó thấy. Chỉ trừ lỗi mà ít nhất hai lượt và quá nửa số lượt cùng nêu, mỗi loại trừ một nửa mức tối đa."""
    items = []
    for k, most in PENALTIES.items():
        n = sum(k in x for x in votes)
        if n >= 2 and n * 2 > len(votes): items.append({"code": k, "points": round(most / 2, 1), "why": f"{n} trong {len(votes)} lượt chấm cùng nêu"})
    items.sort(key=lambda d: -d["points"]); return min(MAX_PENALTY, sum(d["points"] for d in items)), items


def freshness(kind, published, now, superseded=False):
    """F: còn hữu ích bao nhiêu ở thời điểm này. Tin tức nguội nhanh, bài giảng nền tảng nguội rất chậm."""
    days = max(0.0, (now - published).total_seconds() / 86400)
    f = 100 * .5 ** (days / HALF_LIFE.get(kind, HALF_LIFE["fast"]))
    return f * (.5 if superseded else 1)


def status(conf, doubt=False):
    """main: được vào bảng; wait: cần chấm thêm. Phải đủ tin cậy; còn ngờ (doubt: lỗi mới một lượt nêu, hay các lượt cãi nhau có phải người thật không) thì phải có thêm một lượt phân xử. Chưa ai xem vẫn được xếp hạng nếu học trò đoán đủ chắc."""
    return "main" if conf >= MIN_CONFIDENCE and not doubt else "wait"


def when(s): return datetime.fromisoformat(s.replace("Z", "+00:00"))

"""Công thức chấm điểm V2.0. Chỉ có phép tính, không gọi mạng, để kiểm thử được từng con số."""
import math
from datetime import datetime

WEIGHTS = {"A": .25, "K": .20, "I": .15, "N": .10, "U": .10, "E": .10, "T": .05, "O": .05}
NAMES = {
    "A": "Độ chính xác và bằng chứng", "K": "Giá trị kiến thức chuyên sâu", "I": "Tầm quan trọng với ngành AI", "N": "Tính mới của kiến thức",
    "U": "Khả năng ứng dụng thực tế", "E": "Chiều sâu chuyên môn", "T": "Hiệu quả thời gian xem", "O": "Tính độc lập và khách quan",
}
GAP = 10            # hai lượt chấm lệch quá mức này thì phải chấm lượt ba
MIN_CONFIDENCE = 70 # độ tin cậy thấp hơn thì chưa vào bảng, phải chấm thêm
# Lỗi được phép trừ thẳng vào điểm xếp hạng, kèm mức trừ tối đa. Lỗi khác phải nằm trong điểm của tám tiêu chí.
PENALTIES = {"title_mismatch": 10, "reused": 10, "ads": 6, "hidden_ai": 6, "no_risk_note": 5}
PENALTY_NAMES = {"title_mismatch": "Tiêu đề hứa điều nội dung không có", "reused": "Lấy lại nội dung của người khác", "ads": "Quảng cáo chiếm nhiều thời gian",
                 "hidden_ai": "Dùng giọng hay hình do AI làm mà không nói", "no_risk_note": "Hướng dẫn việc rủi ro mà không cảnh báo"}
MAX_PENALTY = 20
# Kiến thức còn hữu ích một nửa sau bao nhiêu ngày
HALF_LIFE = {"news": 21, "fast": 120, "slow": 365, "timeless": 1460}


def clamp(x, lo=0.0, hi=100.0):
    x = float(x)
    if x != x: raise ValueError("điểm không phải là số")
    return max(lo, min(hi, x))


def quality(c):
    """Q = 0.25A + 0.20K + 0.15I + 0.10N + 0.10U + 0.10E + 0.05T + 0.05O"""
    return sum(w * clamp(c[k]) for k, w in WEIGHTS.items())


def rank_score(q, f, m, p, h=None, w=0.0):
    """
    R = MAX(0, MIN(100, (0.8 − w)Q + 0.1F + 0.1M + wH − P))
    H là sức hút (lượt xem, lượt xem trực tiếp, bình luận), w là tỉ trọng đặt trong cau_hinh.json. Video không có số liệu thì không được lợi cũng không bị thiệt: phần w trả về cho Q.
    """
    if h is None: h = q
    return max(0.0, min(100.0, (.8 - w) * clamp(q) + .1 * clamp(f) + .1 * clamp(m) + w * clamp(h) - max(0.0, float(p))))


def popularity(stats, published, now, cfg):
    """
    H: sức hút 0–100. Tính theo bậc mười, vì hơn nhau một triệu hay hai triệu lượt xem không nói lên gì nhiều.
    Lượt xem: nửa theo tổng (3 triệu là đủ điểm), nửa theo mỗi ngày (100 nghìn là đủ điểm) để video mới không thua thiệt. Bình luận: 30 nghìn là đủ điểm. Người xem trực tiếp cùng lúc, lấy mức cao nhất đo được: 100 nghìn là đủ điểm.
    Con số nào không có (không phát trực tiếp, tắt bình luận) thì chia lại tỉ trọng cho những con số còn lại.
    """
    if not stats or stats.get("views") is None: return None
    log = lambda n, full: 100 * min(1.0, math.log10(1 + max(0, n)) / math.log10(1 + full)); days = max(1.0, (now - published).total_seconds() / 86400)
    got = {"views": (log(stats["views"], 3e6) + log(stats["views"] / days, 1e5)) / 2}
    if stats.get("comments") is not None: got["comments"] = log(stats["comments"], 3e4)
    if stats.get("live"): got["live"] = log(stats["live"], 1e5)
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


def match(tags, interests):
    """M: hợp với mối quan tâm khai trong cấu hình. Không dùng lịch sử xem của ai."""
    def hit(kind, most): return min(most, len(set(tags.get(kind, [])) & set(interests.get(kind, []))))
    return min(100.0, 40 + 12 * hit("topics", 3) + 8 * hit("companies", 2) + 8 * hit("people", 1))


def status(conf, n, spread, watched, doubt=False):
    """main: vào bảng; wait: cần chấm thêm. Phải được xem thật ít nhất một đoạn, đủ tin cậy, hai lượt lệch quá 10 điểm thì phải có lượt ba, và lỗi mới một lượt nêu (doubt) thì phải có lượt hai xác nhận hay bác bỏ."""
    return "main" if watched and conf >= MIN_CONFIDENCE and not (n == 2 and spread > GAP) and not (n == 1 and doubt) else "wait"


def when(s): return datetime.fromisoformat(s.replace("Z", "+00:00"))

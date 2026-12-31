"""Công thức chấm điểm V2.0. Chỉ có phép tính, không gọi mạng, để kiểm thử được từng con số."""
import math
from datetime import datetime

WEIGHTS = {"A": .25, "K": .20, "I": .15, "N": .10, "U": .10, "E": .10, "T": .05, "O": .05}
NAMES = {
    "A": "Độ chính xác và bằng chứng", "K": "Giá trị kiến thức chuyên sâu", "I": "Tầm quan trọng với ngành AI", "N": "Tính mới của kiến thức",
    "U": "Khả năng ứng dụng thực tế", "E": "Chiều sâu chuyên môn", "T": "Hiệu quả thời gian xem", "O": "Tính độc lập và khách quan",
}
GAP = 10            # hai lượt chấm lệch quá mức này thì phải chấm lượt ba
MIN_EVIDENCE = 60   # điểm bằng chứng thấp hơn thì không vào bảng chính
MIN_CONFIDENCE = 70 # độ tin cậy thấp hơn thì nằm ở danh sách chờ kiểm chứng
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


def needs_third(a, b): return abs(quality(a) - quality(b)) > GAP


def combine(a, b, c=None):
    """Hai lượt lệch không quá 10 điểm: lấy trung bình. Lệch hơn: phải có lượt ba, lấy lượt có Q đứng giữa. Trả về (tiêu chí, cách tính)."""
    if not needs_third(a, b): return {k: (clamp(a[k]) + clamp(b[k])) / 2 for k in WEIGHTS}, "average"
    if c is None: raise ValueError("lệch quá 10 điểm, cần lượt chấm thứ ba")
    return {k: clamp(sorted((a, b, c), key=quality)[1][k]) for k in WEIGHTS}, "median"


def penalty(defects):
    """Cộng điểm phạt. Mỗi loại lỗi tính một lần, và lỗi đã trừ trong tám tiêu chí (where khác 'P') thì không trừ nữa."""
    used, counted = {}, {d.get("code") for d in defects if d.get("where") in WEIGHTS}
    for d in defects:
        k = d.get("code")
        if d.get("where") != "P" or k not in PENALTIES or k in counted: continue
        p = clamp(d.get("points", 0), 0, PENALTIES[k])
        if p > 0 and p > used.get(k, {}).get("points", 0): used[k] = {"code": k, "points": round(p, 1), "why": str(d.get("why", ""))[:300]}
    items = sorted(used.values(), key=lambda d: -d["points"])
    return min(MAX_PENALTY, sum(d["points"] for d in items)), items


def freshness(kind, published, now, superseded=False):
    """F: còn hữu ích bao nhiêu ở thời điểm này. Tin tức nguội nhanh, bài giảng nền tảng nguội rất chậm."""
    days = max(0.0, (now - published).total_seconds() / 86400)
    f = 100 * .5 ** (days / HALF_LIFE.get(kind, HALF_LIFE["fast"]))
    return f * (.5 if superseded else 1)


def match(tags, interests):
    """M: hợp với mối quan tâm khai trong cấu hình. Không dùng lịch sử xem của ai."""
    def hit(kind, most): return min(most, len(set(tags.get(kind, [])) & set(interests.get(kind, []))))
    return min(100.0, 40 + 12 * hit("topics", 3) + 8 * hit("companies", 2) + 8 * hit("people", 1))


# insider: người trong cuộc kể việc của chính mình. Đáng tin hơn một câu không nguồn, nhưng chưa ai độc lập xác nhận
WORTH = {"supported": 1.0, "shown": .8, "firsthand": .7, "insider": .55, "unclear": .25, "contradicted": 0.0}


def evidence_score(coverage, claims):
    """Điểm bằng chứng 0–100: đã đọc bao nhiêu nội dung, bao nhiêu ý chính đối chiếu được, video có dẫn nguồn hay không."""
    if not claims: return round(100 * .3 * clamp(coverage, 0, 1), 1)
    v = sum(WORTH.get(c["verdict"], .25) for c in claims) / len(claims)
    s = sum(1 for c in claims if c.get("cited")) / len(claims)
    return round(100 * (.3 * clamp(coverage, 0, 1) + .5 * v + .2 * s), 1)


def confidence(coverage, claims, spread, evidence):
    """Độ tin cậy của kết quả (%). Các lượt chấm giống nhau chỉ chiếm 15 %, và không bao giờ kéo con số vượt xa bằng chứng: giống nhau không có nghĩa là đúng."""
    v = sum(WORTH.get(c["verdict"], .25) for c in claims) / len(claims) if claims else 0
    agree = 1 - min(1.0, spread / 20)
    return round(min(100 * (.30 * clamp(coverage, 0, 1) + .55 * v + .15 * agree), evidence + 10), 1)


def status(evidence, conf, material_error, preliminary):
    """main: bảng chính; wait: chờ kiểm chứng; low: thiếu bằng chứng; out: sai lệch trọng yếu; prelim: mới xem tiêu đề và mô tả."""
    if material_error: return "out"
    if preliminary: return "prelim"
    if evidence < MIN_EVIDENCE: return "low"
    return "main" if conf >= MIN_CONFIDENCE else "wait"


def when(s): return datetime.fromisoformat(s.replace("Z", "+00:00"))

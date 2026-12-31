"""
Đấu trường AI: mọi phép tính. Trọng số tiêu chí, hệ số thời gian, thắng hay hoà, Elo, ghép cặp Thụy Sĩ, chọn video vào kho thi đấu.
Không gọi mạng, không gọi AI, không đụng tới kho dữ liệu, để kiểm thử được từng con số.
"""
import copy
import math
import random

CONTENT = ("accuracy", "useful", "depth", "novel", "current", "clear") # sáu tiêu chí Gemini so sánh, đúng thứ tự trong mục "criteria" của câu trả lời
CROWD = ("views", "likes", "dislikes", "comments")                    # bốn chỉ số tương tác, so bằng mã nguồn, không hỏi AI
NAMES = {"accuracy": "Độ chính xác", "useful": "Giá trị hữu ích", "depth": "Chiều sâu phân tích", "novel": "Tính mới", "current": "Phù hợp hiện tại", "clear": "Khả năng truyền đạt",
         "views": "Lượt xem", "likes": "Lượt thích", "dislikes": "Lượt không thích", "comments": "Lượt bình luận"}

DEFAULT = {
    "on": False, "season": 1, "pool": 200, "leaders": 100, "elo": 1500, "k": 32, "rounds": 4, "official": 10, "bye": 1.0, "min_field": 16,
    "weights": {"accuracy": .24, "useful": .16, "depth": .12, "novel": .12, "current": .08, "clear": .08, "views": .05, "likes": .06, "dislikes": .04, "comments": .05},
    "engagement": False,                                # True: đưa chỉ số tương tác vào điểm. Chỉ bật khi YouTube đã cho phép dùng số liệu vào việc này
    "time": {"floor": .6, "gain": .4, "days": 30}, "win": 10,
    "batch": {"min": 5, "start": 8, "max": 10, "tokens": 12000}, # số trận mỗi câu hỏi
    "profile": {"clips": 3, "seconds": 30, "batch": 3, "low": 300, "high": 500, "fresh": 6, "enough": 90, "texts": 6}, # enough: AI đã xem từng này giây thì lập hồ sơ từ nhận xét cũ, sáu video một câu
    "budget": {"profile": .2, "match": .6, "check": .2}, "budget_build": {"profile": .45, "match": .4, "check": .15}, "calls_per_day": 500,
    "video_share": .3, "video_share_build": .65,        # phần thời lượng video miễn phí mỗi ngày dành cho đấu trường
    "recheck": {"near": 45, "edge": 10, "random": .07},  # chấm lại: cách ngưỡng thắng hoà không quá 45 điểm (đo thật: trận chênh dưới 55 điểm hay bị lật gấp đôi trận chênh lớn), trong 10 hạng quanh ngưỡng Top, và 7 % trận thường
    "seats": {"near": .3, "fresh": .3, "back": .1},     # phần chỗ tối thiểu của nhóm cạnh tranh
}


def settings(cfg):
    """Cấu hình đấu trường: giá trị mặc định, thay bằng những gì ghi trong cau_hinh.json. Con số vô lý thì báo lỗi ngay chứ không chạy với nó."""
    c = copy.deepcopy(DEFAULT)
    for k, v in (cfg.get("arena") or {}).items():
        if isinstance(v, dict) and isinstance(c.get(k), dict): c[k].update(v)
        else: c[k] = v
    def need(ok, why):
        if not ok: raise ValueError("cấu hình đấu trường: " + why)
    need(set(c["weights"]) == set(CONTENT + CROWD), "thiếu hoặc thừa tiêu chí"); need(all(x >= 0 for x in c["weights"].values()) and abs(sum(c["weights"].values()) - 1) < 1e-6, "trọng số phải cộng lại bằng 1")
    need(sum(c["weights"][k] for k in CONTENT) > 0, "nhóm nội dung phải có trọng số"); need(0 < c["leaders"] <= c["pool"], "nhóm dẫn đầu phải nằm trong kho thi đấu"); need(isinstance(c["season"], int) and c["season"] >= 1, "mùa giải phải là số nguyên dương"); need(c["k"] > 0 and c["rounds"] >= 1 and c["official"] >= 1, "K, số vòng và số trận tối thiểu phải dương")
    need(c["time"]["floor"] > 0 and c["time"]["gain"] >= 0 and c["time"]["days"] > 0, "hệ số thời gian phải dương"); need(0 <= c["win"] < 100, "ngưỡng thắng phải từ 0 tới 100"); need(1 <= c["batch"]["min"] <= c["batch"]["max"], "số trận mỗi câu hỏi")
    for k in ("budget", "budget_build"): need(abs(sum(c[k].values()) - 1) < 1e-6 and set(c[k]) == {"profile", "match", "check"}, f"{k} phải cộng lại bằng 1")
    return c


# ---- Một trận đấu
def age_days(published, now): return max(0.0, (now - published).total_seconds() / 86400)
def time_factor(days, c): return c["time"]["floor"] + c["time"]["gain"] / (1 + max(0.0, days) / c["time"]["days"])


def crowd_votes(a, b, c, slack=1.1):
    """So chỉ số tương tác của hai video: 1 là A hơn, 0 là B hơn, 0,5 là ngang (chênh dưới 10 %). Chỉ số nào thiếu ở một bên thì bỏ cho cả hai. Chưa được phép dùng số liệu để chấm điểm thì trả về rỗng."""
    if not c["engagement"]: return {}
    out = {}; a, b = a or {}, b or {}
    for k in CROWD:
        x, y = a.get(k), b.get(k)
        if x is None or y is None: continue
        v = .5 if max(x, y) + 1 <= (min(x, y) + 1) * slack else 1.0 if x > y else 0.0
        out[k] = 1 - v if k == "dislikes" else v # càng ít lượt không thích càng tốt
    return out


def shares(weights, crowd):
    """Trọng số thật của trận này: phần của chỉ số tương tác không dùng được chia lại cho nhóm nội dung, theo đúng tỉ lệ của nhóm."""
    used = {k: weights[k] for k in crowd}; body = sum(weights[k] for k in CONTENT); full = 1 - sum(used.values())
    return {**{k: weights[k] * full / body for k in CONTENT}, **used}


def final(votes, crowd, ta, tb, c):
    """
    votes: sáu số từ 0 (B hơn) tới 1 (A hơn), theo thứ tự CONTENT; chấm hai lần thì là trung bình hai lần. crowd: kết quả crowd_votes. ta, tb: hệ số thời gian.
    Trả về điểm thô, điểm cuối trên thang 100 và kết quả của A: 1 thắng, 0,5 hoà, 0 thua.
    """
    w = shares(c["weights"], crowd); s = {**dict(zip(CONTENT, votes)), **crowd}; sa = sum(w[k] * s[k] for k in w); sb = 1 - sa; x, y = sa * ta, sb * tb; fa = 100 * x / (x + y); fb = 100 - fa; gap = round(fa - fb, 9)
    return {"sa": 100 * sa, "sb": 100 * sb, "fa": fa, "fb": fb, "gap": gap, "result": 1.0 if gap >= c["win"] and gap > 0 else 0.0 if -gap >= c["win"] and gap < 0 else .5}


def expected(a, b): return 1 / (1 + 10 ** ((b - a) / 400))
def elo(a, b, result, k=32):
    """(Elo mới của A, Elo mới của B, mức đổi). Tổng Elo của hai bên không bao giờ đổi."""
    d = k * (result - expected(a, b)); return a + d, b - d, d


# ---- Ghép cặp Thụy Sĩ
def pair(players, met, first, seed, old=()):
    """
    Ghép một vòng. players: [{"id", "points", "elo", "bye"}]; met: các cặp (frozenset) đã gặp nhau trong giải này, tuyệt đối không lặp; old: các cặp từng gặp ở giải trước, chỉ tránh khi có người khác tương đương.
    Vòng đầu ghép theo Elo gần nhau. Từ vòng hai ghép trong nhóm cùng điểm Swiss trước, trong nhóm thì Elo gần nhau trước. Trả về (các cặp, những video được miễn đấu).
    """
    luck = random.Random(seed); order = list(players); luck.shuffle(order); order.sort(key=lambda p: (-p["elo"],) if first else (-p["points"], -p["elo"])); byes = []; met = set(met); old = set(old)
    if len(order) % 2: # lẻ người: miễn đấu cho video điểm thấp nhất chưa từng được miễn trong giải
        out = next((p for p in reversed(order) if not p.get("bye")), order[-1]); order.remove(out); byes.append(out["id"])
    left = [p["id"] for p in order]; pts = {p["id"]: 0 if first else p["points"] for p in order}; pairs = []; key = lambda a, b: frozenset((a, b))
    while left:
        a = left.pop(0); near = [b for b in left if key(a, b) not in met]
        if not near: pairs.append((a, None)); continue
        same = [b for b in near[:8] if pts[b] == pts[near[0]]]; b = next((b for b in same if key(a, b) not in old), near[0]); left.remove(b); pairs.append((a, b))
    lone = [a for a, b in pairs if b is None]; pairs = [p for p in pairs if p[1] is not None]
    while len(lone) >= 2: # những người cuối chỉ còn gặp lại đối thủ cũ: đổi chéo với một cặp đã ghép, gần nhất trước
        p, q = lone.pop(), lone.pop(); hit = False
        for n in range(len(pairs) - 1, -1, -1):
            x, y = pairs[n]
            for u, v in ((x, y), (y, x)):
                if key(p, u) not in met and key(q, v) not in met: pairs[n:n + 1] = [(u, p), (v, q)]; hit = True; break
            if hit: break
        if not hit: byes += [p, q] # giải quá ít người, đã gặp nhau hết
    return pairs, byes + lone


# ---- Kho thi đấu
def standing(items): return sorted(items, key=lambda v: (-round(v["elo"], 6), -v["games"], -v["w"], v["id"]))


def active(items, c):
    """
    Chọn khoảng 200 video cho giải tới. items: mọi video đã có hồ sơ [{"id", "elo", "games", "w", "hope", "on"}], hope là mức đáng xem đoán trước, on là đang ở trong kho.
    Nhóm dẫn đầu giữ chỗ. Nhóm cạnh tranh gồm: video chưa đủ trận, video mới có tiềm năng, video sát ngưỡng Top 100, và video cũ điểm cao đã nghỉ được gọi lại.
    """
    done = standing([v for v in items if v["games"] >= c["official"]]); lead = done[:c["leaders"]]; rest = done[c["leaders"]:]; seats = c["pool"] - len(lead); edge = max(1, round(c["leaders"] * c["seats"]["near"]))
    group = {"open": sorted((v for v in items if 0 < v["games"] < c["official"]), key=lambda v: (-v["games"], -v["elo"], v["id"])), "fresh": sorted((v for v in items if not v["games"]), key=lambda v: (-v["hope"], v["id"])),
             "near": rest[:edge], "back": [v for v in rest[edge:] if not v["on"]]}
    out, taken = [], set()
    def take(l, n):
        for v in l:
            if n <= 0 or len(out) >= seats: return
            if v["id"] not in taken: taken.add(v["id"]); out.append(v); n -= 1
    for k in ("near", "fresh", "back"): take(group[k], round(seats * c["seats"][k])) # mỗi nhóm có phần tối thiểu, không nhóm nào bị bỏ đói
    for l in (group["open"], group["fresh"], group["near"], rest, group["back"]): take(l, seats)
    return [v["id"] for v in lead + out]


def edge(ra, rb, c): return min(abs(r - c["leaders"] - .5) for r in (ra, rb))


def recheck(m, c, luck):
    """Có cần trọng tài thứ hai không, và vì sao. m: {"gap", "clash", "ra", "rb"}. Thứ tự ưu tiên khi ngân sách không đủ: random (để số đo luôn khách quan), clash, near, edge."""
    if luck < c["recheck"]["random"]: return "random"
    if m["clash"]: return "clash"
    if abs(abs(m["gap"]) - c["win"]) <= c["recheck"]["near"]: return "near"
    if edge(m["ra"], m["rb"], c) <= c["recheck"]["edge"]: return "edge"
    return ""


def moves(new, old, alive):
    """Biến động hạng. Hạng cũ được đánh số lại sau khi bỏ những video không còn xem được, nên một video bị xoá không làm các video sau nó "tăng hạng". old None: chưa có lịch sử."""
    if old is None: return {i: None for i in new}
    was = {i: n for n, i in enumerate((i for i in sorted(old, key=old.get) if i in alive), 1)}
    return {i: was[i] - r if i in was else "new" for i, r in new.items()}


def tokens(t):
    """Ước lượng số token: chữ Anh khoảng 4 ký tự một token, chữ có dấu tiếng Việt tốn hơn."""
    n = sum(ord(ch) > 127 for ch in t); return math.ceil((len(t) - n) / 4.1 + n * .9)

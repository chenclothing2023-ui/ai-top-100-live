"""
Học trò: một mô hình nhỏ chạy ngay trên máy chủ, không tốn token. Nó học từ mọi lượt AI đã chấm để đoán trước điểm chất lượng Q, và biết mình đoán sai cỡ nào.
Điều nó đoán được ghép với các lượt AI đã xem thành điểm chất lượng (blend). Nhờ vậy buổi nào cũng xếp hạng được ngay, không phải đợi Gemini, và Gemini chỉ cần xem một lượt những buổi lọt bảng.
Càng nhiều video đã chấm thì đoán càng sát. Số đo sai số luôn lấy từ những video nó CHƯA được thấy khi học.
"""
import math
import re
from collections import defaultdict

FAIR = 5.0 # điểm hiện ra được coi là đúng khi cách điểm thật của hội đồng AI không quá chừng này
SURE = 4.0 # học trò không bao giờ được tự nhận là sai ít hơn chừng này. Đo thật: 3 tới 5 đều cho điểm ghép sát như nhau


def phi(x): return .5 * (1 + math.erf(x / math.sqrt(2)))


def solve(A, b):
    """Nghiệm của A x = b cho nhiều vế phải, với A đối xứng xác định dương (khử Cholesky). b: danh sách các cột."""
    n = len(A); L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        Li = L[i]
        for j in range(i + 1):
            s = A[i][j] - sum(map(float.__mul__, Li[:j], L[j][:j]))
            Li[j] = math.sqrt(max(s, 1e-12)) if i == j else s / L[j][j]
    T = [[L[j][i] for j in range(i + 1, n)] for i in range(n)]; out = []
    for c in b:
        y = []
        for i in range(n): y.append((c[i] - sum(map(float.__mul__, L[i][:i], y))) / L[i][i])
        x = [0.0] * n
        for i in reversed(range(n)): x[i] = (y[i] - sum(map(float.__mul__, T[i], x[i + 1:]))) / L[i][i]
        out.append(x)
    return out


WORD = re.compile(r"[a-z][a-z0-9.+-]{2,}")
def features(v, t, h, x=None):
    """Những gì biết được mà không tốn token: kết quả sàng tiêu đề, độ dài, tuổi, sức hút, kênh, vài chữ trong tiêu đề. t: kết quả sàng. h: sức hút 0–100 hoặc None. x: điểm AI khác chấm từ chữ, đã trừ mức quen cho của nó, hoặc None."""
    m = max(.5, v["seconds"] / 60); f = {"": 1.0, "k": (t.get("k", 50) - 50) / 20, "i": (t.get("i", 50) - 50) / 20, "u": (t.get("u", 50) - 50) / 20, "hype": (t.get("hype", 20) - 20) / 20, "dài": (math.log(m) - 2.7) / 1.2, "rất ngắn": 1.0 * (m < 3), "h": ((h if h is not None else 50) - 50) / 15, "không h": 1.0 * (h is None), "chữ": max(-3.0, min(3.0, (x or 0) / 10)), "không chữ": 1.0 * (x is None)}
    f["f:" + t.get("format", "other")] = 1.0
    for x in t.get("topics", [])[:4]: f["t:" + x] = .7
    if (t.get("guest") or "").strip(): f["khách"] = 1.0
    if re.search(r"^\W{0,3}\d{1,2}:\d{2}", v["descr"] or "", re.M): f["có mục lục"] = .7
    f["c:" + (v["channel"] or "")] = 1.0
    for w in set(WORD.findall(v["title"].lower())): f["w:" + w] = .4
    return f


class Student:
    """Hồi quy có kìm hãm (ridge). rows: [(đặc điểm, Q trung bình của các lượt AI, số lượt)]. noise: phương sai của một lượt chấm."""
    def __init__(self, rows, noise):
        self.n = len(rows); self.noise = noise; self.mean = sum(q for _, q, _ in rows) / self.n if rows else 60.0; self.w = {}; self.sd = 8.0; self.err = self.corr = None; self.loo = []
        if self.n < 25: # ít mẫu quá thì chỉ biết mức trung bình, và nói rõ là chưa biết gì hơn
            if self.n >= 5: self.sd = max(4.0, math.sqrt(sum((q - self.mean) ** 2 for _, q, _ in rows) / (self.n - 1)))
            return
        times = defaultdict(int)
        for f, _, _ in rows:
            for k in f: times[k] += 1
        keep = sorted((k for k, c in times.items() if c >= 3 and k), key=lambda k: -times[k])[:180]; at = {k: i for i, k in enumerate(keep)}; d = len(keep)
        X = [[(at[k], x) for k, x in f.items() if k in at and x] for f, _, _ in rows]; Y = [q - self.mean for _, q, _ in rows]
        G = [[0.0] * d for _ in range(d)]; g = [0.0] * d
        for x, y in zip(X, Y):
            for i, a in x:
                g[i] += a * y; r = G[i]
                for j, b in x: r[j] += a * b
        best = None
        for lam in (3.0, 10.0, 30.0, 100.0, 300.0): # mức kìm hãm nào đoán sát nhất trên video chưa thấy thì dùng
            A = [r[:] for r in G]
            for i in range(d): A[i][i] += lam
            inv = solve(A, [[1.0 * (i == j) for i in range(d)] for j in range(d)]); w = [sum(map(float.__mul__, r, g)) for r in inv]; loo = []
            for x, y in zip(X, Y): # sai số khi bỏ chính video đó ra khỏi bài học, tính thẳng bằng công thức
                hat = 1 / self.n + sum(a * b * inv[i][j] for i, a in x for j, b in x); p = sum(a * w[i] for i, a in x); loo.append(y - (y - p) / max(.05, 1 - hat))
            mse = sum((y - p) ** 2 for y, p in zip(Y, loo)) / self.n
            if best is None or mse < best[0]: best = (mse, w, loo)
        mse, w, loo = best; self.w = dict(zip(keep, w)); self.err = math.sqrt(mse); self.loo = [p + self.mean for p in loo]
        flat = sum(y * y for y in Y) / (self.n - 1) # không hơn cách đoán bừa bằng mức trung bình thì nhận là chưa học được gì
        if mse >= flat: self.w = {}; mse = flat; self.err = math.sqrt(flat); self.loo = [(self.mean * self.n - q) / (self.n - 1) for _, q, _ in rows]
        self.corr = corr(self.loo, [q for _, q, _ in rows]); self.sd = math.sqrt(max(SURE ** 2, mse - noise * sum(1 / max(1, k) for _, _, k in rows) / self.n))

    def guess(self, f): return max(0.0, min(100.0, self.mean + sum(self.w.get(k, 0.0) * x for k, x in f.items())))


def corr(a, b):
    n = len(a)
    if n < 3: return 0.0
    x, y = sum(a) / n, sum(b) / n; u = sum((p - x) ** 2 for p in a); w = sum((q - y) ** 2 for q in b)
    return sum((p - x) * (q - y) for p, q in zip(a, b)) / math.sqrt(u * w) if u > 0 and w > 0 else 0.0


def habits(rounds):
    """Thói quen của từng giám khảo: mô hình này hay cho cao hơn hay thấp hơn mức chung bao nhiêu điểm trên cùng một video. Ít mẫu thì chỉ chỉnh một phần. rounds: {video: [(giám khảo, Q)]}"""
    b = defaultdict(float); many = [r for r in rounds.values() if len({j for j, _ in r}) > 1]
    for _ in range(12):
        s = defaultdict(float); n = defaultdict(int)
        for r in many:
            mid = sum(q - b[j] for j, q in r) / len(r)
            for j, q in r: s[j] += q - mid; n[j] += 1
        b = defaultdict(float, {j: s[j] / (n[j] + 4) for j in s})
        if b: # chỉ so được giám khảo với nhau, nên giữ mức chung của cả hội đồng đứng yên
            c = sum(b[j] * n[j] for j in b) / sum(n[j] for j in b); b = defaultdict(float, {j: x - c for j, x in b.items()})
    return {j: round(max(-15.0, min(15.0, x)), 2) for j, x in b.items()}


def level(texts, weight=20):
    """Điểm chấm từ chữ của mỗi video, tính theo độ lệch so với mức quen cho của chính AI đã chấm, vì mỗi AI rộng hay chặt một kiểu. texts: {video: (AI, Q)}."""
    if not texts: return {}
    by = defaultdict(list); all_ = sum(q for _, q in texts.values()) / len(texts)
    for m, q in texts.values(): by[m].append(q)
    mid = {m: (sum(l) + weight * all_) / (len(l) + weight) for m, l in by.items()}; return {i: q - mid[m] for i, (m, q) in texts.items()}


def scatter(rounds, start=25.0, weight=12):
    """Phương sai của một lượt chấm: cùng một video, hai lượt độc lập khác nhau cỡ nào. Chưa đủ mẫu thì tựa vào số đã đo sẵn (start)."""
    s, n = 0.0, 0
    for r in rounds.values():
        if len(r) > 1: m = sum(r) / len(r); s += sum((q - m) ** 2 for q in r); n += len(r) - 1
    return (s + start * weight) / (n + weight), n


def blend(qs, guess, sd, noise):
    """
    Ghép điểm các lượt AI xem với điều học trò đoán khi chưa thấy điểm của chính video này. Mỗi bên nặng bao nhiêu là do sai số đo được của nó: một lượt xem thường sai cỡ tám điểm, học trò cỡ bốn.
    Trả về (điểm ghép, xác suất điểm ấy cách điểm thật của hội đồng AI không quá năm điểm, khoảng sai số ± ở mức 80 %, học trò nặng mấy phần).
    Đo trên 105 video được xem nhiều lần, so với các lượt xem khác: bình phương sai số của một lượt xem đứng một mình là 60, ghép với học trò còn 9. Vì vậy thường chỉ cần xem một lượt.
    """
    n = len(qs); own = noise # chưa có lượt nào thì điểm là điều học trò đoán
    if n > 1: m = sum(qs) / n; own = (noise * 6 + sum((q - m) ** 2 for q in qs)) / (6 + n - 1) # chính video này làm các lượt lệch nhau nhiều thì sai số của nó cũng lớn hơn
    look, prior = n / own, 1 / sd ** 2; s = math.sqrt(1 / (look + prior)); mid = (sum(qs) / own + guess * prior) * s * s
    return mid, round(100 * (2 * phi(FAIR / s) - 1), 1), round(1.2816 * s, 1), prior * s * s

"""Ghi các tệp JSON cho app và trang web. Ghi ra tệp tạm rồi mới đổi tên, nên người đọc không bao giờ gặp tệp viết dở."""
import json
import os
import shutil
from datetime import timedelta

from . import scoring as S
from .hours import coming, pacific, renew
from .judge import TOPICS

VERSION = 1
CARD = ("id", "title", "channel", "thumb", "seconds", "published", "lang", "format", "shelf", "tags", "score", "tier", "q", "f", "m", "h", "stats", "penalty", "confidence", "margin", "watched", "headline", "use", "company")
FULL = ("criteria", "penalties", "looks", "coverage", "repos", "judged", "status")
EMPTY = {"evidence": 0, "reasons": {}, "claims": [], "summary": "", "learn": [], "watch": [], "skip": [], "ads": 0, "superseded": False, "material_error": False} # app bản cũ cần có đủ các mục này


def write(path, d):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True); tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf8") as f: json.dump(d, f, ensure_ascii=False, separators=(",", ":")); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def trouble(data, now, why):
    """Lượt này hỏng: bảng cũ giữ nguyên, chỉ ghi lại là đã thử và vì sao chưa được."""
    p = os.path.join(data, "trang-thai.json"); old = {}
    try:
        with open(p, encoding="utf8") as f: old = json.load(f)
    except (OSError, ValueError): pass
    write(p, {**old, "v": VERSION, "ok": False, "tried": now.isoformat(), "why": why[:300]})


def tokens(store, now, run):
    """Token của TOP 10: hôm nay đã dùng bao nhiêu trong phần được chia, và mỗi ngày của hai tuần gần nhất."""
    day = {}
    for r in store.q("select * from study where at > ? order by at", (now - timedelta(days=14)).isoformat()):
        d = json.loads(r["json"]); t = day.setdefault(pacific(S.when(r["at"])), [0, 0]); t[0] += d["in"] + d["out"]; t[1] += d["new"] + d["again"]
    return {"used": run.ai.tokens_used(), "cap": run.ai.cap, "share": run.ai.share, "other": {"tokens": int(store.used(run.ai.day, "token:khac")), "calls": int(store.used(run.ai.day, "khac"))}, "days": [{"day": k, "tokens": t, "looks": n} for k, (t, n) in day.items()]}


def rounds(r):
    """Các lượt chấm, kèm điều học trò đoán, để người xem thấy điểm cuối từ đâu ra."""
    return [*r["looks"], {"a": None, "b": None, "sec": 0, "note": "Đoán từ tiêu đề, mô tả, kênh, khách mời, sức hút và những video đã chấm.", "q": r["thought"], "judge": f"Máy đoán trước, nặng {round(100 * r['weight'])} % trong điểm chất lượng"}]


def publish(data, store, cfg, now, rows, bad, run):
    board = {b["video"]: b for b in store.q("select * from board")}; keep = set(); w = cfg.get("popularity", {}).get("weight", 0); ids = [r["id"] for r in rows]
    def card(r): b = board[r["id"]]; return {k: r[k] for k in CARD} | {"evidence": 0, "n": len(r["looks"]), "rank": r["rank"], "moves": r["moves"], "best": b["best"], "best_at": b["best_at"], "hours": round(b["hours"], 1), "since": b["first_in"]}
    for r in rows:
        d = card(r) | EMPTY | {k: r[k] for k in FULL} | {"looks": rounds(r), "check": {"rounds": [{"q": x["q"]} for x in r["looks"]], "spread": round(max(x["q"] for x in rounds(r)) - min(x["q"] for x in rounds(r)), 1), "how": "average", "guess": round(r["weight"], 3), "notes": [], "against": "", "pairs": []}, "verified": r["judged"], "better": None, "history": store.history(r["id"], now),
            "scores": [[x["at"], x["q"], x["conf"], x["why"]] for x in store.q("select * from score_log where video = ? order by at", r["id"])][-40:], "same_as_this": [i for i, k in run.twins.items() if k == r["id"]]}
        write(os.path.join(data, "video", r["id"] + ".json"), {"v": VERSION, "updated": now.isoformat(), **d}); keep.add(r["id"] + ".json")
    nxt = coming(now, cfg["daily_at"]); one = lambda sql: store.one("select count(*) n from videos" + sql)["n"]
    write(os.path.join(data, "bang.json"), {"v": VERSION, "updated": now.isoformat(), "next": nxt.isoformat(), "every": 1440, "tz": "Asia/Ho_Chi_Minh", "size": run.board["size"], "companies": list(cfg["companies"]), "token": tokens(store, now, run), "rest": renew(now).isoformat() if run.ai.dry() else None,
        "counts": {"seen": one(""), "main": len(rows), "wait": len(run.pool) - len(run.keep), "queue": one(" where state = 'new'"), "scored": sum(bool(r["looks"]) for r in run.table.values()), "same": len(run.twins), "fit": len(run.pool)},
        "names": {"criteria": S.NAMES, "weights": S.WEIGHTS, "topics": TOPICS, "formats": {"interview": "Phỏng vấn"}, "penalties": S.PENALTY_NAMES}, "formula": {"q": round(.8 - w, 3), "f": .1, "m": .1, "h": w}, "scale": {"average": run.scale.mid, "best": run.scale.top}, "videos": [card(r) for r in rows],
        "boards": {"live": ids, "interviews": ids} | {k: [] for k in ("must", "research", "agents", "coding", "howto", "agi", "risers", "fallers", "new", "breaking", "valuable")}, "wait": [], "guess": [], "out": [], "learn": None}) # các mục trống để app bản cũ vẫn mở được bảng
    write(os.path.join(data, "trang-thai.json"), {"v": VERSION, "ok": True, "updated": now.isoformat(), "next": nxt.isoformat(), "tried": now.isoformat(), "why": "; ".join(bad)[:300]})
    folder = os.path.join(data, "video")
    if os.path.isdir(folder):
        for f in os.listdir(folder):
            if f not in keep: os.remove(os.path.join(folder, f))
    for p in ("dau-truong.json", "dau-truong"): # phần đăng của đấu trường đã bỏ
        p = os.path.join(data, p); shutil.rmtree(p) if os.path.isdir(p) else os.path.exists(p) and os.remove(p)

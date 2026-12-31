"""Ghi các tệp JSON cho app và trang web. Ghi ra tệp tạm rồi mới đổi tên, nên người đọc không bao giờ gặp tệp viết dở."""
import json
import os
from datetime import timedelta

from . import ranking as R
from . import scoring as S
from .judge import FORMATS, TOPICS

VERSION = 1
CARD = ("id", "title", "channel", "thumb", "seconds", "published", "lang", "format", "shelf", "tags", "score", "tier", "q", "f", "m", "h", "stats", "penalty", "confidence", "margin", "watched", "headline")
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


def better(r, rows):
    """Video thay thế đáng xem hơn: cùng chủ đề, nội dung gần nhất và điểm cao hơn."""
    near = sorted(((R.alike(r, x), x["score"], x["id"]) for x in rows if x["id"] != r["id"] and x["score"] > r["score"] and set(x["tags"]["topics"]) & set(r["tags"]["topics"])), reverse=True)
    return near[0][2] if near and near[0][0] >= .05 else None


def progress(store, now):
    """Đường học của AI: số đo của lượt này và mỗi ngày một điểm trong 60 ngày gần nhất."""
    day = {}; last = None
    for r in store.q("select * from study order by at"):
        d = last = json.loads(r["json"]) | {"at": r["at"]}; t = day.setdefault(r["at"][:10], {"new": 0, "looks": 0, "tokens": 0, "seconds": 0})
        for k, n in (("new", d["new"]), ("looks", d["new"] + d["again"] + d["audit"]), ("tokens", d["in"] + d["out"]), ("seconds", d["seconds"])): t[k] += n
        t.update({k: d[k] for k in ("noise", "err", "corr", "learned", "reliable", "each")})
    return last and last | {"days": [{"day": k, **t} for k, t in list(day.items())[-60:]]}


def publish(data, store, cfg, now, rows, wait, out, twins, bad, run):
    board = {b["video"]: b for b in store.q("select * from board")}; seen = store.one("select count(*) n from videos")["n"]; keep = set()
    def card(r):
        c = {k: r[k] for k in CARD} | {"evidence": 0, "n": len(r["looks"])}
        if "rank" in r: b = board[r["id"]]; c.update(rank=r["rank"], moves=r["moves"], best=b["best"], best_at=b["best_at"], hours=round(b["hours"], 1), since=b["first_in"])
        return c
    wait = R.order(wait)[:60]
    for r in rows + wait:
        d = card(r) | EMPTY | {k: r[k] for k in FULL} | {"check": {"rounds": [{"q": x["q"]} for x in r["looks"]], "spread": r["spread"], "how": r["how"], "notes": [], "against": "", "pairs": []}, "verified": r["judged"]}
        d["better"] = better(r, rows); d["history"] = store.history(r["id"], now); d["scores"] = [[x["at"], x["q"], x["conf"], x["why"]] for x in store.q("select * from score_log where video = ? order by at", r["id"])][-40:]
        d["same_as_this"] = [i for i, k in twins.items() if k == r["id"]]; write(os.path.join(data, "video", r["id"] + ".json"), {"v": VERSION, "updated": now.isoformat(), **d}); keep.add(r["id"] + ".json")
    guess, stats = [], store.stats()
    for v in store.q("select * from videos where state = 'triaged' order by priority desc, id limit 40"): # chưa xem: chỉ là lời đoán, không có điểm
        t = json.loads(v["triage"] or "{}"); guess.append({x: v[x] for x in ("id", "title", "channel", "thumb", "seconds", "published", "lang")} | {"reading": False, "quick": False, "stats": stats.get(v["id"]), "guess": round(max(0, min(100, v["priority"]))), "why": t.get("why", ""), "format": t.get("format", "other"), "tags": {"topics": t.get("topics", []), "companies": [], "people": []}})
    left = []
    for o in out[:30]:
        v = store.video(o["id"]); r = run.table.get(o["id"])
        if v: left.append({"id": o["id"], "title": v["title"], "was": o["was"], "why": "video không còn xem được" if v["state"] == "gone" else "trùng nội dung với video có giá trị hơn" if o["id"] in twins else "tiêu đề hoặc nội dung đổi, đang chấm lại" if r is None else "các lượt chấm lệch nhau, đang chấm thêm" if r["status"] != "main" else "có video khác giá trị hơn"})
    nxt = now + timedelta(minutes=60)
    write(os.path.join(data, "bang.json"), {"v": VERSION, "updated": now.isoformat(), "next": nxt.isoformat(), "every": 60, "tz": "Asia/Ho_Chi_Minh", "counts": {"seen": seen, "main": len(rows), "wait": len(wait), "queue": store.one("select count(*) n from videos where state in ('new', 'triaged')")["n"], "scored": len(run.table), "same": len(twins)},
        "names": {"criteria": S.NAMES, "weights": S.WEIGHTS, "topics": TOPICS, "formats": FORMATS, "penalties": S.PENALTY_NAMES}, "formula": {"q": round(.8 - cfg.get("popularity", {}).get("weight", 0), 3), "f": .1, "m": .1, "h": cfg.get("popularity", {}).get("weight", 0)}, "boards": R.boards(rows, now), "videos": [card(r) for r in rows], "wait": [card(r) | {"why": "AI chưa mở được video, mới đọc tiêu đề và mô tả" if not r["watched"] else "hai lượt chấm lệch nhau quá 10 điểm" if r["spread"] > S.GAP else "độ tin cậy dưới 70 %"} for r in wait], "guess": guess, "out": left, "learn": progress(store, now)})
    write(os.path.join(data, "trang-thai.json"), {"v": VERSION, "ok": True, "updated": now.isoformat(), "next": nxt.isoformat(), "tried": now.isoformat(), "why": "; ".join(bad)[:300]})
    folder = os.path.join(data, "video")
    if os.path.isdir(folder):
        for f in os.listdir(folder):
            if f not in keep: os.remove(os.path.join(folder, f))

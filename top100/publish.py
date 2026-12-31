"""Ghi các tệp JSON cho app và trang web. Ghi ra tệp tạm rồi mới đổi tên, nên người đọc không bao giờ gặp tệp viết dở."""
import json
import os
from datetime import timedelta

from . import ranking as R
from . import scoring as S
from .judge import FORMATS, TOPICS, useful

VERSION = 1
CARD = ("id", "title", "channel", "thumb", "seconds", "published", "lang", "format", "shelf", "tags", "score", "tier", "q", "f", "m", "h", "stats", "penalty", "confidence", "evidence", "headline")
FULL = ("criteria", "reasons", "penalties", "check", "claims", "summary", "learn", "watch", "skip", "coverage", "ads", "repos", "superseded", "material_error", "judged", "verified", "status")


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
    """Video thay thế đáng xem hơn: ưu tiên kết luận so trực tiếp của AI, sau đó tới video cùng chủ đề và nội dung gần nhất có điểm cao hơn."""
    by = {x["id"]: x for x in rows}; me = r.get("score", 0)
    direct = [by[p["id"]] for p in r.get("pairs", []) if p["verdict"] in ("worse", "same_content") and p["id"] in by and by[p["id"]]["score"] > me]
    if direct: return max(direct, key=lambda x: x["score"])["id"]
    near = sorted(((R.alike(r, x), x["score"], x["id"]) for x in rows if x["id"] != r["id"] and x["score"] > me and set(x["tags"]["topics"]) & set(r["tags"]["topics"])), reverse=True)
    return near[0][2] if near and near[0][0] >= .05 else None


def publish(data, store, cfg, now, rows, wait, out, twins, wrong, bad, run):
    board = {b["video"]: b for b in store.q("select * from board")}; seen = store.one("select count(*) n from videos")["n"]; keep = set()
    def card(r):
        c = {k: r[k] for k in CARD}
        if "rank" in r: b = board[r["id"]]; c.update(rank=r["rank"], moves=r["moves"], best=b["best"], best_at=b["best_at"], hours=round(b["hours"], 1), since=b["first_in"])
        return c
    wait = R.order(wait)[:60]
    for r in rows + wait:
        d = card(r) | {k: r[k] for k in FULL}; d["check"] = {**r["check"], "pairs": [{**p, "title": (store.video(p["id"]) or {"title": ""})["title"]} for p in r["pairs"] if store.video(p["id"])]}
        alt = better(r, rows); d["better"] = alt; d["history"] = store.history(r["id"], now); d["scores"] = [[x["at"], x["q"], x["conf"], x["why"]] for x in store.q("select * from score_log where video = ? order by at", r["id"])][-40:]
        d["same_as_this"] = [i for i, k in twins.items() if k == r["id"]]; write(os.path.join(data, "video", r["id"] + ".json"), {"v": VERSION, "updated": now.isoformat(), **d}); keep.add(r["id"] + ".json")
    guess, quick, stats = [], store.quicks(), store.stats()
    for v in store.q("select * from videos where state in ('triaged', 'reading', 'read') and id in (select video from quick) order by priority desc limit 400") + store.q("select * from videos where state in ('triaged', 'reading', 'read') and id not in (select video from quick) order by priority desc limit 40"):
        t = json.loads(v["triage"] or "{}"); k = quick.get(v["id"]); n = stats.get(v["id"])
        g = {x: v[x] for x in ("id", "title", "channel", "thumb", "seconds", "published", "lang")} | {"reading": v["state"] != "triaged", "stats": n, "quick": bool(k)}
        if k: r = run.fast(k, v, run.pull(n, v["published"])); g |= {"guess": round(r), "score": r, "tier": S.tier(r), "why": k["headline"][:260], "format": k["format"], "watched": k["seconds"], "criteria": k["criteria"], "tags": {x: k[x] for x in ("topics", "companies", "people")}}
        else: g |= {"guess": round(max(0, min(100, .5 * t.get("k", 0) + .5 * useful(t) - .2 * t.get("hype", 0)))), "why": t.get("why", ""), "format": t.get("format", "other"), "tags": {"topics": t.get("topics", []), "companies": [], "people": []}}
        guess.append(g)
    size = max(40, 100 - len(rows) - len(wait)); known = sorted((g for g in guess if g["quick"]), key=lambda g: -g["score"])[:size]; guess = known + [g for g in guess if not g["quick"]][:max(0, min(40, size - len(known)))]
    left = []
    for o in out[:30]:
        v = store.video(o["id"]); r = store.result(o["id"])
        if v: left.append({"id": o["id"], "title": v["title"], "was": o["was"], "why": "video không còn xem được" if v["state"] == "gone" else "trùng nội dung với video có giá trị hơn" if o["id"] in twins else "có sai lệch thông tin trọng yếu" if r and r["material_error"] else "chưa đủ bằng chứng" if r and r["status"] != "main" else "có video khác giá trị hơn"})
    nxt = now + timedelta(minutes=60)
    write(os.path.join(data, "bang.json"), {"v": VERSION, "updated": now.isoformat(), "next": nxt.isoformat(), "every": 60, "tz": "Asia/Ho_Chi_Minh", "counts": {"seen": seen, "main": len(rows), "wait": len(wait), "queue": len(guess), "quick": sum(g["quick"] for g in guess), "wrong": len(wrong), "same": len(twins)},
        "names": {"criteria": S.NAMES, "weights": S.WEIGHTS, "topics": TOPICS, "formats": FORMATS, "penalties": S.PENALTY_NAMES}, "formula": {"q": round(.8 - cfg.get("popularity", {}).get("weight", 0), 3), "f": .1, "m": .1, "h": cfg.get("popularity", {}).get("weight", 0)}, "boards": R.boards(rows, now), "videos": [card(r) for r in rows], "wait": [card(r) | {"why": "chưa đủ bằng chứng" if r["status"] == "low" else "độ tin cậy dưới 70 %"} for r in wait], "guess": guess, "out": left})
    write(os.path.join(data, "trang-thai.json"), {"v": VERSION, "ok": True, "updated": now.isoformat(), "next": nxt.isoformat(), "tried": now.isoformat(), "why": "; ".join(bad)[:300]})
    folder = os.path.join(data, "video")
    if os.path.isdir(folder):
        for f in os.listdir(folder):
            if f not in keep: os.remove(os.path.join(folder, f))

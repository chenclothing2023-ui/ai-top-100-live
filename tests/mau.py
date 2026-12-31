"""Tạo một bộ dữ liệu MẪU (video không có thật) bằng chính máy chủ, để xem thử giao diện: python3 -m tests.mau <thư mục>; thêm chữ "dau-truong" để tạo mẫu cho đấu trường."""
import random
import sys
from datetime import timedelta

from tests.fake import CFG, NOW, World, vid
from top100 import run as M
from top100.store import Store

TITLES = ["Five open source agent repos worth cloning this month", "AGI timelines: a two hour debate between three lab researchers", "Reading the new mixture-of-experts paper line by line", "Robots learn to fold laundry from video alone", "Why benchmarks stopped telling models apart",
          "Building an AI agent that files its own bug reports", "Interview: scaling laws, five years later", "Interpretability explained with circuits you can see", "Đánh giá trợ lý viết mã sau ba tháng dùng thật", "Twelve coding agent tips: skills, hooks and subagents"]
MORE = ["", ", told by the people who shipped it this winter", ": what changed since last year and what nobody expected", " (full workshop with exercises, questions and a small surprise)"]
TOPIC = ["repos", "agi", "research", "robotics", "benchmark", "coding", "models", "safety", "coding", "skills"]
SHAPE = ["repo", "interview", "paper", "demo", "comparison", "tutorial", "interview", "lecture", "opinion", "tips"]


def make(out, hours=5, n=40, now=NOW):
    r = random.Random(7); start = now - timedelta(hours=hours - 1); all_ = []
    for k in range(1, n + 1):
        i, v = vid(k, f"{TITLES[k % 10]}{MORE[k // 10 % 4]} (mẫu {k})", seconds=r.choice([420, 1100, 2300, 3900, 6100]), age=r.choice([1, 2, 5, 12, 30]), score=(r.randint(62, 95),), topics=[TOPIC[k % 10]], format=SHAPE[k % 10], shelf=r.choice(["news", "fast", "slow"]))
        if v["format"] == "interview": v["guests"] = [["Dario Amodei", "Demis Hassabis", "Fei-Fei Li"][k % 3]]
        if v["format"] == "repo": v["descr"] = "AI: https://github.com/mau/agent-kit và https://github.com/mau/skill-box"
        if k % 7: v["views"] = int(10 ** r.uniform(3, 6.3)); v["comments"] = None if k % 5 == 0 else v["views"] // r.choice([60, 200, 900])
        v["lang"] = "vi" if k % 10 == 8 else "en"; v["score"] = [max(50, min(97, v["score"][0] + d)) for d in (0, r.choice([-13, -6, -3, 2, 4, 8]), *[r.randint(-5, 5) for _ in range(4)])]; all_.append((i, v))
    w = World(all_[:26 // 3]); w.readmes = {"mau/agent-kit": "Bộ công cụ mẫu để dựng AI Agent (repo không có thật).", "mau/skill-box": "Bộ skill mẫu (repo không có thật)."}; cfg = {**CFG, "triage_batches": 1, "popularity": {"weight": .1, "views": .5, "comments": .25, "live": .25}}; limit = M.LIMIT; M.LIMIT = 1e9
    try:
        for h in range(hours):
            if h == 2: all_[1][1]["privacy"] = "private"
            if h == hours - 1: s = Store(f"{out}/kho.db"); cfg = {**cfg, "triage_batches": 2, "limits": {**cfg["limits"], "video_minutes_per_day": s.used(M.pacific(now), "video") / 60 + 7}}; s.close(); w.videos.update(all_) # lượt cuối chấm dở, nên có cả danh sách chờ và danh sách chưa xem
            assert M.update(out, cfg, w, {"gemini": "k", "youtube": "k"}, start + timedelta(hours=h), lambda s: None) == "ok"; w.videos.update(all_[:26 // 3 + (h + 1) * 5])
    finally: M.LIMIT = limit


def fight(out, hours=6, n=26, now=NOW):
    """Đấu trường mẫu: 20 video đã đấu nhiều giải, 6 video mới vào ở giờ cuối nên còn thiếu trận."""
    r = random.Random(11); start = now - timedelta(hours=hours - 1); all_ = []
    for k in range(1, n + 1):
        i, v = vid(k, f"{TITLES[k % 10]}{MORE[k // 10 % 4]} (mẫu {k})", seconds=r.choice([420, 1100, 2300, 3900]), age=r.choice([1, 5, 30, 200, 700]), score=(r.randint(62, 92),), topics=[TOPIC[k % 10]], format=SHAPE[k % 10], channel=f"Kênh mẫu {'ABCDE'[k % 5]}")
        v["true"] = v["score"][0]; v["views"] = int(10 ** r.uniform(3, 6.3)); v["comments"] = v["views"] // 200; v["likes"] = None if k % 6 == 0 else v["views"] // 30; v["lang"] = "en"; all_.append((i, v))
    w = World(all_[:20]); w.shake = .15
    cfg = {**CFG, "triage_batches": 9, "arena": {"on": True, "min_field": 6, "calls_per_day": 260}, "limits": {**CFG["limits"], "ai_calls_per_day": 9000}}
    for h in range(hours):
        if h == hours - 1: w.videos.update(all_)
        assert M.update(out, cfg, w, {"gemini": "k", "youtube": "k"}, start + timedelta(hours=h), lambda s: None) == "ok"


if __name__ == "__main__": (fight if sys.argv[2:] == ["dau-truong"] else make)(sys.argv[1])

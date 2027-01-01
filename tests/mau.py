"""Tạo một bảng MẪU (video không có thật) bằng chính máy chủ, để xem thử giao diện: python3 -m tests.mau <thư mục>"""
import random
import sys
from datetime import timedelta

from tests.fake import CFG, NOW, World, vid
from top100 import run as M

GUESTS = [("Sam Altman", "OpenAI"), ("Dario Amodei", "Anthropic"), ("Demis Hassabis", "Google"), ("Elon Musk", "xAI"), ("Mark Chen", "OpenAI"), ("Boris Cherny", "Anthropic"), ("Person 7", "none"), ("Person 8", "none"), ("Person 9", "none"), ("Person 10", "none"), ("Person 11", "none"), ("Person 12", "none"), ("Person 13", "none")]
TITLES = ["{} on what the next models can really do", "{}: a two hour conversation about agents at work", "Inside the lab: interview with {}", "{} answers hard questions about safety, jobs and the price of computing power for everyone else", "Fireside chat with {}", "{} explains how engineers should use AI today"]


def make(out, now=NOW):
    r = random.Random(7); all_ = []
    for k, (g, org) in enumerate(GUESTS, 1):
        i, v = vid(k, TITLES[k % 6].format(g) + f" (mẫu {k})", guest=g, org=org, seconds=r.choice([1100, 2300, 3900, 6100]), age=r.choice([1, 2, 5, 12, 30]), topics=[["agents", "work"], ["models"], ["safety", "agi"], ["design"]][k % 4], shelf=r.choice(["fast", "slow"]), views=int(10 ** r.uniform(3.5, 6.5)), descr="AI interview")
        v["comments"] = v["views"] // 200; s = r.randint(62, 90); v["score"] = [max(50, min(97, s + d)) for d in (0, r.choice([-12, -4, 2, 5]), 1, 0)]; all_.append((i, v))
    w = World(all_[:8]); cfg = {**CFG, "popularity": {"weight": .1, "views": .5, "comments": .25, "live": .25}}
    for h in (11, 10, 9, 8, 0): # lượt cuối cách xa để tiêu đề gom lại được hỏi
        if h == 9: w.videos.update(all_[8:10])
        if h == 0: w.videos.update(all_)
        assert M.update(out, cfg, w, {"gemini": "k", "youtube": "k"}, now - timedelta(hours=h), lambda s: None) == "ok"


if __name__ == "__main__": make(sys.argv[1])

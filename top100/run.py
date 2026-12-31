"""
Một lượt cập nhật: tìm video mới, chấm những video có cơ hội vào bảng, xếp hạng lại toàn bộ, lưu bảng của giờ này rồi đăng.
Chạy: python -m top100.run --data du-lieu [--if-due]. Khoá lấy từ biến môi trường GEMINI_API_KEY và YOUTUBE_API_KEY.
"""
import argparse
import json
import math
import os
import random
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from zoneinfo import ZoneInfo

from . import learn as L
from . import ranking as R
from . import scoring as S
from .gemini import Gemini
from .judge import TRIAGE, TRIAGE_ASK, fold, look_job, place, triage_text, useful
from .net import Lost, Net, Refused, hide
from .publish import publish, trouble
from .repos import Repos
from .store import Store
from .youtube import NoQuota, YouTube, find

EVERY = 60 # phút
LIMIT = 25 * 60 # giây: quá mức này thì không bắt đầu chấm thêm video, để lượt nào cũng kịp xếp hạng và đăng bảng
ABOUT = re.compile(r"\b(ai|a\.i\.|agi|asi|llms?|gpt|chatgpt|openai|anthropic|claude|gemini|deepmind|grok|xai|deepseek|qwen|mistral|perplexity|llama|nvidia|copilot|machine learning|deep learning|neural|transformer|agents?|agentic|robots?|robotics|humanoid|"
                   r"alignment|superintelligence|artificial intelligence|model|prompt|rag|reasoning|benchmark|codex|cursor|mcp|notebooklm|ollama|n8n|antigravity|windsurf|langchain|hugging ?face|comfyui|midjourney|trí tuệ nhân tạo)\b", re.I)


def pacific(now): return now.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat() # hạn mức của Google tính lại lúc nửa đêm giờ Thái Bình Dương


def portion(per_run, per_day, used, now, least, push=1.3):
    """Phần được dùng trong lượt này: chia đều số còn lại của ngày cho các giờ còn lại, cho phép hơi trội vì có giờ GitHub bỏ lượt. Không chia thì vài giờ đầu ngày dùng hết, cả buổi sau không chấm được video nào. push: bảng chưa đủ 100 video thì cho dùng nhanh hơn."""
    p = now.astimezone(ZoneInfo("America/Los_Angeles")); hours = 24 - p.hour - p.minute / 60
    return int(min(per_run, max(least, push * max(0, per_day - used) / max(1, hours))))


class Run:
    def __init__(self, store, yt, ai, repos, cfg, now, log):
        self.store, self.yt, self.ai, self.repos, self.cfg, self.now, self.log, self.bad, self.worked = store, yt, ai, repos, cfg, now, log, [], False
        self.start = ai.clock(); self.core = {"seconds": 45, "batch": 5, "fresh": 30, "looks": 5, "waves": 5, "audit": 2, "noise": 25.0, **cfg.get("core", {})}; self.done = {"fresh": 0, "again": 0, "audit": 0, "explore": 0, "text": 0, "skipped": 0, "seconds": 0.0}; self.table = {}

    def step(self, name, f):
        """Một bước hỏng thì ghi lại rồi làm tiếp bước sau; hỏng hết thì cả lượt coi như thất bại và bảng cũ được giữ."""
        try: f()
        except NoQuota as e: self.log(f"{name}: {e}")
        except (Lost, Refused) as e: self.log(f"{name} lỗi: {e}"); self.bad.append(f"{name}: {hide(e)[:200]}")
        except Exception as e: self.log(f"{name} hỏng: {hide(repr(e))[:300]}"); self.bad.append(f"{name}: {type(e).__name__}")

    # ---- Tìm video mới, cập nhật thông tin video cũ
    def discover(self):
        turn = int(self.now.timestamp() // 3600); got = find(self.yt, self.cfg, self.now, turn, self.log); new = [i for i in got if self.store.video(i) is None]
        self.store.do("update videos set state = 'live' where state = 'skip' and why = 'đang hoặc sắp phát trực tiếp'")
        # Mỗi giờ lấy lại số liệu của video đang phát, video trong bảng và video xếp đầu hàng chờ; còn chỗ thì tới video lâu chưa xem lại. 50 video chỉ tốn một đơn vị hạn mức
        last = self.store.last_snap(); ids = lambda sql: [r["id"] for r in self.store.q(sql)]
        first = ids("select id from videos where state = 'live' limit 100") + (list(self.store.rows_of(last)) if last else []) + ids("select id from videos where state in ('triaged', 'seen') order by priority desc limit 160")
        rest = ids("select id from videos where state in ('triaged', 'seen') order by checked limit 140")
        old = list(dict.fromkeys(first + rest))[:500]; info = self.yt.details(new + old, self.now); n = 0; self.worked = True
        for i in new:
            v = info.get(i)
            if v is None: continue
            self.store.upsert(v, self.now); n += self.sort(v)
        for i in old:
            if i not in info or not info[i]["ok"]: self.store.state(i, "gone", "video đã bị xoá, chuyển riêng tư hoặc không cho phát ngoài YouTube"); continue
            was = self.store.video(i); diff = self.store.upsert(info[i], self.now)
            if was["state"] == "live":
                if not info[i]["live"]: n += self.sort(info[i])
                elif (self.now - S.when(was["first_seen"])).days >= 3: self.store.state(i, "skip", "phát trực tiếp liên tục nhiều ngày")
                else: self.store.count(info[i], self.now)
                continue
            self.store.count(info[i], self.now)
            if diff == "changed": self.again(i, "tiêu đề hoặc thời lượng đổi")
        self.log(f"Tìm thấy {len(got)} video, {len(new)} chưa từng thấy, {n} hợp lệ")

    def sort(self, v):
        """Video vừa gặp, hoặc buổi trực tiếp vừa phát xong: hợp lệ thì chờ sàng lọc, đang phát thì để đó đo số người xem, còn lại thì bỏ."""
        why = self.unfit(v)
        if v["live"] and why in (None, "quá ngắn", "quá dài"): self.store.state(v["id"], "live"); self.store.count(v, self.now); return False
        if why: self.store.state(v["id"], "skip", why); return False
        self.store.state(v["id"], "new"); self.store.count(v, self.now); return True

    def unfit(self, v):
        if not v["ok"]: return "không công khai hoặc không cho phát ngoài YouTube"
        if v["seconds"] < self.cfg["min_seconds"]: return "quá ngắn"
        if v["seconds"] > self.cfg["max_seconds"]: return "quá dài"
        if v["lang"] and v["lang"] not in self.cfg["languages"]: return "ngôn ngữ ngoài danh sách"
        if not ABOUT.search(v["title"] + " " + v["descr"][:800]): return "không nói về AI"

    def again(self, i, why):
        """Tiêu đề hay thời lượng đổi thì video có thể đã khác: bỏ các lượt chấm cũ, chấm lại từ đầu."""
        self.store.do("delete from looks where video = ?", i); self.store.do("delete from results where video = ?", i); self.store.do("update videos set state = 'triaged', tries = 0 where id = ?", i); self.log(f"Chấm lại {i}: {why}")

    # ---- Đoán trước video nào đáng xem, chỉ theo tiêu đề và mô tả
    def triage(self):
        waiting = self.store.one("select count(*) n from videos where state = 'new'")["n"]; most = 30 if waiting > 200 else self.cfg["triage_batches"] # mới chạy lần đầu hoặc bị dồn thì sàng hết một lần, hỏi nhiều câu cùng lúc
        rows = self.store.q("select * from videos where state = 'new' order by published desc limit ?", 30 * most); lots = [rows[k:k + 30] for k in range(0, len(rows), 30)]; bad = ""
        if not lots: return
        for lot, (r, m) in zip(lots, self.ai.many([(TRIAGE_ASK + "\n\n" + triage_text(lot), TRIAGE, []) for lot in lots], self.now)):
            if r is None: bad = m; continue
            by = {x["n"]: x for x in r["videos"]}; self.worked = True
            for n, v in enumerate(lot, 1):
                x = by.get(n)
                if x is None: self.store.do("update videos set tries = tries + 1, state = case when tries >= 2 then 'skip' else 'new' end where id = ?", v["id"])
                elif not x["about_ai"]: self.store.state(v["id"], "skip", "không nói về AI")
                else: self.store.do("update videos set state = 'triaged', triage = ? where id = ?", json.dumps(x, ensure_ascii=False), v["id"])
        if bad: self.log(f"Sàng lọc còn sót: {hide(bad)[:200]}")

    # ---- Lõi chấm: đoán trước, xem lướt, tự đo độ chắc, chỉ xem thêm khi cần
    def pull(self, stats, published): return S.popularity(stats, S.when(published), self.now, self.cfg.get("popularity", {})) if published else None

    def learn(self):
        """
        Học lại từ mọi lượt chấm đã có, không gọi AI: thói quen của từng giám khảo, sai số của một lượt chấm, và học trò đoán điểm.
        Rồi tính lại điểm, độ tin cậy của mọi video đã xem, và đoán cơ hội vào bảng của mọi video chưa xem.
        """
        self.nums = self.store.stats(); looks = self.store.looks(); vids = {v["id"]: v for v in self.store.q("select * from videos where state in ('triaged', 'seen')")}; seen = {i: x for i, x in looks.items() if i in vids}
        self.habit = L.habits({i: [(x["judge"], x["q"]) for x in l] for i, l in seen.items()}); hs = {i: self.pull(self.nums.get(i), v["published"]) for i, v in vids.items()}; tri = {i: json.loads(v["triage"] or "{}") for i, v in vids.items()}
        folded = {i: fold(vids[i], tri[i], l, self.habit, []) for i, l in seen.items()}; self.noise, self.pairs = L.scatter({i: r["fair"] for i, r in folded.items()}, self.core["noise"])
        rows = [(L.features(vids[i], tri[i], hs[i]), sum(r["fair"]) / len(r["fair"]), len(r["fair"])) for i, r in folded.items()]; self.pupil = p = L.Student(rows, self.noise); w = self.cfg.get("popularity", {}).get("weight", 0); self.table = {}
        for n, (i, r) in enumerate(folded.items()): # học trò chỉ được góp ý bằng điều nó đoán khi chưa thấy điểm của chính video này
            r["confidence"], r["margin"] = L.trust(r["fair"], p.loo[n] if p.loo else p.mean, p.sd, self.noise); r["score"] = self.score(r); r["status"] = S.status(r["confidence"], len(r["fair"]), r["spread"], r["watched"], r["doubt"]); r["tier"] = S.tier(r["score"]); self.table[i] = r
        self.line = sorted((r["score"] for r in self.table.values()), reverse=True)[R.SIZE - 1] if len(self.table) >= R.SIZE else None; self.fresh = {} # điểm của video thứ 100: thấp hơn mức này thì không vào được bảng
        for i, v in vids.items():
            if i in seen: continue
            t = tri[i]; q = p.guess(L.features(v, t, hs[i])) if p.w else p.mean + .12 * (t.get("k", 50) - 60) + .1 * (useful(t) - 60) - .08 * (t.get("hype", 20) - 20) - 6 * (v["seconds"] < 180)
            mu = S.rank_score(q, S.freshness("fast", S.when(v["published"]), self.now), S.match({"topics": t.get("topics", [])}, self.cfg["interests"]), 0, hs[i], w); sd = math.hypot((.8 - w) * p.sd, 1.5)
            self.fresh[i] = (mu, 1.0 if self.line is None else 1 - L.phi((self.line - mu) / sd), sd)
        self.vids = vids; self.models = {i: {x["model"] for x in l} for i, l in seen.items()}; self.past = {i: [(x["a"], x["b"]) for x in l if x.get("b")] for i, l in seen.items()}

    def plan(self, wave):
        """Tốn token vào đâu trong đợt này. Xem thêm: video có thể vào bảng mà điểm chưa đủ chắc. Xem lần đầu: video có từ 10 % cơ hội vào bảng trở lên. Trả về theo thứ tự ưu tiên, hết hạn mức ở đâu thì dừng ở đó."""
        c = self.core; w = self.cfg.get("popularity", {}).get("weight", 0); ranked = R.order(self.table.values()); jobs = []; hope = lambda r: self.line is None or r["score"] + (.8 - w) * r["margin"] >= self.line
        for r in ranked:
            if r["status"] == "wait" and len(r["fair"]) < c["looks"] and self.vids[r["id"]]["tries"] < 4 and hope(r): jobs.append((r["id"], "again"))
        if wave: return jobs # các đợt sau trong cùng một lượt chỉ lo cho xong những video đang dở
        fresh = [i for i in self.fresh if self.vids[i]["tries"] < 4]; room = max(c["fresh"], int(1.2 * R.SIZE) - len(self.table)); by = sorted(fresh, key=lambda i: (-(self.fresh[i][0] + self.fresh[i][2]), i)); good = [i for i in by if self.fresh[i][1] >= .1]; poor = [i for i in by if self.fresh[i][1] < .1]
        self.done["skipped"] = len(poor); luck = random.Random(self.now.isoformat()[:13]); n = min(len(poor), max(1, min(room, len(good)) // 10)) # thỉnh thoảng vẫn xem vài video học trò chê, để biết nó có chê nhầm không
        new = [(i, "fresh") for i in good[:room - n]]; new[5:5] = [(i, "explore") for i in luck.sample(poor, n)]; check = []
        if self.line is not None: # mỗi giờ soát lại vài video trong bảng bằng một giám khảo mới, để số đo sai số luôn là số thật
            check = [(r["id"], "audit") for r in sorted((r for r in ranked[:R.SIZE] if r["status"] == "main" and len(r["fair"]) < c["looks"]), key=lambda r: (len(r["fair"]), r["judged"], r["id"]))[:c["audit"]]]
        # Hạn mức không đủ cho tất cả thì chia đôi: một phần soát và chấm thêm video cũ, một phần xem video mới. Dồn hết cho một bên thì bên kia bị bỏ đói nhiều giờ liền.
        old = check + jobs; return [x for two in zip_longest(old, new) for x in two if x]

    def full(self): return sum(r["status"] == "main" for r in self.table.values()) >= R.SIZE

    def look(self, jobs, wave):
        """Một đợt chấm. Lô được xáo trộn mỗi đợt để điểm không dính vào video đứng cạnh; mỗi video đổi đoạn xem và đổi mô hình so với các lượt trước của nó."""
        c = self.core; left = self.ai.left(); keep = []
        if self.line is not None: left = min(left, portion(10 ** 6, self.ai.video_daily, self.store.used(self.ai.day, "video") - self.ai.spent["giây"], self.now, 270, 1.3 if self.full() else 4) - self.ai.spent["giây"])
        for i, why in jobs:
            sec = min(c["seconds"], self.vids[i]["seconds"])
            if left < sec: break
            left -= sec; keep.append((i, why))
        if len(keep) < len(jobs): self.log(f"  Phần xem video của giờ này chỉ đủ {len(keep)} trong {len(jobs)} lượt")
        bare = [i for i, _ in keep if i not in self.nums] # điểm có tính sức hút nên phải có số liệu trước đã
        if bare:
            try:
                for v in self.yt.details(bare, self.now).values(): self.store.count(v, self.now)
            except (NoQuota, Refused, Lost) as e: self.log(f"Chưa lấy được số lượt xem: {e}")
        kinds = {}; luck = random.Random(f"{self.now.isoformat()}{wave}")
        for i, why in keep: n = len(self.table[i]["fair"]) if i in self.table else 0; kinds.setdefault((n == 0, "judge" if n >= 2 and self.table[i]["spread"] > S.GAP else "read", tuple(sorted(self.models.get(i, ())))), []).append((i, why, n))
        lots = []; rest = {}
        for (first, role, used), x in kinds.items():
            luck.shuffle(x); n = len(x) // c["batch"] * c["batch"]; lots += [(first, role, used, x[k:k + c["batch"]], c["seconds"]) for k in range(0, n, c["batch"])]
            if x[n:]: rest.setdefault((first, role), []).append((used, x[n:]))
        for (first, role), l in rest.items(): # các nhóm lẻ gộp lại cho đủ lô, vì phần lời dặn tốn như nhau dù hỏi một hay năm video; lô gộp chỉ tránh mô hình mà mọi video trong lô đều đã gặp
            one = [(used, y) for used, x in sorted(l, key=lambda z: z[0]) for y in x]
            for k in range(0, len(one), c["batch"]): part = one[k:k + c["batch"]]; lots.append((first, role, tuple(sorted(set.intersection(*(set(u) for u, _ in part)))), [y for _, y in part], c["seconds"]))
        got = 0; bad = ""
        for turn in range(3): # lô nào có video không mở được thì hỏi riêng từng video; riêng vẫn không được thì chấm qua chữ và ghi rõ là chưa xem
            if not lots: break
            again = []; ask = [(*look_job([self.vids[i] for i, _, _ in x], [place(self.vids[i], n, sec, self.past.get(i, ())) for i, _, n in x] if sec else [], first), used, role) for first, role, used, x, sec in lots]
            for (first, role, used, x, sec), job, (r, m) in zip(lots, ask, self.ai.many(ask, self.now)):
                if r is None:
                    bad = m
                    if len(x) > 1 and re.search(r"HTTP 40[03]|không dùng được", m): again += [(first, role, used, [y], sec) for y in x] # một video lạ không được làm hỏng cả lô
                    elif sec and re.search(r"HTTP 40[03]", m): again.append((first, "read", (), x, 0))
                    elif len(x) == 1 and "không dùng được" in m: self.store.do("update videos set tries = tries + 1 where id = ?", x[0][0])
                    continue
                by = {y["n"]: y for y in r["videos"]}; self.worked = True
                for k, (i, why, n) in enumerate(x, 1):
                    d = by.get(k)
                    if d is None: continue
                    if first and not d["about_ai"]: self.store.state(i, "skip", "không nói về AI"); continue
                    a, b = job[2][k - 1][2:] if sec else (None, None); crit = {z: d[z] for z in S.WEIGHTS}
                    self.store.look(i, m if sec else "chữ|" + m, m, a, b, {"note": d["note"].strip(), "criteria": crit, "flaws": d["flaws"], **{z: d[z] for z in ("shelf", "format", "topics", "companies", "people") if z in d}}, S.quality(crit), self.now.isoformat()); got += 1; self.done["again" if n and why != "audit" else why] += 1; self.done["text"] += not sec
            lots = again
        if bad: self.log(f"  Còn sót: {hide(bad)[:200]}")
        return got

    def watch(self):
        """Trọn phần chấm của một lượt: vài đợt nối nhau, đợt sau chỉ gồm video mà điểm chưa đủ chắc."""
        self.learn(); began = self.ai.clock()
        for wave in range(self.core["waves"]):
            jobs = self.plan(wave)
            if not jobs or self.ai.clock() - self.start > LIMIT: break
            t = self.ai.clock(); got = self.look(jobs, wave); self.learn(); self.log(f"Đợt {wave + 1}: chấm {got} trong {len(jobs)} lượt cần chấm, {self.ai.clock() - t:.0f} giây")
            if not got: break
        self.done["seconds"] = self.ai.clock() - began; u = self.ai.spent; n = self.done["fresh"] + self.done["explore"]
        for i, r in self.table.items(): self.store.do("update videos set priority = ? where id = ?", r["score"], i)
        for i, f in self.fresh.items(): self.store.do("update videos set priority = ? where id = ?", round(f[0], 2), i)
        self.log(f"Chấm {n} video mới, chấm thêm {self.done['again']} lượt, soát lại {self.done['audit']}, trong {self.done['seconds']:.0f} giây; bỏ qua {self.done['skipped']} video vì gần như chắc không vào bảng")
        self.log(f"  {u['câu']} câu hỏi, {u['vào']} token vào, {u['ra']} ra, {u['nghĩ']} suy nghĩ, {u['giây'] // 60} phút video")
        self.log(f"  Sai số một lượt chấm ±{math.sqrt(self.noise):.1f} (từ {self.pairs} cặp lượt); học trò học {self.pupil.n} video" + (f", đoán sai cỡ {self.pupil.err:.1f} điểm, tương quan {self.pupil.corr:.2f}" if self.pupil.w else ", chưa đủ để đoán") + f"; thói quen giám khảo {self.habit}")

    def lesson(self, rows):
        """Số đo của lượt này, để thấy AI có học được gì và mỗi video có rẻ dần không."""
        u = self.ai.spent; all_ = list(self.table.values()); q = [sum(r["fair"]) / len(r["fair"]) for r in all_]; n = len(q); m = sum(q) / n if n else 0; var = sum((x - m) ** 2 for x in q) / (n - 1) if n > 1 else 0; err = sum(self.noise / len(r["fair"]) for r in rows) / len(rows) if rows else 0
        d = {"videos": n, "looks": sum(len(r["fair"]) for r in all_), "new": self.done["fresh"] + self.done["explore"], "again": self.done["again"], "audit": self.done["audit"], "skipped": self.done["skipped"], "seconds": round(self.done["seconds"]), "calls": u["câu"], "in": u["vào"], "out": u["ra"] + u["nghĩ"], "film": u["giây"],
             "noise": round(math.sqrt(self.noise), 2), "pairs": self.pairs, "learned": self.pupil.n if self.pupil.w else 0, "err": round(self.pupil.err, 2) if self.pupil.w else None, "corr": round(self.pupil.corr, 2) if self.pupil.w else None, "reliable": round(max(0.0, 1 - err / var), 2) if var > 0 else None, "one": sum(len(r["fair"]) == 1 for r in rows), "each": round(sum(len(r["fair"]) for r in rows) / len(rows), 2) if rows else None}
        self.store.do("insert or replace into study values(?, ?)", self.now.isoformat(), json.dumps(d)); return d

    # ---- Xếp hạng, không cần AI
    def score(self, r):
        r["f"] = round(S.freshness(r["shelf"], S.when(r["published"]), self.now), 2); r["m"] = round(S.match(r["tags"], self.cfg["interests"]), 2)
        r["stats"] = self.nums.get(r["id"]); r["h"] = self.pull(r["stats"], r["published"]); w = self.cfg.get("popularity", {}).get("weight", 0)
        return round(S.rank_score(r["q"], r["f"], r["m"], r["penalty"], r["h"], w), 2)

    def rank(self):
        self.learn(); all_ = list(self.table.values())
        keep, twins = R.dedupe([r for r in all_ if r["status"] == "main"])
        for a, b in twins.items(): self.store.do("update videos set twin = ? where id = ?", b, a)
        rows = keep[:R.SIZE]
        for n, r in enumerate(rows, 1): r["rank"] = n; r["repos"] = self.repos.real(self.vids[r["id"]]["descr"])
        for r in all_: self.store.save_result(r, self.now, f"lượt chấm thứ {len(r['looks'])}")
        ranks = {r["id"]: r["rank"] for r in rows}; seen = {b["video"]: b["first_in"] for b in self.store.q("select * from board")}; last = self.store.last_snap()
        snaps = {}
        def snap(target, name):
            if name not in snaps: snaps[name] = (self.store.rows_of(last) if last else None) if name == "1h" else self.store.snap_at(target + timedelta(minutes=20), R.WINDOWS[name] / 4)
            return snaps[name]
        mv = R.moves(ranks, self.now, snap, seen)
        for r in rows:
            r["moves"] = mv[r["id"]]
            for name, m in r["moves"].items():
                old = (snaps[name] or {}).get(r["id"])
                if old: m["score"] = round(r["score"] - old[1], 2)
        low = rows[-1]["score"] if len(rows) >= R.SIZE else -1
        return rows, [r for r in all_ if r["status"] == "wait" and r["score"] >= low], R.gone(ranks, self.store.rows_of(last) if last else {}), twins


def sane(rows, before):
    """Soát bảng trước khi đăng. Có gì lạ thì trả về lý do, và bảng cũ được giữ nguyên."""
    if [r["rank"] for r in rows] != list(range(1, len(rows) + 1)): return "thứ hạng không liền nhau"
    if len({r["id"] for r in rows}) != len(rows): return "có video lặp lại"
    if any(round(a["score"], 2) < round(b["score"], 2) for a, b in zip(rows, rows[1:])): return "điểm không giảm dần"
    for r in rows:
        if not (0 <= r["score"] <= 100 and 0 <= r["q"] <= 100): return f"điểm ngoài khoảng ở {r['id']}"
        if abs(S.quality(r["criteria"]) - r["q"]) > .1: return f"điểm chất lượng không khớp công thức ở {r['id']}"
        if r["confidence"] < S.MIN_CONFIDENCE or not r["watched"]: return f"video chưa đủ điều kiện lọt vào bảng: {r['id']}"
    if len(before) >= 10 and len(rows) < len(before) / 2: return f"bảng đột ngột ngắn đi: {len(before)} còn {len(rows)}"


def upgrade(store):
    """Kho của bản cũ: các lượt chấm nhanh và chấm kỹ đã trả tiền rồi thì không bỏ, chuyển thành lượt chấm của những giám khảo riêng (cách hỏi khác nên thói quen cho điểm cũng khác)."""
    if store.one("select 1 from looks limit 1"): return
    old = {r["name"] for r in store.q("select name from sqlite_master where type = 'table'")}; rows = []
    if "quick" in old:
        for r in store.q("select * from quick"): d = json.loads(r["json"]); rows.append((r["video"], "bản cũ|" + (r["model"] or ""), r["model"], None, None, {"sec": d.get("seconds", 0), "note": d.get("headline", ""), "criteria": d["criteria"], **{k: d[k] for k in ("shelf", "format", "topics", "companies", "people") if k in d}}, r["q"], r["at"]))
    for r in store.q("select * from results"):
        d = json.loads(r["json"])
        if "looks" not in d: rows.append((r["video"], "xem trọn", "", 0, round(d["seconds"] * d.get("coverage", 1)), {"note": d["headline"], "criteria": d["criteria"], "shelf": d["shelf"], "format": d["format"], **{k: d["tags"].get(k, []) for k in ("topics", "companies", "people")}}, d["q"], r["at"])); store.do("delete from results where video = ?", r["video"])
    store.do("update videos set state = 'triaged' where state in ('reading', 'read', 'done')")
    for i, judge, model, a, b, d, q, at in rows:
        v = store.video(i)
        if v and v["state"] in ("triaged", "seen"): store.look(i, judge, model, a, b, d, q, at)


def update(data, cfg, net, keys, now, log, due=False, make=None):
    """Trọn một lượt. Trả về 'ok', 'skipped' (chưa tới giờ hoặc đang có lượt khác chạy) hoặc 'failed'."""
    os.makedirs(data, exist_ok=True); store = Store(os.path.join(data, "kho.db")); me = uuid.uuid4().hex
    try:
        last = store.one("select max(end) e from runs where ok = 1")["e"]
        if due and last and now - S.when(last) < timedelta(minutes=EVERY - 12): log("Chưa tới giờ cập nhật"); return "skipped"
        if not store.take(me, now): log("Đang có một lượt cập nhật khác chạy"); return "skipped"
        lines = []; say = lambda s: (lines.append(hide(s)), log(hide(s))); store.do("insert or replace into runs values(?, null, 0, '')", now.isoformat()); day = pacific(now); lim = cfg["limits"]
        yt = YouTube(net, store, keys["youtube"], day, lim["youtube_units_per_day"], lim["youtube_searches_per_day"]); ai = Gemini(net, store, keys["gemini"], day, lim["ai_calls_per_day"], lim["video_minutes_per_day"] * 60, say); upgrade(store)
        if make: yt, ai = make(yt, ai)
        r = Run(store, yt, ai, Repos(net, store, now, say), cfg, now, say)
        for name, f in (("Tìm video", r.discover), ("Sàng lọc", r.triage), ("Chấm điểm", r.watch)): r.step(name, f)
        if r.bad and not r.worked: # không nguồn nào trả lời: bảng tính lại cũng chẳng có gì mới, giữ bảng cũ và nói thật
            store.do("update runs set end = ?, note = ? where at = ?", now.isoformat(), "\n".join(lines)[-4000:], now.isoformat()); trouble(data, now, "; ".join(r.bad)); return "failed"
        rows, wait, out, twins = r.rank(); before = store.rows_of(store.last_snap()) if store.last_snap() else {}; why = sane(rows, before)
        if why: say("Không đăng bảng mới: " + why); store.do("update runs set end = ?, note = ? where at = ?", now.isoformat(), "\n".join(lines)[-4000:], now.isoformat()); trouble(data, now, why); return "failed"
        store.snapshot(now, rows); r.lesson(rows); publish(data, store, cfg, now, rows, wait, out, twins, r.bad, r); store.thin(now)
        store.do("update runs set end = ?, ok = 1, note = ? where at = ?", now.isoformat(), "\n".join(lines)[-4000:], now.isoformat()); return "ok"
    except Exception as e:
        log("Lỗi không lường trước: " + hide(repr(e))); trouble(data, now, "lỗi trong chương trình: " + type(e).__name__); raise
    finally: store.release(me); store.close()


def main():
    p = argparse.ArgumentParser(); p.add_argument("--data", default="du-lieu"); p.add_argument("--config", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cau_hinh.json")); p.add_argument("--if-due", action="store_true"); a = p.parse_args()
    keys = {"gemini": os.environ.get("GEMINI_API_KEY", "").strip(), "youtube": os.environ.get("YOUTUBE_API_KEY", "").strip()}; missing = [k for k, v in (("GEMINI_API_KEY", keys["gemini"]), ("YOUTUBE_API_KEY", keys["youtube"])) if not v]
    if missing: print("Thiếu khoá:", ", ".join(missing)); return 2
    with open(a.config, encoding="utf8") as f: cfg = json.load(f)
    out = update(a.data, cfg, Net(), keys, datetime.now(timezone.utc).replace(microsecond=0), lambda s: print(time.strftime("%H:%M:%S"), s, flush=True), a.if_due); print("KẾT QUẢ:", out); return 0 if out != "failed" else 1


if __name__ == "__main__": sys.exit(main())

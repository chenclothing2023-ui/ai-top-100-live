"""
Một lượt cập nhật: tìm buổi phỏng vấn mới, chấm những buổi có cơ hội vào TOP 10, xếp hạng lại, lưu bảng của giờ này rồi đăng. Không có gì mới thì không hỏi AI câu nào.
Chạy: python -m top100.run --data du-lieu [--if-due]. Khoá lấy từ biến môi trường GEMINI_API_KEY và YOUTUBE_API_KEY.
"""
import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

from . import learn as L
from . import ranking as R
from . import scoring as S
from .gemini import Gemini
from .guests import AWAY, Guests
from .hours import pacific
from .judge import fold, look_job, place, sift_job
from .net import Lost, Net, Refused, hide
from .publish import publish, trouble
from .store import Store
from .youtube import NoQuota, YouTube, find

EVERY = 60 # phút
LIMIT = 25 * 60 # giây: quá mức này thì không bắt đầu chấm thêm video, để lượt nào cũng kịp xếp hạng và đăng bảng
LOT, LOTS, WAIT = 30, 2, 6 # sàng tiêu đề mỗi câu tối đa 30 video, mỗi lượt hai câu để còn token mà xem; bảng đã đủ thì gom lại, 6 giờ mới hỏi một lần
BOARD = 2 # đời của bảng. Bảng TOP 100 cũ là đời 1, thứ hạng của nó không đem so với bảng này được


class Run:
    def __init__(self, store, yt, ai, cfg, now, log):
        self.store, self.yt, self.ai, self.cfg, self.now, self.log, self.bad, self.worked = store, yt, ai, cfg, now, log, [], False
        self.start = ai.clock(); self.core = {"seconds": 45, "batch": 5, "fresh": 12, "looks": 3, "waves": 4, "chance": .2, "noise": 50.0, **cfg.get("core", {})}; self.board = {"size": 10, "same_person": 2, "each_company": 1, "least": 50, **cfg.get("board", {})}
        self.who = Guests(cfg); self.done = {"fresh": 0, "again": 0, "skipped": 0, "seconds": 0.0}; self.table = {}; self.pick = []

    def step(self, name, f):
        """Một bước hỏng thì ghi lại rồi làm tiếp bước sau; hỏng hết thì cả lượt coi như thất bại và bảng cũ được giữ."""
        try: f()
        except NoQuota as e: self.log(f"{name}: {e}")
        except (Lost, Refused) as e: self.log(f"{name} lỗi: {e}"); self.bad.append(f"{name}: {hide(e)[:200]}")
        except Exception as e: self.log(f"{name} hỏng: {hide(repr(e))[:300]}"); self.bad.append(f"{name}: {type(e).__name__}")

    # ---- Ai được vào bảng: so chữ, không tốn token
    def unfit(self, v):
        if not v.get("ok", True): return "không công khai hoặc không cho phát ngoài YouTube"
        if v["seconds"] < self.cfg["min_seconds"]: return "quá ngắn"
        if v["seconds"] > self.cfg["max_seconds"]: return "quá dài"
        if v["lang"] and v["lang"] not in self.cfg["languages"] or len(re.findall(r"[^\W\d_a-zA-Z\u00c0-\u024f]", v["title"])) > 3: return "ngôn ngữ ngoài danh sách"
        if (self.now - S.when(v["published"])).days > self.cfg["max_age_days"]: return "quá cũ"
        if not self.who.near(v): return AWAY

    def settle(self):
        """Danh sách người, công ty hay giới hạn trong cấu hình đổi thì xét lại mọi video đã biết. Kết quả AI đã trả tiền rồi thì giữ nguyên."""
        rule = hashlib.sha256(json.dumps([BOARD, *[self.cfg[k] for k in ("companies", "stars", "people", "min_seconds", "max_seconds", "max_age_days", "languages")]], ensure_ascii=False).encode()).hexdigest()[:16]
        if self.store.note("luật") == rule: return
        n = [0, 0]
        for v in map(dict, self.store.q("select * from videos where title <> '' and state not in ('gone', 'live')")): n[0] += 1; n[1] += self.sort(v)
        self.store.note("luật", rule); self.store.note("đổi luật", True); self.log(f"Danh sách đã đổi: xét lại {n[0]} video đã biết, {n[1]} video hợp")

    def sort(self, v):
        """Xếp một video vào đúng chỗ: loại, đang phát trực tiếp, chờ sàng tiêu đề, chờ chấm, hoặc đã chấm. Trả về có hợp không."""
        why = self.unfit(v); i = v["id"]
        if v.get("live") and why in (None, "quá ngắn", "quá dài"): self.store.state(i, "live"); self.store.count(v, self.now); return False
        if why: self.store.state(i, "away", why); return False
        t = json.loads(self.store.video(i)["triage"] or "{}"); self.store.state(i, "new" if "kind" not in t else "seen" if self.store.one("select 1 from looks where video = ?", i) else "triaged"); self.store.count(v, self.now); return True

    # ---- Tìm video mới, cập nhật thông tin video cũ
    def discover(self):
        last = self.store.last_snap(); ids = lambda sql, *a: [r["id"] for r in self.store.q(sql, *a)]; board = list(self.store.rows_of(last)) if last else []
        got = find(self.yt, self.cfg, self.now, self.log, len(board) < self.board["size"]); new = [i for i, v in ((i, self.store.video(i)) for i in got) if v is None or not v["title"] and v["state"] != "gone"]
        # Mỗi giờ lấy lại số liệu của buổi đang phát, video trong bảng và video còn xét; 50 video chỉ tốn một đơn vị hạn mức
        old = list(dict.fromkeys(board + ids("select id from videos where state = 'live' limit 100") + ids("select id from videos where state in ('new', 'triaged', 'seen') order by checked limit 300")))
        t = self.ai.clock(); info = self.yt.details(new + old, self.now); n = 0; self.worked = True
        for i in new:
            if i in info: self.store.upsert(info[i], self.now); n += self.sort(info[i])
        for i in old:
            if i not in info or not info[i]["ok"]: self.store.state(i, "gone", "video đã bị xoá, chuyển riêng tư hoặc không cho phát ngoài YouTube"); continue
            was = self.store.video(i); diff = self.store.upsert(info[i], self.now)
            if was["state"] == "live":
                if not info[i]["live"]: n += self.sort(info[i])
                elif (self.now - S.when(was["first_seen"])).days >= 3: self.store.state(i, "away", "phát trực tiếp liên tục nhiều ngày")
                else: self.store.count(info[i], self.now)
                continue
            self.store.count(info[i], self.now)
            if diff == "changed": self.again(i, info[i])
            elif self.unfit(info[i]): self.sort(info[i]) # đã quá cũ
        self.log(f"Tìm thấy {len(got)} video, {len(new)} chưa từng thấy, {n} có thể là phỏng vấn đúng người; rà soát {len(new) + len(old)} video trong {self.ai.clock() - t:.1f} giây")

    def again(self, i, v):
        """Tiêu đề hay thời lượng đổi thì video có thể đã khác: bỏ kết quả cũ, xét lại từ đầu."""
        self.store.do("delete from looks where video = ?", i); self.store.do("delete from results where video = ?", i); self.store.do("update videos set triage = null, tries = 0 where id = ?", i); self.sort(v); self.log(f"Xét lại {i}: tiêu đề hoặc thời lượng đổi")

    # ---- Đọc tiêu đề: có phải buổi phỏng vấn trọn vẹn với đúng người không
    def triage(self):
        nums = self.store.stats(); hot = lambda v: S.freshness("fast", S.when(v["published"]), self.now) + (self.pull(nums.get(v["id"]), v["published"]) or 0) # số liệu YouTube, không tốn token
        rows = sorted(map(dict, self.store.q("select * from videos where state = 'new'")), key=lambda v: (-self.who.near(v), -hot(v), v["id"])); last = self.store.note("lần sàng"); wait = self.store.note("còn chờ") or 0
        if not rows: return
        if wait >= 2 * self.core["fresh"]: self.log(f"Còn {wait} buổi đáng xem đang chờ, chưa cần hỏi thêm {len(rows)} tiêu đề"); return
        if len(rows) < LOT // 2 and len(self.pick) >= self.board["size"] and last and self.now - S.when(last) < timedelta(hours=WAIT): self.log(f"{len(rows)} tiêu đề mới, gom thêm rồi mới hỏi AI một lần cho đỡ tốn"); return
        lots = [rows[k:k + LOT] for k in range(0, len(rows), LOT)][:LOTS]; bad = ""; n = [0, 0]
        for lot, (r, m) in zip(lots, self.ai.many([(*sift_job(lot, self.cfg), []) for lot in lots], self.now)):
            if r is None: bad = m; continue
            by = {x["n"]: x for x in r["videos"]}; self.worked = True; self.store.note("lần sàng", self.now.isoformat())
            for k, v in enumerate(lot, 1):
                x = by.get(k)
                if x is None: self.store.do("update videos set tries = tries + 1, state = case when tries >= 2 then 'away' else 'new' end where id = ?", v["id"]); continue
                if not x["ai"]: x["kind"] = "other"
                x = {"format": "interview", **x, "org": "" if x["org"] == "none" else x["org"]}; n[0] += 1; n[1] += self.who.refuse(x) is None
                self.store.do("update videos set triage = ?, tries = 0 where id = ?", json.dumps(x, ensure_ascii=False), v["id"]); self.sort(v)
        self.log(f"Sàng {n[0]} tiêu đề, {n[1]} là phỏng vấn đúng người" + (f"; còn sót: {hide(bad)[:200]}" if bad else ""))

    # ---- Lõi chấm: đoán trước, xem lướt, tự đo độ chắc, chỉ xem thêm khi cần
    def pull(self, stats, published): return S.popularity(stats, S.when(published), self.now, self.cfg.get("popularity", {})) if published else None

    def learn(self):
        """
        Học lại từ mọi lượt chấm đã có, không gọi AI: thói quen của từng giám khảo, sai số của một lượt chấm, và học trò đoán điểm.
        Rồi tính lại điểm, độ tin cậy của mọi buổi đã xem, chọn 10 video, và đoán cơ hội vào bảng của những buổi chưa xem.
        """
        self.nums = self.store.stats(); looks = self.store.looks(); vids = {v["id"]: v for v in map(dict, self.store.q("select * from videos where title <> '' and state in ('triaged', 'seen', 'away')"))}; seen = {i: x for i, x in looks.items() if i in vids}
        tri = {i: json.loads(v["triage"] or "{}") for i, v in vids.items()}; self.habit = L.habits({i: [(x["judge"], x["q"]) for x in l] for i, l in seen.items()}); hs = {i: self.pull(self.nums.get(i), v["published"]) for i, v in vids.items()}
        mine = {i for i, v in vids.items() if v["state"] != "away" and self.who.refuse(tri[i]) is None}; self.pool = mine # video ngoài bảng đã chấm trước đây chỉ dùng để học
        folded = {i: fold(vids[i], tri[i], l, self.habit, self.who.company(tri[i])) for i, l in seen.items()}; self.noise, self.pairs = L.scatter({i: r["fair"] for i, r in folded.items()}, self.core["noise"])
        rows = [(L.features(vids[i], tri[i], hs[i]), sum(r["fair"]) / len(r["fair"]), len(r["fair"])) for i, r in folded.items()]; was = getattr(self, "lessons", None); self.lessons = (rows, self.noise); self.pupil = p = self.pupil if was == self.lessons else L.Student(rows, self.noise); w = self.cfg.get("popularity", {}).get("weight", 0); self.table = {}
        for n, (i, r) in enumerate(folded.items()): # học trò chỉ được góp ý bằng điều nó đoán khi chưa thấy điểm của chính video này
            if i not in mine or r["fake"]: continue
            r["key"] = self.who.key(tri[i]); r["confidence"], r["margin"] = L.trust(r["fair"], p.loo[n] if p.loo else p.mean, p.sd, self.noise); r["score"] = self.score(r, tri[i]); r["status"] = S.status(r["confidence"], len(r["fair"]), r["spread"], r["watched"], r["doubt"]); r["tier"] = S.tier(r["score"]); self.table[i] = r
        self.keep, self.twins = R.dedupe([r for r in self.table.values() if r["status"] == "main"]); b = self.board; firms = list(self.cfg["companies"]); self.pick = R.choose(self.keep, b["size"], b["same_person"], firms, b["each_company"], b["least"]); self.fresh = {}
        self.need = lambda i, v: R.need({"id": i, "key": self.who.key(tri[i]), "company": self.who.company(tri[i])}, self.pick, b["size"], b["same_person"], firms, b["each_company"])
        self.as_ = lambda i: {"key": self.who.key(tri[i]), "seconds": vids[i]["seconds"], "published": vids[i]["published"]}
        for i in mine - set(seen):
            v, t = vids[i], tri[i]
            if any(R.again(r, self.as_(i)) for r in self.table.values()): continue # buổi này đã chấm ở kênh khác
            q = p.guess(L.features(v, t, hs[i])) if p.w else p.mean + .12 * (t.get("k", 50) - 60)
            mu = S.rank_score(q, S.freshness("fast", S.when(v["published"]), self.now), self.who.fame(t), 0, hs[i], w); sd = math.hypot((.8 - w) * p.sd, 1.5); line = self.need(i, v); self.fresh[i] = (mu, 1.0 if line is None else 1 - L.phi((line - mu) / sd), sd)
        self.vids = vids; self.models = {i: {x["model"] for x in l} for i, l in seen.items()}; self.past = {i: [(x["a"], x["b"]) for x in l if x.get("b")] for i, l in seen.items()}

    def plan(self, wave):
        """Tốn token vào đâu trong đợt này. Chấm thêm: buổi có thể vào bảng mà điểm chưa đủ chắc, hoặc đang ở trong bảng mà chưa có lời nhận xét viết cho người xem. Chấm lần đầu: buổi có đủ cơ hội vào bảng."""
        c = self.core; w = self.cfg.get("popularity", {}).get("weight", 0); jobs = []; top = {r["id"] for r in self.pick}
        for r in R.order(self.table.values()):
            i = r["id"]; line = self.need(i, r)
            if self.vids[i]["tries"] < 2 and (r["status"] == "wait" and len(r["fair"]) < c["looks"] and (line is None or r["score"] + (.8 - w) * r["margin"] >= line) or i in top and not r["told"]): jobs.append((i, "again"))
        if wave: return jobs # các đợt sau trong cùng một lượt chỉ lo cho xong những buổi đang dở
        fresh = sorted((i for i in self.fresh if self.vids[i]["tries"] < 2), key=lambda i: (-(self.fresh[i][0] + self.fresh[i][2]), i)); good = [i for i in fresh if self.fresh[i][1] >= c["chance"]]; self.done["skipped"] = len(fresh) - len(good)
        for i in good:
            if len(jobs) < c["fresh"] and not any(R.again(self.as_(j), self.as_(i)) for j, _ in jobs): jobs.append((i, "fresh"))
        return jobs

    def look(self, jobs, wave):
        """Một đợt chấm. Lô được xáo trộn mỗi đợt để điểm không dính vào video đứng cạnh; mỗi video đổi đoạn xem và đổi mô hình so với các lượt trước của nó."""
        c = self.core; kinds = {}; luck = random.Random(f"{self.now.isoformat()}{wave}"); bare = [i for i, _ in jobs if i not in self.nums] # điểm có tính sức hút nên phải có số liệu trước đã
        if bare:
            try:
                for v in self.yt.details(bare, self.now).values(): self.store.count(v, self.now)
            except (NoQuota, Refused, Lost) as e: self.log(f"Chưa lấy được số lượt xem: {e}")
        for i, why in jobs: n = len(self.table[i]["fair"]) if i in self.table else 0; kinds.setdefault((n == 0, "judge" if n >= 2 and self.table[i]["spread"] > S.GAP else "read"), []).append((i, why, n))
        lots = []
        for (first, role), x in kinds.items():
            if first: luck.shuffle(x)
            else: x.sort(key=lambda y: (sorted(self.models.get(y[0], ())), y[0])) # cùng lô thì cùng cần tránh một mô hình
            for k in range(0, len(x), c["batch"]): part = x[k:k + c["batch"]]; lots.append((first, role, tuple(sorted(set.intersection(*(self.models.get(i, set()) for i, _, _ in part)))), part))
        got = 0; bad = ""
        for turn in range(2): # lô nào có video AI không mở được thì hỏi riêng từng video, để một video lạ không làm hỏng cả lô
            if not lots: break
            again = []; ask = [(*look_job([self.vids[i] for i, _, _ in x], [place(self.vids[i], n, c["seconds"], self.past.get(i, ())) for i, _, n in x], first, self.cfg["viewer"]), used, role) for first, role, used, x in lots]
            for (first, role, used, x), job, (r, m) in zip(lots, ask, self.ai.many(ask, self.now)):
                if r is None:
                    bad = m
                    if re.search(r"HTTP 40[03]|không dùng được", m):
                        if len(x) > 1: again += [(first, role, used, [y]) for y in x]
                        else: self.store.do("update videos set tries = tries + 1 where id = ?", x[0][0])
                    continue
                by = {y["n"]: y for y in r["videos"]}; self.worked = True
                for k, (i, why, n) in enumerate(x, 1):
                    d = by.get(k)
                    if d is None: continue
                    if first and not d["about_ai"]: self.drop(i, "không nói về AI"); continue
                    a, b = job[2][k - 1][2:]; crit = {z: d[z] for z in S.WEIGHTS}
                    self.store.look(i, m, m, a, b, {"note": d["note"].strip(), "use": d["use"].strip(), "real": d["real"], "criteria": crit, "flaws": d["flaws"], **{z: d[z] for z in ("shelf", "topics") if z in d}}, S.quality(crit), self.now.isoformat()); got += 1; self.done[why] += 1
            lots = again
        if bad: self.log(f"  Còn sót: {hide(bad)[:200]}")
        return got

    def drop(self, i, why):
        """AI đã xem và thấy không thuộc bảng: ghi vào kết quả sàng để lần sau khỏi hỏi lại."""
        t = json.loads(self.store.video(i)["triage"] or "{}"); self.store.do("update videos set triage = ? where id = ?", json.dumps({**t, "kind": "other", "why": why}, ensure_ascii=False), i)

    def watch(self):
        """Trọn phần chấm của một lượt: vài đợt nối nhau, đợt sau chỉ gồm buổi mà điểm chưa đủ chắc."""
        self.learn(); began = self.ai.clock()
        for wave in range(self.core["waves"]):
            jobs = self.plan(wave)
            if not jobs or self.ai.clock() - self.start > LIMIT: break
            t = self.ai.clock(); got = self.look(jobs, wave); self.learn(); self.log(f"Đợt {wave + 1}: chấm {got} trong {len(jobs)} lượt cần chấm, {self.ai.clock() - t:.0f} giây")
            if not got: break
        self.done["seconds"] = self.ai.clock() - began; self.store.note("còn chờ", sum(x[1] >= self.core["chance"] and self.vids[i]["tries"] < 2 for i, x in self.fresh.items()))
        self.log(f"Có {len(self.pool)} buổi phỏng vấn đúng người, đã chấm {len(self.table)}, đủ chắc {len(self.keep)}. Lượt này chấm {self.done['fresh']} buổi mới, chấm thêm {self.done['again']} lượt, bỏ qua {self.done['skipped']} buổi khó vào bảng")

    def lesson(self):
        """Số đo của lượt này, để thấy tốn bao nhiêu token và một lượt chấm sai cỡ nào."""
        u = self.ai.spent; d = {"videos": len(self.table), "new": self.done["fresh"], "again": self.done["again"], "audit": 0, "skipped": self.done["skipped"], "seconds": round(self.done["seconds"]), "calls": u["câu"], "in": u["vào"], "out": u["ra"] + u["nghĩ"], "film": u["giây"], "noise": round(math.sqrt(self.noise), 2), "pairs": self.pairs}
        self.store.do("insert or replace into study values(?, ?)", self.now.isoformat(), json.dumps(d))
        self.log(f"Token: {u['câu']} câu hỏi, {u['vào']} vào, {u['ra'] + u['nghĩ']} ra (trong đó {u['nghĩ']} suy nghĩ), {u['giây'] // 60} phút video. Hôm nay TOP 10 đã dùng {self.ai.tokens_used()} trong phần {self.ai.cap}; một lượt chấm sai cỡ ±{math.sqrt(self.noise):.1f} điểm (từ {self.pairs} cặp)")

    # ---- Xếp hạng, không cần AI
    def score(self, r, t):
        r["f"] = round(S.freshness(r["shelf"], S.when(r["published"]), self.now), 2); r["m"] = self.who.fame(t)
        r["stats"] = self.nums.get(r["id"]); r["h"] = self.pull(r["stats"], r["published"]); w = self.cfg.get("popularity", {}).get("weight", 0)
        return round(S.rank_score(r["q"], r["f"], r["m"], r["penalty"], r["h"], w), 2)

    def rank(self):
        self.learn(); rows = self.pick
        for a, b in self.twins.items(): self.store.do("update videos set twin = ? where id = ?", b, a)
        for n, r in enumerate(rows, 1): r["rank"] = n
        for r in self.table.values(): self.store.save_result(r, self.now, f"lượt chấm thứ {len(r['looks'])}")
        ranks = {r["id"]: r["rank"] for r in rows}; seen = {b["video"]: b["first_in"] for b in self.store.q("select * from board")}; last = self.store.last_snap(); snaps = {}
        def snap(target, name):
            if name not in snaps: snaps[name] = (self.store.rows_of(last) if last else None) if name == "1h" else self.store.snap_at(target + timedelta(minutes=20), R.WINDOWS[name] / 4)
            return snaps[name]
        mv = R.moves(ranks, self.now, snap, seen)
        for r in rows:
            r["moves"] = mv[r["id"]]
            for name, m in r["moves"].items():
                old = (snaps[name] or {}).get(r["id"])
                if old: m["score"] = round(r["score"] - old[1], 2)
        return rows


def sane(rows, before, size):
    """Soát bảng trước khi đăng. Có gì lạ thì trả về lý do, và bảng cũ được giữ nguyên."""
    if [r["rank"] for r in rows] != list(range(1, len(rows) + 1)): return "thứ hạng không liền nhau"
    if len(rows) > size: return "bảng dài quá mức"
    if len({r["id"] for r in rows}) != len(rows): return "có video lặp lại"
    if any(round(a["score"], 2) < round(b["score"], 2) for a, b in zip(rows, rows[1:])): return "điểm không giảm dần"
    for r in rows:
        if not (0 <= r["score"] <= 100 and 0 <= r["q"] <= 100): return f"điểm ngoài khoảng ở {r['id']}"
        if abs(S.quality(r["criteria"]) - r["q"]) > .1: return f"điểm chất lượng không khớp công thức ở {r['id']}"
        if r["confidence"] < S.MIN_CONFIDENCE or not r["watched"]: return f"video chưa đủ điều kiện lọt vào bảng: {r['id']}"
    if len(before) >= 4 and len(rows) < len(before) / 2: return f"bảng đột ngột ngắn đi: {len(before)} còn {len(rows)}"


def upgrade(store):
    """Kho của đời bảng trước: bỏ các bảng dữ liệu không dùng nữa, và bắt đầu lịch sử thứ hạng mới, vì hạng trong 100 video đem so với hạng trong 10 video sẽ thành biến động giả. Các lượt chấm cũ vẫn giữ."""
    if store.note("đời bảng") == BOARD: return
    for t in ("profiles", "elo", "cups", "entries", "matches", "arena_snaps", "arena_runs", "quick"): store.do(f"drop table if exists {t}")
    for t in ("snaps", "snap_rows", "board", "score_log", "results"): store.do(f"delete from {t}")
    store.note("đời bảng", BOARD)


def update(data, cfg, net, keys, now, log, due=False, make=None):
    """Trọn một lượt. Trả về 'ok', 'skipped' (chưa tới giờ hoặc đang có lượt khác chạy) hoặc 'failed'."""
    os.makedirs(data, exist_ok=True); store = Store(os.path.join(data, "kho.db")); me = uuid.uuid4().hex
    try:
        last = store.one("select max(end) e from runs where ok = 1")["e"]
        if due and last and now - S.when(last) < timedelta(minutes=EVERY - 12): log("Chưa tới giờ cập nhật"); return "skipped"
        if not store.take(me, now): log("Đang có một lượt cập nhật khác chạy"); return "skipped"
        lines = []; say = lambda s: (lines.append(hide(s)), log(hide(s))); store.do("insert or replace into runs values(?, null, 0, '')", now.isoformat()); day = pacific(now); lim, tok = cfg["limits"], cfg["token"]; upgrade(store)
        yt = YouTube(net, store, keys["youtube"], day, lim["youtube_units_per_day"], lim["youtube_searches_per_day"]); ai = Gemini(net, store, keys["gemini"], day, lim["ai_calls_per_day"], lim["video_minutes_per_day"] * 60, say, tokens=int(tok["all_per_day"] * tok["top10_share"]), share=tok["top10_share"])
        if make: yt, ai = make(yt, ai)
        r = Run(store, yt, ai, cfg, now, say)
        for name, f in (("Xét lại danh sách", r.settle), ("Tìm video", r.discover), ("Đọc bảng hiện có", r.learn), ("Sàng lọc", r.triage), ("Chấm điểm", r.watch)): r.step(name, f)
        def fail(why): store.do("update runs set end = ?, note = ? where at = ?", now.isoformat(), "\n".join(lines)[-4000:], now.isoformat()); trouble(data, now, why); return "failed"
        if r.bad and not r.worked: return fail("; ".join(r.bad)) # không nguồn nào trả lời: bảng tính lại cũng chẳng có gì mới, giữ bảng cũ và nói thật
        rows = r.rank(); before = store.rows_of(store.last_snap()) if store.last_snap() and not store.note("đổi luật") else {}; why = sane(rows, before, r.board["size"])
        if why: say("Không đăng bảng mới: " + why); return fail(why)
        store.snapshot(now, rows); r.lesson(); publish(data, store, cfg, now, rows, r.bad, r); store.note("đổi luật", False); store.thin(now)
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

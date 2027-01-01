"""
Lượt cập nhật của một ngày: tìm buổi phỏng vấn mới, chấm những buổi có cơ hội vào TOP 10, xếp hạng lại, lưu bảng của ngày này rồi đăng. Không có gì mới thì không hỏi AI câu nào.
Chạy: python -m top100.run --data du-lieu [--if-due]. Có --if-due thì bỏ qua khi hôm nay đã có một lượt chạy xong (giờ bắt đầu một ngày: daily_at trong cau_hinh.json). Khoá lấy từ biến môi trường GEMINI_API_KEY và YOUTUBE_API_KEY.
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
from itertools import zip_longest

from . import learn as L
from . import ranking as R
from . import scoring as S
from .free import Free
from .gemini import Gemini
from .guests import AWAY, ECHO, Guests
from .hours import mark, pacific
from .judge import check_job, fold, look_job, place, read_job, settle, sift_job, text_job, unseen
from .net import Lost, Net, Refused, hide
from .publish import publish, trouble
from .store import Store
from .youtube import NoQuota, YouTube, find

LIMIT = 25 * 60 # giây: quá mức này thì không bắt đầu chấm thêm video, để lượt nào cũng kịp xếp hạng và đăng bảng
LOT, LOTS, WAIT = 30, 4, 6 # khi Gemini phải sàng tiêu đề thay: mỗi câu tối đa 30 video, mỗi lượt bốn câu để còn token mà xem; bấm chạy tay nhiều lần thì 6 giờ mới hỏi một lần
READ, RATE, TITLES = 30, 20, .4 # AI khác đọc mỗi câu 30 tiêu đề, chấm từ chữ mỗi câu 20 video; đọc tiêu đề lấy nhiều nhất bốn phần mười số câu của lượt
PATIENCE = 12 # giờ: AI khác mới đọc hôm nay thì phần còn lại chờ nó tới hôm sau. Cả lượt của ngày mà không AI nào đọc thì Gemini đọc thay ngay, vì mỗi ngày chỉ có một lượt
DRIFT = 3.0 # học trò đổi ý chưa tới chừng này điểm thì giữ điều nó đoán lúc trước, để thứ hạng không nhấp nhổm theo từng lần học lại
BOARD = 4 # đời của bảng. Đời 1 là TOP 100, đời 2 phải đợi Gemini chấm xong mới xếp, đời 3 chưa có thang so sánh. Luật khác thì thứ hạng không đem so với nhau được


class Run:
    def __init__(self, store, yt, ai, free, cfg, now, log):
        self.free = free; self.store, self.yt, self.ai, self.cfg, self.now, self.log, self.bad, self.worked = store, yt, ai, cfg, now, log, [], False
        self.start = ai.clock(); self.core = {"seconds": 45, "batch": 5, "fresh": 12, "looks": 3, "waves": 4, "chance": .2, "noise": 50.0, **cfg.get("core", {})}; self.board = {"size": 10, "same_person": 2, "each_company": 1, "least": 50, **cfg.get("board", {})}
        self.trusted = set(cfg.get("channels", {}).values()); self.scale = S.Scale(cfg.get("scale")); self.who = Guests(cfg); self.done = {"fresh": 0, "again": 0, "skipped": 0, "seconds": 0.0}; self.table = {}; self.pick = []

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
        rule = hashlib.sha256(json.dumps([BOARD, ECHO.pattern, *[self.cfg[k] for k in ("companies", "stars", "people", "min_seconds", "max_seconds", "max_age_days", "languages")]], ensure_ascii=False).encode()).hexdigest()[:16]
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
        # Lấy lại số liệu của mọi buổi đang phát, video trong bảng và video còn xét; 50 video chỉ tốn một đơn vị hạn mức
        old = list(dict.fromkeys(board + ids("select id from videos where state = 'live' limit 200") + ids("select id from videos where state in ('new', 'triaged', 'seen') order by checked limit 2000")))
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
        self.store.forget(i); self.store.do("update videos set triage = null, tries = 0 where id = ?", i); self.sort(v); self.log(f"Xét lại {i}: tiêu đề hoặc thời lượng đổi")

    # ---- Đọc tiêu đề: có phải buổi phỏng vấn trọn vẹn với đúng người không
    def patient(self): seen = self.store.note("AI khác đọc lúc"); return bool(seen) and self.now - S.when(seen) < timedelta(hours=PATIENCE)

    def triage(self):
        nums = self.store.stats(); hot = lambda v: S.freshness("fast", S.when(v["published"]), self.now) + (self.pull(nums.get(v["id"]), v["published"]) or 0) # số liệu YouTube, không tốn token
        rows = sorted(map(dict, self.store.q("select * from videos where state = 'new'")), key=lambda v: (-self.who.near(v), -hot(v), v["id"])); last = self.store.note("lần sàng"); wait = self.store.note("còn chờ") or 0
        if not rows or self.read(rows): return
        if self.patient(): self.log(f"AI khác đang hết lượt, {len(rows)} tiêu đề chờ hôm sau, không dùng token Gemini đọc thay"); return
        if wait >= 2 * self.core["fresh"]: self.log(f"Còn {wait} buổi đáng xem đang chờ, chưa cần hỏi thêm {len(rows)} tiêu đề"); return
        if len(rows) < LOT // 2 and len(self.pick) >= self.board["size"] and last and self.now - S.when(last) < timedelta(hours=WAIT): self.log(f"{len(rows)} tiêu đề mới, gom thêm rồi mới hỏi AI một lần cho đỡ tốn"); return
        lots = [rows[k:k + LOT] for k in range(0, len(rows), LOT)][:LOTS]; bad = ""; n = [0, 0]
        for lot, (r, m) in zip(lots, self.ai.many([(*sift_job(lot, self.cfg), []) for lot in lots], self.now)):
            if r is None: bad = m; continue
            by = {x["n"]: x for x in r["videos"]}; self.worked = True; self.store.note("lần sàng", self.now.isoformat())
            for k, v in enumerate(lot, 1):
                x = by.get(k)
                if x is None: self.store.do("update videos set tries = tries + 1, state = case when tries >= 2 then 'away' else 'new' end where id = ?", v["id"]); continue
                n[0] += 1; n[1] += self.told(v, self.clean(x), m)
        self.log(f"Sàng {n[0]} tiêu đề, {n[1]} là phỏng vấn đúng người" + (f"; còn sót: {hide(bad)[:200]}" if bad else ""))

    def clean(self, x): return {"format": "interview", **x, "kind": x["kind"] if x["ai"] else "other", "org": "" if x["org"] == "none" else x["org"]}
    def told(self, v, x, by):
        """Ghi kết quả đọc tiêu đề. Trả về có thuộc bảng không."""
        self.store.do("update videos set triage = ?, tries = 0 where id = ?", json.dumps({**x, "by": by}, ensure_ascii=False), v["id"]); self.sort(v); return self.who.refuse(x) is None

    def read(self, rows):
        """
        AI không phải Gemini đọc tiêu đề trước. Lần đầu nói rõ là người khác bàn tán hay nội dung khác thì thôi; nói là phỏng vấn hoặc đoạn cắt thì đọc lại lần hai, đứng cạnh những video khác; hai lần khác ý thì đọc lần ba rồi theo số đông.
        Trả về False khi không AI nào trả lời, lúc ấy mới phải nhờ tới Gemini.
        """
        rows = rows[:int(self.free.left() * TITLES / 2) * READ]; by = {v["id"]: v for v in rows}; votes = {i: [] for i in by}; said = dict.fromkeys(by, 0); split = 0
        def done(l): n = sum(f for _, _, f in l); return len(l) == 1 and l[0][0]["kind"] in ("about", "other") or len(l) > 1 and n * 2 != len(l)
        for turn in range(3):
            ids = [i for i in by if not done(votes[i]) and (said[i] or not turn)]; split = len(ids) if turn == 2 else 0
            if not ids: break
            random.Random(f"{self.now.isoformat()}{turn}").shuffle(ids); lots = [ids[k:k + READ] for k in range(0, len(ids), READ)]
            for lot, (r, m) in zip(lots, self.free.many([read_job([by[i] for i in lot], self.cfg) for lot in lots], self.now)):
                for n, i in enumerate(lot, 1):
                    if r is not None: said[i] += 1
                    if r and n in r: x = self.clean(r[n]); votes[i].append((x, m, self.who.refuse(x) is None))
        if not any(said.values()): return False
        self.worked = True; self.store.note("lần sàng", self.now.isoformat()); self.store.note("AI khác đọc lúc", self.now.isoformat()); n = [0, 0]
        for i, l in votes.items():
            if not done(l): # chưa đủ hai lần đọc hợp ý nhau: để lượt sau; AI đã trả lời đủ mà ba lượt vẫn vậy thì thôi
                if said[i] > 1: self.store.do("update videos set tries = tries + 1, state = case when tries >= 2 then 'away' else 'new' end where id = ?", i)
                continue
            yes = sum(f for _, _, f in l) * 2 > len(l); x, m, _ = next(y for y in l if y[2] == yes); n[0] += 1; n[1] += self.told(by[i], x, m)
        self.log(f"AI khác đọc {n[0]} tiêu đề, {n[1]} là phỏng vấn đúng người; {split} tiêu đề phải đọc lần thứ ba. Không tốn token Gemini"); return True

    def rate(self):
        """AI không phải Gemini chấm thử từ tiêu đề và mô tả: xen kẽ các buổi chưa xem với các video Gemini từng xem. Có nhóm sau thì học trò mới biết điểm chấm từ chữ đáng tin tới đâu."""
        self.learn(); have = self.store.texts(); new = [i for i in sorted(self.fresh, key=lambda i: (-self.fresh[i][0], i)) if i not in have]; old = [i for i in sorted(self.models) if i not in have]
        ids = [i for pair in zip_longest(old, new) for i in pair if i]; lots = [ids[k:k + RATE] for k in range(0, len(ids), RATE)][:self.free.left()]; n = 0
        if not lots: return
        for lot, (r, m) in zip(lots, self.free.many([text_job([self.vids[i] for i in lot], self.cfg["viewer"]) for lot in lots], self.now)):
            for i, q in zip(lot, r or ()): self.store.text(i, m, q, self.now.isoformat()); n += 1
        if n: self.worked = True
        self.log(f"AI khác chấm thử {n} video từ chữ, còn {len(ids) - n} video chưa chấm. Không tốn token Gemini")

    def verify(self):
        """
        Không đợi Gemini, nhưng buổi chưa ai xem muốn vào bảng thì AI khác phải đọc kỹ mô tả và xác nhận chính khách ấy có mặt trả lời. Không phải thì loại, rồi xét buổi kế tiếp.
        Tiêu đề hay gây nhầm: "Elon Musk's Endgame" là chương trình người khác nói về Elon Musk. Một lần đọc đôi khi sai (01/01/2027 một video giảng lại buổi nói chuyện đã lọt bảng như vậy),
        nên phải hai lời đáp độc lập, xếp thứ tự khác nhau và ưu tiên hai mô hình khác nhau, cùng nói có mặt; một lời nói không là loại.
        """
        self.learn(); n = [0, 0]
        for _ in range(6):
            ids = [r["id"] for r in self.ask]
            if not ids or not self.free.left(): break
            back = ids[::-1]; ask = lambda l, *a: check_job([self.vids[i] for i in l], [self.table[i]["key"] for i in l], *a)
            (r, m), (second, _) = self.free.many([ask(ids, self.cfg["viewer"]), ask(back)], self.now, spread=True); r = {ids[k - 1]: x for k, x in (r or {}).items()}; second = {back[k - 1]: x for k, x in (second or {}).items()}; sure = [i for i in ids if i in r and i in second]; out = [i for i in ids if i in r and not r[i][0] or second.get(i) is False]
            for i in out: self.drop(i, "mô tả cho thấy khách không có mặt")
            for i in sure:
                if i not in out: self.store.intro(i, m, r[i][1], r[i][2], self.now.isoformat())
            done = set(sure) | set(out); n[0] += len(done); n[1] += len(out)
            if not done: break # chưa đủ hai lời xác nhận thì chờ hôm sau
            self.worked = True; self.learn()
        if n[0]: self.log(f"AI khác đọc kỹ {n[0]} buổi sắp vào bảng, loại {n[1]} buổi không thấy khách có mặt. Không tốn token Gemini")

    # ---- Lõi chấm: đoán trước, xem lướt, tự đo độ chắc, chỉ xem thêm khi cần
    def pull(self, stats, published): return S.popularity(stats, S.when(published), self.now, self.cfg.get("popularity", {})) if published else None

    def quiet(self, v):
        """
        Kênh lạ, ít người xem: thường là nơi chép lại buổi nói chuyện cũ của người khác, mà mô tả vẫn hay nên học trò đoán điểm rất cao. Điểm đoán không đủ để đưa chúng lên bảng, và cũng không đáng tốn token Gemini.
        Có thêm người xem, hay kênh được ghi vào danh sách channels, thì lại xếp hạng như thường.
        """
        return v["channel_id"] not in self.trusted and ((self.nums.get(v["id"]) or {}).get("views") or 0) < self.board.get("quiet_views", 0)

    def learn(self):
        """
        Học lại từ mọi lượt chấm đã có, không gọi AI: thói quen của từng giám khảo, sai số của một lượt chấm, và học trò đoán điểm.
        Rồi tính lại điểm, độ tin cậy của mọi buổi đã xem, chọn 10 video, và đoán cơ hội vào bảng của những buổi chưa xem.
        """
        self.nums = self.store.stats(); looks = self.store.looks(); vids = {v["id"]: v for v in map(dict, self.store.q("select * from videos where title <> '' and state in ('triaged', 'seen', 'away')"))}; seen = {i: x for i, x in looks.items() if i in vids}
        tri = {i: json.loads(v["triage"] or "{}") for i, v in vids.items()}; texts = L.level(self.store.texts()); self.habit = L.habits({i: [(x["judge"], S.quality(x["criteria"])) for x in l] for i, l in seen.items()}); hs = {i: self.pull(self.nums.get(i), v["published"]) for i, v in vids.items()}
        mine = {i for i, v in vids.items() if v["state"] != "away" and self.who.refuse(tri[i]) is None}; self.pool = mine # video ngoài bảng đã chấm trước đây chỉ dùng để học
        folded = {i: fold(vids[i], tri[i], l, self.habit, self.who.company(tri[i])) for i, l in seen.items()}; self.noise, self.pairs = L.scatter({i: r["fair"] for i, r in folded.items()}, self.core["noise"])
        rows = [(L.features(vids[i], tri[i], hs[i], texts.get(i)), sum(r["fair"]) / len(r["fair"]), len(r["fair"])) for i, r in folded.items()]; was = getattr(self, "lessons", None); self.lessons = (rows, self.noise); self.pupil = p = self.pupil if was == self.lessons else L.Student(rows, self.noise); w = self.cfg.get("popularity", {}).get("weight", 0); self.table = {}
        prior = self.store.priors(); intro = self.store.intros(); self.as_ = lambda i: {"key": self.who.key(tri[i]), "seconds": vids[i]["seconds"], "published": vids[i]["published"]}
        talks = [(i, r, p.loo[n] if p.loo else p.mean) for n, (i, r) in enumerate(folded.items()) if i in mine and not r["fake"]]; known = [self.as_(i) for i, _, _ in talks] # học trò chỉ được góp ý bằng điều nó đoán khi chưa thấy điểm của chính video này
        for i in sorted(mine - set(seen)):
            if not any(R.again(k, self.as_(i)) for k in known): talks.append((i, unseen(vids[i], tri[i], self.who.company(tri[i]), intro.get(i), vids[i]["checked"]), p.guess(L.features(vids[i], tri[i], hs[i], texts.get(i))) if p.w else p.mean + .12 * (tri[i].get("k", 50) - 60))) # buổi đã chấm ở kênh khác thì thôi
        for i, r, g in talks:
            n, was = prior.get(i, (-1, 0)); g = was if n == len(r["fair"]) and abs(was - g) < DRIFT else g; r["guess"] = round(g, 2)
            r["key"] = self.who.key(tri[i]); q, r["confidence"], r["margin"], r["weight"] = L.blend(r["fair"], g, p.sd, self.noise); settle(r, q, self.scale); r["thought"] = round(self.scale(g), 1); r["score"] = self.score(r, tri[i]); r["status"] = S.status(r["confidence"], r["doubt"]); r["status"] = "quiet" if not r["looks"] and self.quiet(vids[i]) else "check" if r["status"] == "main" and not r["looks"] and i not in intro else r["status"]; r["tier"] = S.tier(r["score"]); self.table[i] = r
        b = self.board; firms = list(self.cfg["companies"]); top = lambda l: R.choose(l, b["size"], b["same_person"], firms, b["each_company"], b["least"]); self.keep, self.twins = R.dedupe([r for r in self.table.values() if r["status"] == "main"]); self.pick = top(self.keep); self.fresh = {}
        self.ask = [r for r in top(R.dedupe([r for r in self.table.values() if r["status"] in ("main", "check")])[0]) if r["status"] == "check"] # buổi đáng vào bảng, chỉ còn chờ xác nhận khách có mặt
        self.need = lambda i, v: R.need({"id": i, "key": self.who.key(tri[i]), "company": self.who.company(tri[i])}, self.pick, b["size"], b["same_person"], firms, b["each_company"])
        step = p.sd ** 2 / math.sqrt(p.sd ** 2 + self.noise) # một lượt xem thường kéo điểm chất lượng đi chừng này
        for i, r in self.table.items():
            if not r["looks"] and r["status"] != "quiet": mu = r["score"]; sd = math.hypot((.8 - w) * step * self.scale.gain, 1.5); line = self.need(i, r); self.fresh[i] = (mu, 1.0 if line is None else 1 - L.phi((line - mu) / sd), sd)
        self.vids = vids; self.models = {i: {x["model"] for x in l} for i, l in seen.items()}; self.past = {i: [(x["a"], x["b"]) for x in l if x.get("b")] for i, l in seen.items()}

    def plan(self, wave):
        """
        Tốn token Gemini vào đâu trong đợt này. Chấm thêm: buổi có thể vào bảng mà điểm chưa đủ chắc, hoặc đang ở trong bảng mà chưa có lời nhận xét viết cho người xem.
        Chấm lần đầu: trước hết là buổi đang đứng trong bảng mà chưa ai xem, rồi tới buổi học trò chưa dám đoán mà có đủ cơ hội vào bảng (kể cả buổi chờ xác nhận khách, khi AI khác nghỉ quá lâu). Buổi đã xếp hạng được mà đứng ngoài bảng thì không xem.
        """
        c = self.core; w = self.cfg.get("popularity", {}).get("weight", 0); jobs = []; top = {r["id"] for r in self.pick}
        for r in R.order(self.table.values()):
            i = r["id"]; line = self.need(i, r)
            if not r["looks"]: continue
            if self.vids[i]["tries"] < 2 and (r["status"] == "wait" and len(r["fair"]) < c["looks"] and (line is None or r["score"] + (.8 - w) * r["margin"] >= line) or i in top and not r["told"]): jobs.append((i, "again"))
        fresh = sorted((i for i in self.fresh if self.vids[i]["tries"] < 2), key=lambda i: (i not in top, -self.fresh[i][0], i)); blind = ("wait",) if self.patient() else ("wait", "check"); good = [i for i in fresh if i in top or self.table[i]["status"] in blind and self.fresh[i][1] >= c["chance"] and not wave] # các đợt sau trong cùng một lượt chỉ lo cho xong những buổi đang dở và buổi vừa được đẩy vào bảng
        if not wave: self.done["skipped"] = len(fresh) - len(good)
        for i in good:
            if len(jobs) < c["fresh"] and self.done["fresh"] + sum(k == "fresh" for _, k in jobs) < c["fresh"] and not any(R.again(self.as_(j), self.as_(i)) for j, _ in jobs): jobs.append((i, "fresh"))
        return jobs

    def look(self, jobs, wave):
        """Một đợt chấm. Lô được xáo trộn mỗi đợt để điểm không dính vào video đứng cạnh; mỗi video đổi đoạn xem và đổi mô hình so với các lượt trước của nó."""
        c = self.core; kinds = {}; luck = random.Random(f"{self.now.isoformat()}{wave}"); bare = [i for i, _ in jobs if i not in self.nums] # điểm có tính sức hút nên phải có số liệu trước đã
        if bare:
            try:
                for v in self.yt.details(bare, self.now).values(): self.store.count(v, self.now)
            except (NoQuota, Refused, Lost) as e: self.log(f"Chưa lấy được số lượt xem: {e}")
        for i, why in jobs: n = len(self.table[i]["fair"]) if i in self.table else 0; kinds.setdefault((n == 0, "judge" if n >= 2 else "read"), []).append((i, why, n))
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
        self.log(f"Có {len(self.pool)} buổi phỏng vấn đúng người, xếp hạng được {sum(r['status'] in ('main', 'check') for r in self.table.values())}, Gemini đã xem {sum(bool(r['looks']) for r in self.table.values())}. Lượt này xem {self.done['fresh']} buổi mới, xem thêm {self.done['again']} lượt, khỏi xem {self.done['skipped']} buổi ngoài bảng")

    def lesson(self):
        """Số đo của lượt này, để thấy tốn bao nhiêu token và một lượt chấm sai cỡ nào."""
        u = self.ai.spent; f = self.free.spent; self.log(f"AI không phải Gemini: {f['câu']} câu hỏi, {f['token']} token, miễn phí"); d = {"videos": sum(bool(r["looks"]) for r in self.table.values()), "new": self.done["fresh"], "again": self.done["again"], "audit": 0, "skipped": self.done["skipped"], "seconds": round(self.done["seconds"]), "calls": u["câu"], "in": u["vào"], "out": u["ra"] + u["nghĩ"], "film": u["giây"], "noise": round(math.sqrt(self.noise), 2), "pairs": self.pairs, "other": f["token"]}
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
        for r in self.table.values():
            self.store.prior(r["id"], len(r["fair"]), r["guess"])
            if r["looks"] or r in rows: self.store.save_result(r, self.now, f"lượt chấm thứ {len(r['looks'])}" if r["looks"] else "chưa xem, đoán từ chữ")
        ranks = {r["id"]: r["rank"] for r in rows}; seen = {b["video"]: b["first_in"] for b in self.store.q("select * from board")}; last = self.store.last_snap(); snaps = {}
        def snap(target, name):
            if name not in snaps: snaps[name] = (self.store.rows_of(last) if last else None) if name == "1h" else self.store.snap_at(target, R.WINDOWS[name] / 4)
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
        if r["looks"] and abs(S.quality(r["criteria"]) - r["q"]) > .1: return f"điểm chất lượng không khớp công thức ở {r['id']}"
        if r["confidence"] < S.MIN_CONFIDENCE or bool(r["looks"]) != bool(r["watched"]): return f"video chưa đủ điều kiện lọt vào bảng: {r['id']}"
    if len(before) >= 4 and len(rows) < len(before) / 2: return f"bảng đột ngột ngắn đi: {len(before)} còn {len(rows)}"


def upgrade(store):
    """Kho của đời bảng trước: bỏ các bảng dữ liệu không dùng nữa, và bắt đầu lịch sử thứ hạng mới, vì hạng trong 100 video đem so với hạng trong 10 video sẽ thành biến động giả. Các lượt chấm cũ vẫn giữ."""
    if store.note("đời bảng") == BOARD: return
    for t in ("profiles", "elo", "cups", "entries", "matches", "arena_snaps", "arena_runs", "quick"): store.do(f"drop table if exists {t}")
    for t in ("snaps", "snap_rows", "board", "score_log", "results", "priors"): store.do(f"delete from {t}")
    store.note("đời bảng", BOARD)


def update(data, cfg, net, keys, now, log, due=False, make=None):
    """Trọn một lượt. Trả về 'ok', 'skipped' (hôm nay đã cập nhật hoặc đang có lượt khác chạy) hoặc 'failed'."""
    os.makedirs(data, exist_ok=True); store = Store(os.path.join(data, "kho.db")); me = uuid.uuid4().hex
    try:
        last = store.one("select max(end) e from runs where ok = 1")["e"]
        if due and last and S.when(last) >= mark(now, cfg["daily_at"]): log("Hôm nay đã cập nhật rồi, mỗi ngày chỉ một lần"); return "skipped"
        if not store.take(me, now): log("Đang có một lượt cập nhật khác chạy"); return "skipped"
        lines = []; say = lambda s: (lines.append(hide(s)), log(hide(s))); store.do("insert or replace into runs values(?, null, 0, '')", now.isoformat()); day = pacific(now); lim, tok = cfg["limits"], cfg["token"]; upgrade(store)
        yt = YouTube(net, store, keys["youtube"], day, lim["youtube_units_per_day"], lim["youtube_searches_per_day"]); ai = Gemini(net, store, keys["gemini"], day, lim["ai_calls_per_day"], lim["video_minutes_per_day"] * 60, say, tokens=int(tok["all_per_day"] * tok["top10_share"]), share=tok["top10_share"])
        if make: yt, ai = make(yt, ai)
        r = Run(store, yt, ai, Free(net, store, day, cfg.get("free_ai", {}), say), cfg, now, say)
        for name, f in (("Xét lại danh sách", r.settle), ("Tìm video", r.discover), ("Đọc bảng hiện có", r.learn), ("Sàng lọc", r.triage), ("Chấm từ chữ", r.rate), ("Xác nhận khách", r.verify), ("Chấm điểm", r.watch), ("Xác nhận khách lần cuối", r.verify)): r.step(name, f)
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

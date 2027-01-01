"""
Đấu trường AI: khoảng 200 video đấu từng cặp theo thể thức Thụy Sĩ, Gemini làm trọng tài, Elo giữ thứ hạng lâu dài.
Mỗi video chỉ được xem một lần để lập hồ sơ; mọi trận sau chỉ đọc hồ sơ nên rất ít token. AI chỉ so từng tiêu chí, còn mọi phép tính nằm ở elo.py.
Trạng thái nằm hết trong kho dữ liệu: hết hạn mức hay máy tắt giữa chừng thì lượt sau làm tiếp đúng trận đang dở, và mỗi trận chỉ được cộng Elo đúng một lần.
"""
import json
import os
import random
import re
from datetime import timedelta

from . import elo as E
from . import judge as J
from . import ranking as R
from . import scoring as S
from .hours import portion
from .net import hide
from .publish import write

PROFILE_ASK = J.DATA + """You write compact factual profiles of YouTube videos about artificial intelligence. A referee will later compare videos using only your profiles, without seeing the videos. For every video you get title, length, date, description and either a few short clips, each announced as "Video n, clip c", or notes that earlier viewers wrote about clips they watched, each marked "clip c".
Write in plain English, dense and concrete: names, numbers, methods. No praise, no filler. Use only what the clips or notes, title and description really contain; never add facts from your own knowledge. The whole profile of one video should be 220 to 380 words.
- english: the main spoken language of the video is English (without clips, judge by title and description). about_ai: the video is mainly about artificial intelligence. reused: clearly a re-upload or a compilation of other people's footage without added value.
- topic: at most 15 words.
- claims: 2 to 4 main points the video makes, each at most 30 words.
- evidence: 3 to 6 concrete things seen or heard in the clips that support or weaken the claims, each with its clip number c, at most 30 words. What only the title or description says is no evidence. kind: demo (shown working), data (numbers, benchmarks), source (paper, document, named expert), reasoning (mechanism explained), assertion (only stated).
- novel: what goes beyond common knowledge at its date, at most 30 words; "nothing notable" if so.
- value: what a viewer can do or decide with it, at most 30 words.
- limits: weaknesses, unverified or doubtful claims, sponsorship, padding, at most 35 words.
- why: natural Vietnamese with full diacritics (tiếng Việt có đủ dấu), at most 26 words: why this video is worth watching, concretely. Never write "video này".
Return one entry for every video, with its number n.
"""
KINDS = ("demo", "data", "source", "reasoning", "assertion")
PROFILE = J.obj(videos=J.arr(J.obj(n=J.num(1, 99), english=J.YES, about_ai=J.YES, reused=J.YES, topic=J.STR, claims=J.arr(J.STR, 1), evidence=J.arr(J.obj(c=J.num(1, 9), kind=J.enum(*KINDS), text=J.STR), 1), novel=J.STR, value=J.STR, limits=J.STR, why=J.STR)))

MATCH_ASK = J.DATA + """You are the referee of independent matches between two YouTube videos about artificial intelligence, A and B. Judge every match on its own, only from the two profiles given. Today is %s.
criteria: exactly six letters, in this order. A = A is better, B = B is better, T = no clear difference.
1 accuracy: claims backed by shown data, demonstrations or named sources; unverified or doubtful claims count against.
2 usefulness: what an interested viewer can do or decide afterwards.
3 depth: mechanisms, trade-offs and limits instead of slogans.
4 novelty: facts or insight beyond common knowledge at the video's date.
5 relevance today: still matters and is not outdated now.
6 clarity: well-structured, easy to follow.
Being listed first, a longer profile, famous names or confident wording are no advantage. Use T honestly, but decide when there is a real difference.
evidence: 1 to 4 evidence numbers that decided the match, exactly as printed (such as A02, B01). If the profiles do not contain enough to compare the two, return an empty list.
reason: natural Vietnamese with full diacritics (tiếng Việt có đủ dấu), at most 22 words, naming the videos only as A and B. Use only facts and numbers from the profiles.
Return one entry for every match, with its match_id.
"""
# Bằng chứng và lý do phải đứng trước chữ cái: mô hình nhẹ viết lần lượt từ trên xuống, bắt nó chọn trước rồi mới nêu lý do thì nó chọn theo cảm tình.
# Đo ngày 31/12/2026 trên hồ sơ thật (72 cặp, hỏi cả hai thứ tự, gemini-3.1-flash-lite): đảo thứ tự mà kết quả trái ngược giảm từ 25 % xuống 11 %, tương quan tăng từ khoảng 0,5 lên 0,8, token không tăng.
MATCH = J.obj(matches=J.arr(J.obj(match_id={"type": "integer"}, evidence=J.arr(J.STR), reason=J.STR, criteria=J.arr(J.enum("A", "B", "T")))))
NUMBER = re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*")


def clock(t): return f"{t // 60}:{t % 60:02d}"


def sheet(p, side):
    """Hồ sơ như trọng tài đọc được. Bằng chứng đánh số A01, A02… để câu trả lời chỉ được dẫn số có thật."""
    ev = " ".join(f"{side}{n:02d} ({e['kind']}) {e['text']}" for n, e in enumerate(p["evidence"], 1))
    return f"[{side}] {p['date']}, {p['minutes']} min. {p['topic']}\nClaims: {' | '.join(p['claims'])}\nEvidence: {ev}\nNew: {p['novel']}\nValue: {p['value']}\nLimits: {p['limits']}"


def swap(t):
    """Trọng tài thấy hai video theo thứ tự đã đảo thì đổi lại tên A và B trong lời giải thích."""
    return re.sub(r"\b[AB]\b", lambda m: "B" if m[0] == "A" else "A", t)


SPLIT = "Hai trọng tài không cùng kết luận nên lấy trung bình hai lần chấm."


def told(good, win):
    """
    Lời giải thích và bằng chứng để đăng, lấy của trọng tài có kết luận trùng với kết quả cuối. Trước đây lấy của trọng tài thứ nhất, nên có trận ghi thắng mà lời lại khen bên thua.
    Hai trọng tài trái ngược nhau thành ra hoà thì không mượn lời của ai cả, nói thẳng là họ không cùng kết luận.
    """
    agree = [k for k in good if k.get("alone", win) == win]
    if not agree: return SPLIT if len({k["alone"] for k in good}) > 1 else next((k["reason"] for k in good if k["reason"]), ""), [r for k in good for r in k["refs"][:2]][:4]
    best = next((k for k in agree if k["reason"] and (win == .5 or any(r["a"] == (win == 1) for r in k["refs"]))), None) or next((k for k in agree if k["reason"]), agree[0]); return best["reason"], best["refs"]


def verdict(d, pa, pb, flip):
    """
    Soát câu trả lời của trọng tài rồi đưa về đúng thứ tự gốc. pa, pb là hồ sơ của video a và b; flip là trọng tài đã đọc b trước.
    Trả về None nếu sai khuôn. Bằng chứng không có thật thì bỏ; không còn bằng chứng nào thì hold = True (tạm hoãn). Con số trong lời giải thích mà hồ sơ không có là con số bịa, lời ấy không được dùng.
    """
    crit = d["criteria"]
    if len(crit) != len(E.CONTENT): return None
    first, second = (pb, pa) if flip else (pa, pb); refs, fake = [], 0
    for r in dict.fromkeys(x.strip().upper() for x in d["evidence"]):
        m = re.fullmatch(r"([AB])0*(\d{1,2})", r); p = m and (first if m[1] == "A" else second)
        if not m or not 1 <= int(m[2]) <= len(p["evidence"]): fake += 1; continue
        e = p["evidence"][int(m[2]) - 1]; refs.append({"a": (m[1] == "A") != flip, "t": e["t"], "text": e["text"], "kind": e["kind"]})
    votes = [.5 if x == "T" else 1.0 if (x == "A") != flip else 0.0 for x in crit]; said = d["reason"].strip()[:400]; known = {x.replace(",", ".") for p in (pa, pb) for x in NUMBER.findall(sheet(p, "A"))}
    odd = [x for x in NUMBER.findall(said) if len(x) > 1 and x.replace(",", ".") not in known]
    return {"votes": votes, "raw": "".join(crit), "refs": refs[:4], "fake": fake, "hold": not refs, "reason": "" if odd else swap(said) if flip else said, "odd": bool(odd)}


class Arena:
    def __init__(self, run):
        self.run, self.store, self.ai, self.cfg, self.now, self.log = run, run.store, run.ai, run.cfg, run.now, run.log; self.c = E.settings(run.cfg); self.day = self.ai.day
        self.got = {"profiles": 0, "matches": 0, "checks": 0, "held": 0, "void": 0, "odd": 0, "fake": 0, "lost": 0, "asked": 0, "seconds": 0.0}; self.settled = 0; self.old = set()
        self.began = {k: self.store.used(self.day, "ai:" + k) for k in ("profile", "match", "check")}
        if self.c["on"]: self.ai.caps.update({k: self.c["calls_per_day"] for k in ("profile", "match", "check")})

    def season(self):
        """Đổi số mùa trong cấu hình là mở lại đấu trường từ đầu: mọi video về Elo khởi đầu, bỏ các trận cũ, giữ nguyên hồ sơ. Dùng khi cách chấm đã đổi nhiều nên kết quả cũ không còn so được."""
        new = self.c["season"]; old = self.store.note("mua") or 1
        if new == old: return
        self.store.db.execute("begin immediate")
        try:
            for t in ("matches", "entries", "cups", "arena_snaps"): self.store.do(f"delete from {t}")
            self.store.do("update elo set elo = ?, base = ?, games = 0, w = 0, d = 0, l = 0, active = 0, last = null", self.c["elo"], self.c["elo"]); self.store.note("k", self.c["k"]); self.store.note("mua", new); self.store.db.execute("commit")
        except BaseException: self.store.db.execute("rollback"); raise
        self.log(f"  Mở mùa {new}: mọi video bắt đầu lại từ Elo {self.c['elo']}")

    # ---- Ngân sách
    def count(self, sql, *a): return self.store.one(sql, *a)["n"]
    def filed(self): return self.count("select count(*) n from profiles p join videos v on v.id = p.video where p.state = 'ok' and v.state not in ('gone', 'skip')")
    def building(self): return self.filed() < self.c["pool"]
    def film(self): return 0 if not self.c["on"] else self.c["video_share_build"] if self.building() else self.c["video_share"]
    def roster(self): return [r["video"] for r in self.store.q("select video from elo where active = 1")] if self.c["on"] else []

    def used(self): return sum(self.store.used(self.day, "ai:" + k) for k in ("profile", "match", "check"))
    def total(self):
        """Số câu hỏi đấu trường được dùng hôm nay: mức đặt trong cấu hình, hoặc ít hơn nếu Google đã báo hạn mức thấp hơn."""
        s = self.ai.spare(); return self.c["calls_per_day"] if s is None else min(self.c["calls_per_day"], int(self.used() + s))
    def shares(self):
        b = dict(self.c["budget_build" if self.building() else "budget"]); total = self.total()
        if total and self.used() / total > .85: b["match"] += b["profile"]; b["profile"] = 0 # gần hết hạn mức: thôi lập hồ sơ mới, dành cho các trận
        return b, total
    def room(self, kind, least=1):
        """Số câu còn được hỏi cho việc này trong lượt chạy này: phần của giờ, trừ những câu lượt này đã hỏi, và không vượt phần của cả ngày."""
        b, total = self.shares(); cap = total * b[kind]; used = self.store.used(self.day, "ai:" + kind); hour = portion(10 ** 6, cap, self.began[kind], self.now, least, 2.5 if self.building() else 1.3) - (used - self.began[kind])
        return int(max(0, min(hour, cap - used, total - self.used())))

    # ---- Lập hồ sơ: mỗi video một lần
    def wanted(self):
        """Video nên lập hồ sơ, đáng xem nhất đứng trước: điểm chấm nhanh nếu đã có, chưa có thì lời đoán theo tiêu đề (trừ bớt vì chưa ai xem)."""
        out = []
        for v in self.store.q("select v.* from videos v left join profiles p on p.video = v.id where v.state in ('seen', 'triaged') and v.lang in ('en', '') and v.twin is null and (p.video is null or (p.state = 'try' and p.tries < 3))"):
            r = self.run.table.get(v["id"]); out.append((r["score"] if r else self.guess(v) - 8, v["id"], v))
        out.sort(key=lambda x: (-x[0], x[1])); return out
    def thin(self):
        """Hồ sơ mới viết từ nhận xét cũ thì còn mỏng: khi dư thời lượng video miễn phí, xem thật vài đoạn rồi viết lại, video đứng cao trước. Elo và lịch sử giữ nguyên."""
        out = [(self.hope(v["id"]), v["id"], v) for v in self.store.q("select v.*, p.json sheet from videos v join profiles p on p.video = v.id where p.state = 'ok' and p.tries < 3 and v.state not in ('gone', 'skip')") if json.loads(v["sheet"]).get("from") == "notes"]
        out.sort(key=lambda x: (-x[0], x[1])); return out
    def guess(self, v): f = self.run.fresh.get(v["id"]) if hasattr(self.run, "fresh") else None; return f[0] if f else v["priority"]

    def profile(self):
        c = self.c["profile"]; want = self.wanted(); need = self.c["pool"] - self.filed()
        if need <= 0: # kho đã đủ: chỉ thêm vài video có tiềm năng hơn mức giữa của kho
            mid = sorted(self.hope(r["id"]) for r in self.pool()); mid = mid[len(mid) // 2] if mid else 0; want = [x for x in want if x[0] >= mid]; need = c["fresh"]
        calls = self.room("profile"); film = int(self.ai.video_daily * self.film()); used = self.store.used(self.day, "video:profile"); left = min(self.ai.left(), portion(10 ** 6, film, used, self.now, 270, 2.5 if self.building() else 1.3), film - used); jobs, lot, got = [], [], 0
        want = want[:need]; texts = [v for _, i, v in want if self.known(i) >= c["enough"]][:calls * c["texts"]]; done = {v["id"] for v in texts} # đã có đủ nhận xét của các lần xem trước thì dùng lại, khỏi xem thêm
        for k in range(0, len(texts), c["texts"]): jobs.append([(v, sorted((x["a"], x["b"], x["note"].strip()) for x in self.seen(v["id"]))) for v in texts[k:k + c["texts"]]])
        for _, i, v in ([x for x in want if x[1] not in done] + self.thin())[:max(0, calls - len(jobs)) * c["batch"]]:
            sec = min(c["seconds"], v["seconds"]); past = [(x["a"], x["b"]) for x in self.looks.get(i, []) if x["a"] is not None]; spots = []
            for k in range(max(1, min(c["clips"], v["seconds"] // max(1, sec)))):
                s = J.place(v, k, sec, past + spots)
                if s in spots or s[1] - s[0] < 15: break
                spots.append(s)
            if not spots: spots = [J.spot(v, 0, sec)]
            cost = sum(b - a for a, b in spots)
            if cost > left: break
            left -= cost; lot.append((v, sorted(spots)))
            if len(lot) == c["batch"]: jobs.append(lot); lot = []
        if lot: jobs.append(lot)
        for turn in range(2):
            if not jobs: break
            again = []
            for lot, (r, m) in zip(jobs, self.ai.many([self.ask_profile(x) for x in jobs], self.now, tag="profile", viet=("why",))):
                if r is None:
                    if len(lot) > 1 and re.search(r"HTTP 40[03]|không dùng được", m): again += [[x] for x in lot] # một video lạ không được làm hỏng cả lô
                    elif re.search(r"HTTP 40[03]|không dùng được", m): self.fail(lot[0][0]["id"])
                    else: self.why = m
                    continue
                by = {d["n"]: d for d in r["videos"]}
                for n, (v, spots) in enumerate(lot, 1):
                    if n in by: got += self.file(v, spots, by[n], m)
                    else: self.fail(v["id"])
            jobs = again
        self.got["profiles"] = got

    def ask_profile(self, lot):
        text, clips = [], []
        for n, (v, spots) in enumerate(lot, 1):
            text.append(f"Video {n}: <<<{v['title']}>>> ({v['seconds'] // 60} min {v['seconds'] % 60} s, {v['published'][:10]})\n<<<{J.brief(v)}>>>" + "".join(f"\nclip {k} ({clock(s[0])} to {clock(s[1])}): <<<{s[2]}>>>" for k, s in enumerate(spots, 1) if len(s) > 2))
            if len(spots[0]) == 2: clips += [(f"Video {n}, clip {k} ({clock(a)} to {clock(b)}):", v["id"], a, b) for k, (a, b) in enumerate(spots, 1)]
        return PROFILE_ASK + "\n" + "\n\n".join(text), PROFILE, clips

    def seen(self, i):
        """Các đoạn mà lượt chấm nhanh đã thật sự xem, kèm nhận xét."""
        return [x for x in self.looks.get(i, []) if x["a"] is not None and x["b"] and x["judge"] != "xem trọn" and x.get("note", "").strip()]
    def known(self, i): return sum(x["b"] - x["a"] for x in self.seen(i))

    def fail(self, i): self.store.do("insert into profiles(video, state, tries, at) values(?, 'try', 1, ?) on conflict(video) do update set tries = tries + 1, at = excluded.at", i, self.now.isoformat())

    def file(self, v, spots, d, model):
        """Cất hồ sơ. Đoạn nào ở phút thứ mấy là do máy ghi, không phải AI nói. Nhận xét của các lượt chấm nhanh trước đây cũng được dùng lại làm bằng chứng."""
        now = self.now.isoformat(); bad = "không nói tiếng Anh" if not d["english"] else "không nói về AI" if not d["about_ai"] else "đăng lại nội dung của người khác" if d["reused"] else ""
        if bad: self.store.do("insert or replace into profiles(video, json, state, model, at) values(?, ?, 'out', ?, ?)", v["id"], json.dumps({"why": bad}, ensure_ascii=False), model, now); return 0
        ev = [{"kind": e["kind"], "t": list(spots[e["c"] - 1][:2]), "text": e["text"].strip()[:260]} for e in d["evidence"] if 1 <= e["c"] <= len(spots) and e["text"].strip()][:6]
        if not ev: self.fail(v["id"]); return 0
        if len(spots[0]) == 2: ev += [{"kind": "seen", "t": [x["a"], x["b"]], "text": x["note"].strip()[:260]} for x in self.seen(v["id"])][:2]
        p = {k: d[k].strip()[:320] for k in ("topic", "novel", "value", "limits", "why")} | {"from": "clips" if len(spots[0]) == 2 else "notes", "watched": sum(s[1] - s[0] for s in spots) + (self.known(v["id"]) if len(spots[0]) == 2 else 0), "claims": [x.strip()[:260] for x in d["claims"] if x.strip()][:4], "evidence": ev, "date": v["published"][:7], "minutes": max(1, round(v["seconds"] / 60))}; size = lambda: E.tokens(sheet(p, "A"))
        while size() > self.c["profile"]["high"] and len(p["evidence"]) > 3: p["evidence"].pop() # quá dài thì bớt bằng chứng cuối, không cắt giữa câu
        self.store.do("insert or replace into profiles(video, json, state, tokens, model, at) values(?, ?, 'ok', ?, ?, ?)", v["id"], json.dumps(p, ensure_ascii=False), size(), model, now)
        self.store.do("insert or ignore into elo(video, elo, base, joined) values(?, ?, ?, ?)", v["id"], self.c["elo"], self.c["elo"], now); return 1

    # ---- Giải đấu
    def hope(self, i): r = self.run.table.get(i); return r["score"] if r else 50.0
    def pool(self): return [dict(r) for r in self.store.q("select e.*, e.video id, v.title, v.seconds, v.published, v.channel from elo e join profiles p on p.video = e.video and p.state = 'ok' join videos v on v.id = e.video where v.state not in ('gone', 'skip')")]

    def gather(self):
        """Chọn kho thi đấu cho giải mới, bỏ video trùng nội dung (giữ bên Elo cao hơn), rồi đặt lại điểm Swiss về 0. Elo giữ nguyên."""
        all_ = E.standing(self.pool()); keep = []
        for v in all_:
            v["points"] = self.sheets[v["id"]]["claims"]; twin = next((k for k in keep if R.alike(k, v) >= .62), None)
            if twin: self.store.do("update profiles set state = 'twin' where video = ?", v["id"]); self.log(f"  {v['id']} trùng nội dung với {twin['id']}, không thi đấu nữa")
            else: keep.append(v)
        ids = E.active([{"id": v["id"], "elo": v["elo"], "games": v["games"], "w": v["w"], "hope": self.hope(v["id"]), "on": v["active"]} for v in keep], self.c)
        if len(ids) < self.c["min_field"]: self.log(f"  Mới có {len(ids)} hồ sơ, cần ít nhất {self.c['min_field']} để mở giải"); return None
        self.store.db.execute("begin immediate")
        try:
            self.store.do("update elo set active = 0"); cup = self.count("select coalesce(max(id), 0) + 1 n from cups"); self.store.do("insert into cups values(?, ?, null, ?, ?)", cup, self.now.isoformat(), min(self.c["rounds"], len(ids) - 1), len(ids))
            for i in ids: self.store.do("update elo set active = 1 where video = ?", i); self.store.do("insert into entries(cup, video) values(?, ?)", cup, i)
            self.store.db.execute("commit")
        except BaseException: self.store.db.execute("rollback"); raise
        self.log(f"  Mở giải {cup}: {len(ids)} video, {min(self.c['rounds'], len(ids) - 1)} vòng"); return self.cup()

    def cup(self): return self.store.one("select c.*, (select coalesce(max(round), 0) from matches where cup = c.id) round from cups c where ended is null order by id desc limit 1")

    def draw(self, cup):
        """Ghép vòng kế tiếp. Chỉ gọi khi mọi trận của vòng trước đã xong."""
        n = cup["round"] + 1; here = [dict(r) for r in self.store.q("select t.video id, t.points, t.bye, e.elo from entries t join elo e on e.video = t.video join videos v on v.id = t.video join profiles p on p.video = t.video where t.cup = ? and v.state not in ('gone', 'skip') and p.state = 'ok' order by t.video", cup["id"])]
        met, old = set(), set()
        for r in self.store.q("select a, b, cup from matches where cup > ?", cup["id"] - 12): (met if r["cup"] == cup["id"] else old).add(frozenset((r["a"], r["b"])))
        pairs, byes = E.pair(here, met, n == 1, f"{cup['id']}|{n}", old); luck = random.Random(f"dao|{cup['id']}|{n}"); self.store.db.execute("begin immediate")
        try:
            for a, b in pairs: self.store.do("insert into matches(cup, round, a, b, state, flip) values(?, ?, ?, ?, 'wait', ?)", cup["id"], n, a, b, luck.randrange(2))
            for i in byes: self.store.do("update entries set bye = 1, points = points + ? where cup = ? and video = ?", self.c["bye"], cup["id"], i) # miễn đấu: có điểm Swiss, Elo giữ nguyên
            self.store.db.execute("commit")
        except BaseException: self.store.db.execute("rollback"); raise
        return len(pairs)

    def ranks(self): return {v["id"]: n for n, v in enumerate(E.standing(self.pool()), 1)}

    def size(self):
        """Số trận mỗi câu hỏi: hồ sơ càng dài thì càng ít, câu trả lời hay lỗi thì bớt, tốt thì thêm."""
        b = self.c["batch"]; l = [E.tokens(sheet(p, "A")) for p in self.sheets.values()]; each = 2 * sum(l) / len(l) + 12 if l else 900
        return max(b["min"], min(b["max"], int(self.store.note("so-tran") or b["start"]), int(b["tokens"] / each)))

    def ask(self, lot, turned=False):
        """Một câu hỏi cho nhiều trận độc lập. turned: đảo thứ tự hai video so với lần hỏi đầu."""
        text = [f"=== match_id {m['id']}\n" + "\n".join(sheet(self.sheets[i], s) for i, s in zip((m["b"], m["a"]) if bool(m["flip"]) != turned else (m["a"], m["b"]), "AB")) for m in lot]
        return MATCH_ASK % self.now.date().isoformat() + "\n" + "\n\n".join(text), MATCH, []

    def referee(self, lots, tag, turned=False, avoid=None, role="read"):
        """Hỏi trọng tài. Trả về {mã trận: (kết luận, mô hình)}; trận nào không có câu trả lời dùng được thì không có mặt."""
        out = {}; asked = sum(map(len, lots)); jobs = [(*self.ask(l, turned), tuple(sorted({avoid[m["id"]] for m in l if m["id"] in avoid})) if avoid else (), role) for l in lots]
        for l, (r, model) in zip(lots, self.ai.many(jobs, self.now, tag=tag, viet=("reason",))):
            if r is None: self.why = model; asked -= len(l); continue
            by = {d["match_id"]: d for d in r["matches"]}
            for m in l:
                v = verdict(by[m["id"]], self.sheets[m["a"]], self.sheets[m["b"]], bool(m["flip"]) != turned) if m["id"] in by else None
                if v is None: self.got["lost"] += 1; continue
                self.got["fake"] += v["fake"]; self.got["odd"] += v["odd"]; out[m["id"]] = (v, model)
        self.got["asked"] += asked; return out

    def judge(self, m, calls):
        """Kết quả của trận theo mọi lần chấm: trung bình phiếu của từng tiêu chí, rồi nhân hệ số thời gian của đúng lúc này."""
        va, vb = self.store.video(m["a"]), self.store.video(m["b"]); ta, tb = (E.time_factor(E.age_days(S.when(v["published"]), self.now), self.c) for v in (va, vb)); votes = [sum(x) / len(calls) for x in zip(*(k["votes"] for k in calls))]
        crowd = E.crowd_votes(self.nums.get(m["a"]), self.nums.get(m["b"]), self.c); return {**E.final(votes, crowd, ta, tb, self.c), "votes": votes, "crowd": crowd, "ta": ta, "tb": tb}

    def rounds(self, cup):
        """Chấm mọi trận đang chờ của vòng này trong phần ngân sách của giờ. Trả về True nếu vòng đã xong."""
        rank = self.ranks(); wait = [dict(r) for r in self.store.q("select * from matches where cup = ? and state = 'wait'", cup["id"])]; alive = {v["id"] for v in self.pool()}
        for m in [m for m in wait if m["a"] not in alive or m["b"] not in alive]: self.settle(m, None); wait.remove(m) # một bên vừa bị xoá hay không còn hợp lệ
        games = {r["video"]: r["games"] for r in self.store.q("select video, games from elo")}
        wait.sort(key=lambda m: (min(games[m["a"]], games[m["b"]]) >= self.c["official"], E.edge(rank[m["a"]], rank[m["b"]], self.c), m["id"])) # thiếu ngân sách thì trận ảnh hưởng Top 100 đấu trước
        n = self.size(); wait = wait[:self.room("match") * n]
        if wait:
            lots = [wait[k:k + n] for k in range(0, len(wait), n)]
            if len(lots) > 1 and len(lots[-1]) < self.c["batch"]["min"]: tail = lots[-2] + lots[-1]; h = (len(tail) + 1) // 2; lots[-2:] = [tail[:h], tail[h:]]
            got = self.referee(lots, "match"); calls = {i: [v | {"by": m}] for i, (v, m) in got.items()}; by = {m["id"]: m for m in wait}
            for m in wait:
                if m["id"] not in got and got: self.store.do("update matches set tries = tries + 1 where id = ?", m["id"]); m["tries"] += 1
            self.second(by, calls, rank); held = [i for i, x in calls.items() if all(k["hold"] for k in x)]
            for i, x in calls.items():
                good = [k for k in x if not k["hold"]]
                if i in held:
                    self.got["held"] += 1
                    if len(x) > 1 or by[i]["tries"] >= 2: self.settle(by[i], None, x) # hai trọng tài đều nói thiếu bằng chứng
                    else: self.store.do("update matches set tries = tries + 1 where id = ?", i) # tạm hoãn, giờ sau hỏi lại
                else: self.settle(by[i], good, x)
            for m in wait:
                if m["id"] not in calls and m["tries"] >= 3: self.settle(m, None) # ba lần đều không có câu trả lời dùng được: bỏ trận, Elo giữ nguyên
        return not self.count("select count(*) n from matches where cup = ? and state = 'wait'", cup["id"])

    def second(self, by, calls, rank):
        """Trọng tài thứ hai: mô hình khác, thứ tự hai video đảo lại. Chỉ cho trận kiểm tra ngẫu nhiên, trận thiếu hay mâu thuẫn bằng chứng, trận sát nút, và trận quanh ngưỡng Top 100."""
        luck = random.Random(f"soat|{self.now.isoformat()}"); order = {"random": 0, "clash": 1, "near": 2, "edge": 3}; todo = []
        for i, x in sorted(calls.items()):
            k, m = x[0], by[i]; f = self.judge(m, [k]); win = f["result"]; k["alone"] = win
            clash = k["hold"] or k["odd"] or k["fake"] > 0 or (win != .5 and not any(r["a"] == (win == 1) for r in k["refs"])) # bên thắng không có bằng chứng nào được dẫn
            why = E.recheck({"gap": f["gap"], "clash": clash, "ra": rank[m["a"]], "rb": rank[m["b"]]}, self.c, luck.random())
            if why: todo.append((order[why], E.edge(rank[m["a"]], rank[m["b"]], self.c), i, why))
        n = self.size(); todo = sorted(todo)[:self.room("check") * n]
        if not todo: return
        avoid = {i: calls[i][0]["by"] for _, _, i, _ in todo}; ms = [by[i] for _, _, i, _ in todo]; ms.sort(key=lambda m: avoid[m["id"]]); got = self.referee([ms[k:k + n] for k in range(0, len(ms), n)], "check", True, avoid, "judge"); why = {i: w for _, _, i, w in todo}
        for i, (v, m) in got.items(): v["alone"] = self.judge(by[i], [v])["result"]; calls[i].append(v | {"by": m, "why": why[i]}); self.got["checks"] += 1

    def settle(self, m, good, calls=()):
        """
        Chốt một trận trong một lần ghi: kết quả, điểm Swiss và Elo của cả hai bên cùng đổi, hoặc không gì đổi cả. good None: không đủ bằng chứng, Elo giữ nguyên, mỗi bên nửa điểm Swiss.
        Trận đã chốt rồi thì không làm gì nữa, nên không bao giờ cộng Elo hai lần.
        """
        now = self.now.isoformat(); c = self.c; f = self.judge(m, good) if good else None; self.store.db.execute("begin immediate")
        try:
            if self.store.do("update matches set state = ?, at = ? where id = ? and state = 'wait'", "done" if f else "void", now, m["id"]) != 1: self.store.db.execute("rollback"); return False
            win = f["result"] if f else .5; talk = [{x: k[x] for x in ("by", "raw", "votes", "alone", "why", "hold") if x in k} for k in calls]; ea, eb = (self.store.one("select elo from elo where video = ?", i)["elo"] for i in (m["a"], m["b"])); d = 0.0
            if f:
                _, _, d = E.elo(ea, eb, win, c["k"]); said, refs = told(good, win)
                note = {k: f[k] for k in ("votes", "crowd")} | {k: round(f[k], 3) for k in ("sa", "fa", "ta", "tb")} | {"reason": said, "refs": refs, "calls": talk, "told": 1}; self.settled += 1; self.got["matches"] += 1
                for i, dd, r in ((m["a"], d, win), (m["b"], -d, 1 - win)): self.store.do(f"update elo set elo = elo + ?, games = games + 1, {'w' if r == 1 else 'l' if r == 0 else 'd'} = {'w' if r == 1 else 'l' if r == 0 else 'd'} + 1, last = ? where video = ?", dd, now, i)
            else: note = {"calls": talk}; self.got["void"] += 1
            for i, r in ((m["a"], win), (m["b"], 1 - win)): self.store.do("update entries set points = points + ? where cup = ? and video = ?", r, m["cup"], i)
            self.store.do("update matches set json = ?, result = ?, ea = ?, eb = ?, delta = ? where id = ?", json.dumps(note, ensure_ascii=False), win if f else None, ea, eb, d, m["id"]); self.store.db.execute("commit"); return True
        except BaseException: self.store.db.execute("rollback"); raise

    def load(self):
        self.looks = self.store.looks(); self.nums = self.store.stats(); self.sheets = {r["video"]: json.loads(r["json"]) for r in self.store.q("select video, json from profiles where state = 'ok'")}; self.why = ""

    def play(self):
        """Phần đấu trường của một lượt: lập thêm hồ sơ, rồi đấu tiếp giải đang dở tới khi hết phần ngân sách của giờ."""
        if not self.c["on"]: return
        t = self.ai.clock(); self.season(); self.load(); self.old = set(self.sheets); self.compact(); self.profile(); self.load_again()
        for _ in range(4 * self.c["rounds"]):
            if self.room("match", 0 if self.got["matches"] else 1) < 1 or self.ai.clock() - self.run.start > 1800: break
            cup = self.cup()
            if cup is None:
                cup = self.gather()
                if cup is None: break
            if not self.count("select count(*) n from matches where cup = ? and state = 'wait'", cup["id"]):
                if cup["round"] >= cup["rounds"] or not self.draw(cup): self.store.do("update cups set ended = ? where id = ?", self.now.isoformat(), cup["id"]); continue
                cup = self.cup(); cost = cup["n"] / 2 / self.size()
            before = self.got["matches"] + self.got["void"]
            if not self.rounds(cup): break
            if self.got["matches"] + self.got["void"] == before or self.room("match", 0) < cup["n"] / 2 / self.size() * .6: # không còn đủ cho phần lớn vòng sau
                if cup["round"] >= cup["rounds"]: self.store.do("update cups set ended = ? where id = ?", self.now.isoformat(), cup["id"])
                break
        g = self.got; g["seconds"] = self.ai.clock() - t
        if g["asked"] >= 10: # tự chỉnh số trận mỗi câu hỏi theo chất lượng câu trả lời
            bad = (g["lost"] + g["fake"] + g["odd"]) / g["asked"]; n = self.size(); self.store.note("so-tran", max(self.c["batch"]["min"], n - 1) if bad > .1 else min(self.c["batch"]["max"], n + 1) if bad < .03 else n)
        cup = self.cup(); self.log(f"Đấu trường: thêm {g['profiles']} hồ sơ ({self.filed()} tất cả), {g['matches']} trận, {g['checks']} trận chấm lại, {g['void']} trận không đủ bằng chứng, {g['seconds']:.0f} giây" + (f"; giải {cup['id']} vòng {cup['round']}/{cup['rounds']}" if cup else ""))
        self.log("  Câu hỏi và token: " + ", ".join(f"{k} {v['câu']} câu, {v['vào']} vào, {v['ra']} ra" for k, v in self.ai.by.items()) + (f"; dừng vì: {hide(self.why)[:160]}" if self.why else ""))

    def load_again(self): w = self.why; self.load(); self.why = w

    def compact(self):
        """Giữ kho gọn: trận cũ hơn 14 ngày bỏ lời giải thích, cũ hơn 60 ngày thì cộng vào mốc Elo gốc rồi xoá. Tổng Elo không đổi."""
        old = (self.now - timedelta(days=14)).isoformat(); self.store.do("update matches set json = null where json is not null and at < ?", old); dead = (self.now - timedelta(days=60)).isoformat(); self.store.db.execute("begin immediate")
        try:
            for r in self.store.q("select a, b, delta from matches where at < ? and state = 'done'", dead):
                for i, d in ((r["a"], r["delta"]), (r["b"], -r["delta"])): self.store.do("update elo set base = base + ? where video = ?", d, i)
            self.store.do("delete from matches where at < ?", dead); self.store.do("delete from entries where cup not in (select cup from matches) and cup in (select id from cups where ended is not null)"); self.store.db.execute("commit")
        except BaseException: self.store.db.execute("rollback"); raise
        self.store.do("delete from arena_runs where at < ?", (self.now - timedelta(days=60)).isoformat()); self.store.do("delete from arena_snaps where at < ? and substr(at, 12, 2) <> '05'", (self.now - timedelta(days=35)).isoformat())

    # ---- Soát ngược và đăng
    def audit(self):
        """Tính lại Elo của mọi video từ mốc gốc và nhật ký trận. Lệch dù một chút là có trận bị cộng thiếu hoặc cộng hai lần: không đăng."""
        want = {r["video"]: r["base"] for r in self.store.q("select video, base from elo")}
        for r in self.store.q("select a, b, delta, ea, eb, result from matches where state = 'done'"):
            if abs(self.c["k"] * (r["result"] - E.expected(r["ea"], r["eb"])) - r["delta"]) > 1e-6 and self.store.note("k") == self.c["k"]: return "có trận mà mức đổi Elo không khớp công thức"
            want[r["a"]] += r["delta"]; want[r["b"]] -= r["delta"]
        for r in self.store.q("select * from elo"):
            if abs(r["elo"] - want[r["video"]]) > 1e-3: return f"Elo của {r['video']} không khớp nhật ký trận"
            if r["games"] != r["w"] + r["d"] + r["l"]: return f"số trận của {r['video']} không khớp"
        n = len(want)
        if n and abs(sum(want.values()) / n - self.c["elo"]) > 1e-3: return "tổng Elo bị lệch"

    def measure(self):
        """Đo trọng tài: hai lần chấm độc lập có cùng kết quả không (chỉ tính các trận kiểm tra ngẫu nhiên), và có thiên về video đứng trước không."""
        same = far = n = first = second = 0
        for r in self.store.q("select json from matches where state = 'done' and json is not null order by id desc limit 1500"):
            calls = json.loads(r["json"])["calls"]
            for k in calls: first += k["raw"].count("A"); second += k["raw"].count("B")
            if len(calls) == 2 and calls[1].get("why") == "random" and not any(k.get("hold") for k in calls): x, y = calls[0]["alone"], calls[1]["alone"]; n += 1; same += x == y; far += abs(x - y) == 1
        return {"pairs": n, "same": round(same / n, 3) if n else None, "opposite": round(far / n, 3) if n else None, "first": round(first / (first + second), 3) if first + second >= 60 else None}

    def publish(self, data):
        if not self.c["on"]: return
        if not hasattr(self, "sheets"): self.load()
        self.store.note("k", self.store.note("k") or self.c["k"]); why = self.audit()
        if why: raise ValueError("không đăng đấu trường: " + why)
        now, c = self.now, self.c; t = now.isoformat(); pool = E.standing(self.pool()); done = [v for v in pool if v["games"] >= c["official"]][:c["leaders"]]; open_ = [v for v in pool if v["games"] < c["official"]]; rank = {v["id"]: n for n, v in enumerate(done, 1)}; alive = {v["id"] for v in pool}
        last = self.store.one("select max(at) a from arena_snaps where at < ?", t)["a"]; rows = lambda at: {r["video"]: (r["rank"], r["elo"]) for r in self.store.q("select * from arena_snaps where at = ?", at)} if at else None
        spans = {}
        for k, back in R.WINDOWS.items():
            at = last if k == "1h" else self.store.one("select max(at) a from arena_snaps where at <= ?", (now - back + timedelta(minutes=20)).isoformat())["a"]
            spans[k] = rows(at) if at and (k == "1h" or S.when(at) >= now - back - back / 4) else None
        if self.settled or last is None: # chỉ có mốc mới khi có trận mới, nên không bao giờ có biến động giả
            for v in pool: self.store.do("insert or replace into arena_snaps values(?, ?, ?, ?)", t, v["id"], rank.get(v["id"]), round(v["elo"], 3))
        else: spans["1h"] = {v["id"]: (rank.get(v["id"]), v["elo"]) for v in pool}
        shift = {k: E.moves(rank, {i: r for i, (r, _) in s.items() if r} if s is not None else None, alive) for k, s in spans.items()}; cup = self.cup() or self.store.one("select c.*, (select coalesce(max(round), 0) from matches where cup = c.id) round from cups c order by id desc limit 1")
        points = {r["video"]: r["points"] for r in self.store.q("select video, points from entries where cup = ?", cup["id"])} if cup else {}; seen = {r["video"] for r in self.store.q("select distinct video from arena_snaps where rank is not null and at < ?", t)}
        def card(v):
            i = v["id"]; x = self.store.video(i); p = self.sheets[i]; s = self.nums.get(i) or {}; old = (spans["1h"] or {}).get(i); mv = {}
            for k in R.WINDOWS:
                m = shift[k].get(i) if i in rank else None; mv[k] = {"state": "none"} if m is None else {"state": "re" if i in seen and k != "1h" else "new"} if m == "new" else {"state": "up" if m > 0 else "down" if m < 0 else "same", "by": abs(m)}
            return {"id": i, "title": x["title"], "channel": x["channel"], "thumb": x["thumb"], "seconds": x["seconds"], "published": x["published"], "lang": "en", "rank": rank.get(i, 0), "moves": mv, "elo": round(v["elo"], 1), "change": round(v["elo"] - old[1], 1) if old else None,
                    "points": points.get(i), "games": v["games"], "w": v["w"], "d": v["d"], "l": v["l"], "time": round(E.time_factor(E.age_days(S.when(x["published"]), now), c), 3), "stats": {k: s.get(k) for k in ("views", "likes", "dislikes", "comments", "at")} if s else None, "why": p["why"], "topic": p["topic"], "active": bool(v["active"])}
        top = [card(v) for v in done]; wait = [card(v) for v in sorted(open_, key=lambda v: (-v["games"], -v["elo"], v["id"])) if v["games"]] + [card(v) for v in open_ if not v["games"]]; title = {v["id"]: v["title"] for v in pool}
        if [x["rank"] for x in top] != list(range(1, len(top) + 1)) or any(a["elo"] < b["elo"] for a, b in zip(top, top[1:])): raise ValueError("không đăng đấu trường: thứ hạng không khớp Elo")
        g, by = self.got, self.ai.by; used = {k: int(self.store.used(self.day, "ai:" + k)) for k in ("profile", "match", "check")}; b, total = self.shares(); uses = 2 * (g["matches"] + g["void"]); scan, sec = self.run.scan
        mon = {"calls": self.ai.spent["câu"], "tokens": self.ai.spent["vào"] + self.ai.spent["ra"] + self.ai.spent["nghĩ"], "arena": {k: by.get(k, {"câu": 0, "vào": 0, "ra": 0}) for k in ("profile", "match", "check")}, "used": used, "cap": total, "share": b, "film_left": int(self.ai.left() // 60),
               "limits": {m: self.ai.limit(m) for m in sorted({x for v in (self.ai.models or {}).values() for x in v}) if self.ai.limit(m)}, "profiles": g["profiles"], "matches": g["matches"], "checks": g["checks"], "void": g["void"], "check_rate": round(g["checks"] / g["matches"], 3) if g["matches"] else None,
               "reuse": round(max(0, uses - g["profiles"]) / uses, 3) if uses else None, "batch": self.size(), "bad": g["lost"] + g["fake"] + g["odd"], "seconds": round(g["seconds"]), "scan": scan, "scan_seconds": round(sec, 1), "paid": self.ai.paid, "judge": self.measure(), "profile_tokens": self.count("select coalesce(round(avg(tokens)), 0) n from profiles where state = 'ok'")}
        for k in mon["arena"]: mon["arena"][k] = dict(zip(("calls", "in", "out"), mon["arena"][k].values()))
        if self.settled or g["profiles"]: self.store.do("insert or replace into arena_runs values(?, ?)", t, json.dumps(mon))
        folder = os.path.join(data, "dau-truong"); keep = set()
        for x in top + wait: self.detail(folder, x, title, t); keep.add(x["id"] + ".json")
        if os.path.isdir(folder):
            for f in os.listdir(folder):
                if f not in keep: os.remove(os.path.join(folder, f))
        all_ = lambda w: self.count(f"select count(*) n from matches where state = 'done' {w}")
        write(os.path.join(data, "dau-truong.json"), {"v": 1, "updated": t, "next": (now + timedelta(minutes=60)).isoformat(), "every": 60, "rule": {"k": c["k"], "elo": c["elo"], "win": c["win"], "official": c["official"], "rounds": c["rounds"], "pool": c["pool"], "size": c["leaders"], "time": c["time"], "engagement": c["engagement"],
            "weights": {k: round(v, 4) for k, v in E.shares(c["weights"], [k for k in E.CROWD if k != "dislikes"] if c["engagement"] else []).items()}, "names": E.NAMES}, "cup": {"id": cup["id"], "round": cup["round"], "rounds": cup["rounds"], "n": cup["n"], "started": cup["started"], "ended": cup["ended"], "played": all_(f"and cup = {cup['id']}")} if cup else None,
            "counts": {"profiles": len(pool), "active": len(self.roster()), "official": len(top), "matches": all_(""), "queue": len(self.wanted())}, "videos": top, "wait": wait, "monitor": mon})

    def detail(self, folder, x, title, t):
        """Trang riêng của một video: hồ sơ, đường Elo và 30 trận gần nhất, nhìn từ phía video ấy."""
        i = x["id"]; p = self.sheets[i]; line, games = {}, []
        for m in self.store.q("select * from matches where (a = ? or b = ?) and state <> 'wait' order by id", i, i):
            mine = m["a"] == i; foe = m["b"] if mine else m["a"]; d = json.loads(m["json"]) if m["json"] else {}; e = m["ea"] if mine else m["eb"]; dd = m["delta"] if mine else -m["delta"]; turn = lambda v: v if mine else 1 - v
            if m["state"] == "done": line[m["at"]] = round(e + dd, 1) # nhiều trận trong một giờ thì lấy Elo sau trận cuối
            f = self.store.video(foe); reason = re.sub(r"\b[Vv]ideo ([AB])\b", r"\1", d.get("reason", "")); fa = d.get("fa"); alone = [k.get("alone") for k in d.get("calls", [])]
            if "told" not in d and len(set(alone)) > 1 and alone[0] != m["result"]: reason = SPLIT # trận chốt trước khi có told(): lời đã cất là của trọng tài thua
            games.append({"id": m["id"], "at": m["at"], "cup": m["cup"], "round": m["round"], "foe": foe, "title": f["title"] if f else title.get(foe, ""), "result": None if m["result"] is None else turn(m["result"]), "mine": None if fa is None else round(fa if mine else 100 - fa, 1), "votes": [turn(v) for v in d.get("votes", [])], "crowd": {k: turn(v) for k, v in d.get("crowd", {}).items()},
                          "time": [d["ta"], d["tb"]][::1 if mine else -1] if "ta" in d else None, "elo": round(e, 1), "change": round(dd, 1), "reason": reason if mine else swap(reason), "refs": [{"mine": r["a"] == mine, "t": r["t"], "kind": r["kind"], "text": r["text"]} for r in d.get("refs", [])], "calls": len(d.get("calls", []))})
        write(os.path.join(folder, i + ".json"), {"v": 1, "updated": t, **x, "profile": p, "history": [[a, e] for a, e in line.items()][-400:], "matches": games[-30:][::-1]})

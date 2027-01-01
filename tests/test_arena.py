"""Kiểm thử ngược đấu trường: công thức, ghép cặp, hạn mức, và những chỗ dễ sai nhất (cộng Elo hai lần, biến động giả, trọng tài bịa bằng chứng)."""
import json
import os
import random
import re
import tempfile
import time
import unittest
from datetime import timedelta

from tests.fake import CFG, NOW, World, vid
from top100 import arena as A
from top100 import elo as E
from top100.gemini import Gemini, quotas
from top100.net import Refused
from top100.run import update
from top100.store import Store

KEYS = {"gemini": "AIzaKHOA_BI_MAT_1", "youtube": "AIzaKHOA_BI_MAT_2"}
C = E.settings({}); W = C["weights"]
ON = {**CFG, "triage_batches": 9, "arena": {"on": True, "min_field": 6, "calls_per_day": 3000}, "limits": {**CFG["limits"], "ai_calls_per_day": 9000}}
def arena(**k): return {**ON, "arena": {**ON["arena"], **k}}


class Formula(unittest.TestCase):
    def test_settings(self):
        self.assertAlmostEqual(sum(W.values()), 1); self.assertEqual((C["pool"], C["leaders"], C["elo"], C["k"], C["rounds"], C["official"], C["win"]), (200, 100, 1500, 32, 4, 10, 10)); self.assertEqual((C["batch"]["min"], C["batch"]["max"], C["budget"]), (5, 10, {"profile": .2, "match": .6, "check": .2}))
        self.assertEqual(E.settings({"arena": {"k": 24, "time": {"days": 60}}})["time"], {"floor": .6, "gain": .4, "days": 60})
        for bad in ({"weights": {"accuracy": .5}}, {"leaders": 300}, {"k": 0}, {"budget": {"match": .9}}, {"time": {"floor": 0}}):
            with self.assertRaises(ValueError, msg=bad): E.settings({"arena": bad})
    def test_time_factor(self):
        for d, x in ((0, 1), (30, .8), (90, .7), (3650, .6 + .4 / (1 + 3650 / 30))): self.assertAlmostEqual(E.time_factor(d, C), x)
        f = [E.time_factor(d, C) for d in range(0, 4000, 7)]; self.assertTrue(all(a > b > .6 for a, b in zip(f, f[1:]))); self.assertEqual(E.age_days(NOW + timedelta(days=1), NOW), 0, "đồng hồ lệch cũng không cho hệ số trên 1"); self.assertAlmostEqual(E.age_days(NOW - timedelta(hours=36), NOW), 1.5)
    def test_weights_move_to_content(self):
        a = E.shares(W, []); self.assertEqual([round(a[k], 6) for k in E.CONTENT], [.3, .2, .15, .15, .1, .1]); self.assertNotIn("views", a)
        for crowd in ([], ["views"], ["views", "likes", "comments"], list(E.CROWD)): s = E.shares(W, crowd); self.assertAlmostEqual(sum(s.values()), 1); self.assertAlmostEqual(s["accuracy"] / s["clear"], 3, msg="tỉ lệ trong nhóm nội dung không đổi")
        self.assertEqual({k: round(v, 6) for k, v in E.shares(W, E.CROWD).items()}, W)
    def test_crowd(self):
        x, y = {"views": 1000, "likes": 50, "comments": 9}, {"views": 5000, "likes": 52, "dislikes": 3}; self.assertEqual(E.crowd_votes(x, y, C), {}, "mặc định chỉ hiển thị, không tính điểm"); on = E.settings({"arena": {"engagement": True}})
        self.assertEqual(E.crowd_votes(x, y, on), {"views": 0.0, "likes": .5}, "thiếu ở một bên thì bỏ cho cả hai"); self.assertEqual(E.crowd_votes({"dislikes": 5}, {"dislikes": 500}, on), {"dislikes": 1.0}); self.assertEqual(E.crowd_votes(None, y, on), {})
    def test_final(self):
        f = E.final([1] * 6, {}, 1, 1, C); self.assertEqual((f["fa"], f["fb"], f["result"]), (100, 0, 1)); f = E.final([.5] * 6, {}, .8, .8, C); self.assertEqual((f["fa"], f["result"]), (50, .5))
        f = E.final([1, 0, 1, 0, 1, 0], {}, 1, 1, C); self.assertAlmostEqual(f["fa"], 55); self.assertEqual(f["result"], 1, "chênh đúng 10 điểm là thắng"); f = E.final([1, 0, 1, 0, 0, .5], {}, 1, 1, C); self.assertAlmostEqual(f["fa"], 50); self.assertEqual(f["result"], .5)
        old = E.time_factor(365, C); self.assertEqual(E.final([.5] * 6, {}, 1, old, C)["result"], 1, "ngang nội dung thì video mới thắng"); self.assertEqual(E.final([0, 0, 0, 0, .5, .5], {}, 1, old, C)["result"], 0, "video cũ hay hơn rõ thì vẫn thắng")
        r = random.Random(1)
        for _ in range(500):
            v = [r.choice((0, .25, .5, .75, 1)) for _ in range(6)]; ta, tb = r.uniform(.6, 1), r.uniform(.6, 1); f, g = E.final(v, {}, ta, tb, C), E.final([1 - x for x in v], {}, tb, ta, C); self.assertAlmostEqual(f["fa"], g["fb"]); self.assertEqual(f["result"], 1 - g["result"], "đổi chỗ A và B thì kết quả phải đối xứng"); self.assertAlmostEqual(f["fa"] + f["fb"], 100)
    def test_elo(self):
        self.assertEqual(E.elo(1500, 1500, 1), (1516, 1484, 16)); self.assertEqual(E.elo(1500, 1500, .5), (1500, 1500, 0)); a, b, d = E.elo(1400, 1600, 1); self.assertAlmostEqual(d, 32 * (1 - 1 / (1 + 10 ** .5))); self.assertAlmostEqual(a + b, 3000); self.assertAlmostEqual(E.elo(1600, 1400, 1)[2], 32 - d, msg="cửa trên thắng thì được ít"); self.assertLess(E.elo(1600, 1400, .5)[2], 0)
        self.assertAlmostEqual(E.expected(1500, 1500), .5); self.assertAlmostEqual(E.expected(1900, 1500), 10 / 11)
    def test_moves_ignore_deleted(self):
        self.assertEqual(E.moves({"b": 1, "c": 2, "n": 3}, {"a": 1, "b": 2, "c": 3}, {"b", "c", "n"}), {"b": 0, "c": 0, "n": "new"}, "a bị xoá thì b và c không được tính là tăng hạng"); self.assertEqual(E.moves({"c": 1, "b": 2}, {"b": 1, "c": 2}, {"b", "c"}), {"c": 1, "b": -1}); self.assertEqual(E.moves({"a": 1}, None, {"a"}), {"a": None})
    def test_recheck(self):
        m = {"gap": 60, "clash": False, "ra": 3, "rb": 5}; self.assertEqual(E.recheck(m, C, .5), ""); self.assertEqual(E.recheck(m, C, .06), "random"); self.assertEqual(E.recheck({**m, "clash": True}, C, .5), "clash"); self.assertEqual(E.recheck({**m, "gap": -13}, C, .5), "near"); self.assertEqual(E.recheck({**m, "gap": 7}, C, .5), "near"); self.assertEqual(E.recheck({**m, "ra": 104}, C, .5), "edge")
        r = random.Random(3); n = sum(E.recheck(m, C, r.random()) == "random" for _ in range(20000)) / 20000; self.assertTrue(.05 <= n <= .10, n)


class Swiss(unittest.TestCase):
    def play(self, n, rounds, seed):
        r = random.Random(seed); p = {i: {"id": i, "points": 0, "elo": 1500 + r.choice((0, r.gauss(0, 80))), "bye": 0} for i in range(n)}; met = set(); same = all_ = 0
        for k in range(1, rounds + 1):
            pairs, byes = E.pair(list(p.values()), met, k == 1, f"{seed}{k}"); flat = [i for x in pairs for i in x] + byes; self.assertEqual(sorted(flat), sorted(p), "mỗi video đúng một trận hoặc một lượt miễn đấu mỗi vòng")
            for a, b in pairs: self.assertNotIn(frozenset((a, b)), met, "không gặp lại đối thủ trong cùng giải"); met.add(frozenset((a, b))); same += p[a]["points"] == p[b]["points"]; all_ += 1
            if n >= 2 * rounds: self.assertEqual(len(byes), n % 2)
            for i in byes: self.assertFalse(p[i]["bye"] and n >= 2 * rounds, "không ai được miễn đấu hai lần"); p[i]["bye"] = 1; p[i]["points"] += 1
            for a, b in pairs: w = r.choice((0, .5, 1)); p[a]["points"] += w; p[b]["points"] += 1 - w
        return same / max(1, all_)
    def test_rules(self):
        for n in list(range(2, 24)) + [57, 200, 201]:
            for seed in range(6 if n < 60 else 2): x = self.play(n, 4, seed)
            if n >= 200: self.assertGreater(x, .9, "phần lớn cặp phải cùng điểm Swiss")
    def test_first_round_by_elo(self):
        p = [{"id": i, "points": 0, "elo": 1000 + i * 10, "bye": 0} for i in range(40)]; pairs, _ = E.pair(p, set(), True, "x"); self.assertTrue(all(abs(a - b) == 1 for a, b in pairs)); same = [{**x, "elo": 1500} for x in p]; self.assertNotEqual(E.pair(same, set(), True, "x"), E.pair(same, set(), True, "y"), "bằng Elo thì bốc thăm")
    def test_loser_keeps_playing(self): p = [{"id": i, "points": i // 2, "elo": 1500, "bye": 0} for i in range(8)]; pairs, _ = E.pair(p, set(), False, "x"); self.assertEqual(sorted(i for x in pairs for i in x), list(range(8))); self.assertTrue(all(a // 2 == b // 2 for a, b in pairs))
    def test_old_rivals_avoided(self): p = [{"id": i, "points": 0, "elo": 1500 - i, "bye": 0} for i in range(4)]; self.assertEqual(E.pair(p, set(), False, "x", {frozenset((0, 1))})[0], [(0, 2), (1, 3)])
    def test_active(self):
        v = lambda i, elo=1500, games=0, hope=50, on=0: {"id": f"v{i:04d}", "elo": elo, "games": games, "w": 0, "hope": hope, "on": on}; l = [v(i, 1900 - i, 20, on=1) for i in range(300)] + [v(1000 + i, hope=90 - i) for i in range(60)] + [v(2000 + i, 1500 + i, 5, on=1) for i in range(80)]; x = E.active(l, C); s = set(x)
        self.assertEqual((len(x), len(s)), (200, 200)); self.assertTrue({f"v{i:04d}" for i in range(100)} <= s, "nhóm dẫn đầu giữ chỗ"); self.assertTrue({f"v{i:04d}" for i in range(100, 130)} <= s, "video sát ngưỡng"); self.assertGreaterEqual(len(s & {f"v{1000 + i:04d}" for i in range(60)}), 30, "video mới có phần"); self.assertIn("v1000", s); self.assertGreaterEqual(len(s & {f"v{2000 + i:04d}" for i in range(80)}), 30, "video chưa đủ trận được đấu tiếp")
        self.assertEqual(len(E.active(l[:37], C)), 37); back = [v(i, 1900 - i, 20, on=int(i < 130)) for i in range(400)]; self.assertGreaterEqual(len([i for i in E.active(back, C) if i >= "v0130"]), 10, "video cũ được gọi lại")


def sheet_(n, ev=2): return {"topic": f"t{n}", "novel": "n", "value": "v", "limits": "l", "why": "w", "claims": [f"score {n}5 percent"], "evidence": [{"kind": "data", "t": [10 * k, 10 * k + 9], "text": f"fact {n}{k}"} for k in range(ev)], "date": "2026-11", "minutes": 12}


class Referee(unittest.TestCase):
    pa, pb = sheet_(1), sheet_(2, 3)
    def v(self, flip=False, **k): return A.verdict({"criteria": list("ABTABT"), "evidence": ["A01", "B02"], "reason": "A có số đo rõ hơn B", **k}, self.pa, self.pb, flip)
    def test_order_is_undone(self):
        x, y = self.v(), self.v(True); self.assertEqual(x["votes"], [1, 0, .5, 1, 0, .5]); self.assertEqual(y["votes"], [0, 1, .5, 0, 1, .5]); self.assertEqual(y["reason"], "B có số đo rõ hơn A"); self.assertEqual([(r["a"], r["text"]) for r in x["refs"]], [(True, "fact 10"), (False, "fact 21")]); self.assertEqual([(r["a"], r["text"]) for r in y["refs"]], [(False, "fact 20"), (True, "fact 11")])
    def test_made_up_evidence(self):
        x = self.v(evidence=["A09", "C01", "B03"]); self.assertEqual((x["fake"], len(x["refs"]), x["hold"]), (2, 1, False)); self.assertTrue(self.v(evidence=["A07"])["hold"]); self.assertTrue(self.v(evidence=[])["hold"], "không dẫn được bằng chứng thì tạm hoãn"); self.assertIsNone(self.v(criteria=["A"] * 5))
    def test_made_up_numbers(self): self.assertEqual(self.v(reason="A đạt 99,9 % trên 40 bài")["reason"], ""); self.assertTrue(self.v(reason="A đạt 99 %")["odd"]); self.assertEqual(self.v(reason="A đạt 15 % theo A01")["reason"], "A đạt 15 % theo A01")


class Limits(unittest.TestCase):
    BODY = json.dumps({"error": {"code": 429, "message": "x", "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}]}, {"retryDelay": "3s"}]}})
    def test_google_says_the_limit(self):
        self.assertEqual(quotas(self.BODY), [("GenerateRequestsPerDayPerProjectPerModel-FreeTier", 20)]); self.assertEqual((quotas("hỏng"), quotas("[]"), quotas('{"error":{}}')), ([], [], []))
        with tempfile.TemporaryDirectory() as d:
            s = Store(os.path.join(d, "a.db")); w = World([]); g = Gemini(w, s, "k", "2026-12-31", log=lambda x: None); w.hook = lambda u, p, b, h: Refused(429, self.BODY) if ":generateContent" in u and "3.5-flash-lite" in u else None; out = g.many([("viết tiếng Việt có dấu <<<x>>>", {"type": "object", "properties": {"videos": {"type": "array", "items": {"type": "object"}}}}, [])], NOW); self.assertIsNotNone(out[0][0]); self.assertEqual(g.limit("gemini-3.5-flash-lite")["rpd"], 20); self.assertFalse(g.paid); s.close()
    def test_never_pays(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(os.path.join(d, "a.db")); w = World([]); g = Gemini(w, s, "k", "2026-12-31", log=lambda x: None); w.hook = lambda u, p, b, h: Refused(429, self.BODY.replace("FreeTier", "PaidTier1")) if ":generateContent" in u else None; out = g.many([("x", {"type": "object", "properties": {}}, [])] * 30, NOW, workers=1); n = sum(":generateContent" in x[0] for x in w.log); self.assertEqual(n, 1, "thấy khoá thuộc gói trả phí là dừng ngay"); self.assertIn("trả phí", out[-1][1]); s.close()


class Play(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.d = self.t.name; self.lines = []
    def tearDown(self): self.t.cleanup()
    def world(self, n=24, seed=5, **k):
        r = random.Random(seed); out = []
        for i in range(1, n + 1): t = 25 + 50 * i / n; out.append(vid(i, f"AI subject {i * 7919} part {i}", score=[round(t + r.gauss(0, 2)) for _ in range(6)], true=t, seconds=1800, views=1000 * i, likes=10 * i, comments=i, age=20, **k))
        return World(out)
    def go(self, w, h=0, cfg=ON): return update(self.d, cfg, w, KEYS, NOW + timedelta(hours=h), self.lines.append)
    def read(self, n="dau-truong.json"):
        with open(os.path.join(self.d, n), encoding="utf8") as f: return json.load(f)
    def db(self): return Store(os.path.join(self.d, "kho.db"))
    def test_whole_day(self):
        w = self.world()
        for h in range(5): self.assertEqual(self.go(w, h), "ok", self.lines[-8:]); self.assertFalse([x for x in self.lines if "hỏng" in x], self.lines[-9:])
        b = self.read(); self.assertEqual([x["rank"] for x in b["videos"]], list(range(1, len(b["videos"]) + 1))); self.assertEqual(len(b["videos"]), 24, b["counts"]); self.assertTrue(all(x["games"] >= 10 for x in b["videos"])); num = [int(x["id"][3:]) for x in b["videos"]]; self.assertGreaterEqual(len(set(num[:8]) & set(range(15, 25))), 7, num); self.assertLess(max(num[-6:]), 14, num)
        self.assertAlmostEqual(sum(x["elo"] for x in b["videos"]) / 24, 1500, delta=.1); s = self.db(); m = s.q("select * from matches"); self.assertTrue(all(x["games"] == x["w"] + x["d"] + x["l"] for x in b["videos"])); self.assertEqual(sum(x["games"] for x in b["videos"]), 2 * sum(x["state"] == "done" for x in m))
        for cup in {x["cup"] for x in m}: p = [frozenset((x["a"], x["b"])) for x in m if x["cup"] == cup]; self.assertEqual(len(p), len(set(p))); self.assertLessEqual(max(x["round"] for x in m if x["cup"] == cup), 4)
        self.assertEqual({w.films.count(i) for i in set(w.films)}, {3}, "mỗi video chỉ được xem một lần, ba đoạn"); self.assertTrue(w.noted); self.assertEqual(len(w.noted), len(set(w.noted)), "mỗi video chỉ dùng lại nhận xét một lần"); self.assertEqual(len(set(w.noted) | set(w.films)), 24); self.assertLessEqual(max(w.lots2), 10); self.assertTrue(all(n >= 5 for n in w.lots2[:2]), "các trận trong một vòng được gộp lại"); self.assertTrue(.35 < s.one("select avg(flip) a from matches")["a"] < .65, "thứ tự A và B bốc thăm"); s.close()
        x = self.read("dau-truong/" + b["videos"][0]["id"] + ".json"); g = x["matches"][0]; self.assertEqual({"foe", "result", "mine", "votes", "time", "elo", "change", "reason", "refs"} - set(g), set()); self.assertTrue(all(r["t"][1] > r["t"][0] for m in x["matches"] for r in m["refs"])); self.assertAlmostEqual(x["history"][-1][1], x["elo"], delta=.11); self.assertEqual(b["videos"][0]["stats"]["dislikes"], None); self.assertIsNotNone(b["videos"][0]["stats"]["likes"]); self.assertAlmostEqual(sum(b["rule"]["weights"].values()), 1, places=3); self.assertNotIn("views", b["rule"]["weights"])
        text = "".join(open(os.path.join(r, f), encoding="utf8").read() for r, _, l in os.walk(self.d) for f in l if f.endswith(".json")); self.assertNotIn("KHOA_BI_MAT", text); self.assertTrue(os.path.exists(os.path.join(self.d, "bang.json"))); self.assertTrue(self.read("bang.json")["videos"], "bảng cũ vẫn chạy như trước")
    def test_profile_from_old_notes(self):
        w = self.world(); self.go(w, cfg=arena(calls_per_day=0)); self.assertFalse(getattr(w, "films", [])); s = self.db(); looks = s.looks(); film = s.used("2026-12-31", "video"); s.do("delete from used where what like 'ai:%'"); s.close(); w.hook = lambda u, p, b, h: Refused(400, "không xem được") if ":generateContent" in u and "compact factual profiles" in b["contents"][0]["parts"][-1]["text"] and len(b["contents"][0]["parts"]) > 1 else None; self.go(w, 1); s = self.db(); got = s.q("select * from profiles where state = 'ok'"); self.assertTrue(got)
        for r in got:
            p = json.loads(r["json"]); seen = [[x["a"], x["b"]] for x in s.looks()[r["video"]]]; self.assertEqual(p["from"], "notes"); self.assertGreaterEqual(p["watched"], 90); self.assertTrue(all(e["t"] in seen for e in p["evidence"]), "mốc thời gian là đoạn đã xem thật")
        s.close()
    def test_reason_comes_before_letters(self):
        k = list(A.MATCH["properties"]["matches"]["items"]["properties"]); self.assertLess(k.index("evidence"), k.index("criteria")); self.assertLess(k.index("reason"), k.index("criteria"))
    def test_reason_agrees_with_the_result(self):
        """Lời giải thích phải là của trọng tài có kết luận trùng với kết quả, không phải của trọng tài thứ nhất."""
        k = lambda alone, why, side: {"alone": alone, "reason": why, "refs": [{"a": side, "t": [1, 2], "text": why, "kind": "data"}]}; x, y = k(0.0, "B hay hơn", False), k(1.0, "A hay hơn", True)
        self.assertEqual(A.told([x, y], 1.0)[0], "A hay hơn"); self.assertEqual(A.told([x, y], 0.0)[0], "B hay hơn"); why, refs = A.told([x, y], .5); self.assertEqual((why, [r["a"] for r in refs]), (A.SPLIT, [False, True])); self.assertEqual(A.told([x, k(.5, "Ngang nhau", True)], .5)[0], "Ngang nhau"); self.assertEqual(A.told([x], 0.0)[0], "B hay hơn")
        luck, turn = random.Random(3), {"A": "B", "B": "A", "T": "T"}
        def moody(d): return d if luck.random() > .4 else {**d, "criteria": [turn[c] for c in d["criteria"]], "evidence": [turn[e[0]] + e[1:] for e in d["evidence"]], "reason": turn[d["reason"][0]] + d["reason"][1:]}
        w = self.world(); w.odd = moody; [self.go(w, h) for h in range(3)]; s = self.db(); rows = [(r, json.loads(r["json"])) for r in s.q("select * from matches where state = 'done'")]; mixed = [(r, d) for r, d in rows if len({c["alone"] for c in d["calls"]}) > 1]; self.assertGreater(len(mixed), 5)
        for r, d in rows:
            if d["reason"] == A.SPLIT: self.assertIn((r["id"], r["result"]), [(m["id"], .5) for m, _ in mixed])
            elif r["result"] != .5: self.assertEqual(d["reason"][0], "A" if r["result"] == 1 else "B", d)
        wrong = {r["id"] for r, d in mixed if d["calls"][0]["alone"] != r["result"]}; self.assertTrue(wrong)
        for r, d in rows: d.pop("told"); s.do("update matches set json = ? where id = ?", json.dumps(d | {"reason": "Video A rõ hơn video B"}, ensure_ascii=False), r["id"]) # trận đã chốt bằng bản cũ
        s.close(); self.go(w, 3, cfg=arena(calls_per_day=0)); got = {}
        for v in self.read()["videos"]: got.update({m["id"]: m["reason"] for m in self.read("dau-truong/" + v["id"] + ".json")["matches"]})
        self.assertTrue(wrong & set(got)); self.assertEqual({got[i] for i in wrong & set(got)}, {A.SPLIT}); self.assertEqual({x for i, x in got.items() if i not in wrong} - {"A rõ hơn B", "B rõ hơn A"}, set())
    def test_thin_profiles_get_watched(self):
        w = self.world(); [self.go(w, h, cfg=arena(video_share_build=0)) for h in range(3)]; s = self.db(); thin = {r["video"] for r in s.q("select * from profiles where state = 'ok'") if json.loads(r["json"])["from"] == "notes"}; elo = {r["video"]: r["games"] for r in s.q("select * from elo")}; s.close(); self.assertTrue(thin and not getattr(w, "films", []))
        self.go(w, 3); self.go(w, 4); s = self.db(); now = {r["video"] for r in s.q("select * from profiles where state = 'ok'") if json.loads(r["json"])["from"] == "clips"}; self.assertTrue(thin & now, "dư thời lượng thì xem thật rồi viết lại"); self.assertTrue(all({r["video"]: r["games"] for r in s.q("select * from elo")}[i] >= n for i, n in elo.items()), "viết lại hồ sơ không mất trận nào"); s.close()
    def test_new_season(self):
        w = self.world(); [self.go(w, h) for h in range(3)]; s = self.db(); n = s.one("select count(*) n from matches")["n"]; files = s.one("select count(*) n from profiles")["n"]; self.assertGreater(n, 20); s.close(); films = len(w.films) + len(w.noted)
        self.go(w, 3, cfg=arena(season=2, calls_per_day=0)); s = self.db(); self.assertEqual(s.one("select count(*) n from matches")["n"], 0); self.assertEqual({(r["elo"], r["games"]) for r in s.q("select * from elo")}, {(1500, 0)}); self.assertEqual(s.one("select count(*) n from profiles")["n"], files); s.close(); d = self.read(); self.assertEqual(d["videos"], []); self.assertEqual(d["counts"]["matches"], 0)
        self.go(w, 4, cfg=arena(season=2)); s = self.db(); self.assertGreater(s.one("select count(*) n from matches")["n"], 0, "mùa mới đấu tiếp bình thường, và chỉ xoá đúng một lần"); s.close(); self.assertEqual(len(w.films) + len(w.noted), films, "không lập lại hồ sơ")
    def test_plain_vietnamese_is_refused(self):
        from top100.gemini import accented; d = {"videos": [{"topic": "a long plain English sentence about language models and how they learn " * 9, "why": "Giải thích rõ cách mô hình học từ dữ liệu, có số đo và thí nghiệm thật để so sánh"}]}; self.assertTrue(accented(d, ("why",))); self.assertFalse(accented(d)); self.assertFalse(accented({"videos": [{"why": "Giai thich ro cach mo hinh hoc tu du lieu, co so do va thi nghiem that de so sanh"}]}, ("why",)))
    def test_views_never_reach_the_referee(self):
        w = self.world(); self.go(w); self.assertTrue(w.asked)
        for t in w.asked: self.assertNotRegex(t, r"views|likes|Kênh|AI subject", "trọng tài không thấy lượt xem, tên kênh hay tiêu đề")
    def test_no_fake_moves(self):
        w = self.world(); [self.go(w, h) for h in range(5)]; a = self.read(); w.down = {"gemini"}; self.go(w, 5); b = self.read(); self.assertEqual([(x["id"], x["elo"]) for x in a["videos"]], [(x["id"], x["elo"]) for x in b["videos"]]); self.assertEqual({(x["moves"]["1h"]["state"], x["moves"]["1h"]["by"], x["change"]) for x in b["videos"]}, {("same", 0, 0.0)}, "không có trận mới thì không có biến động")
        top = b["videos"][0]["id"]; w.videos.pop(top); self.go(w, 6); c = self.read(); self.assertNotIn(top, [x["id"] for x in c["videos"]]); self.assertEqual({x["moves"]["1h"]["state"] for x in c["videos"]}, {"same"}, "một video bị xoá không làm video khác tăng hạng"); self.assertEqual([x["rank"] for x in c["videos"]], list(range(1, 24)))
    def test_elo_counted_once(self):
        w = self.world(); self.go(w); s = self.db(); m = dict(s.one("select * from matches where state = 'done'")); old = s.q("select video, elo, games from elo"); old = [tuple(x) for x in old]
        class Run: pass
        r = Run(); r.store, r.ai, r.cfg, r.now, r.log = s, Gemini(w, s, "k", "2026-12-31", log=lambda x: None), ON, NOW, print; r.table = {}; r.fresh = {}; x = A.Arena(r); x.load(); self.assertFalse(x.settle(m, [{"votes": [1] * 6, "refs": [], "reason": "x"}])); self.assertEqual([tuple(y) for y in s.q("select video, elo, games from elo")], old); self.assertIsNone(x.audit()); s.do("update elo set elo = elo + 5 where video = ?", m["a"]); self.assertIn("không khớp", x.audit())
        s.close(); before = self.read(); self.lines.clear(); self.go(w, 1); self.assertEqual(self.read(), before, "sổ sách lệch thì giữ nguyên bảng cũ"); self.assertTrue(any("không đăng đấu trường" in y for y in self.lines), self.lines)
    def test_quota_runs_out_in_the_middle(self):
        w = self.world(40); n = [0]
        def cut(u, p, b, h):
            if ":generateContent" in u and "You are the referee" in b["contents"][0]["parts"][-1]["text"]:
                n[0] += 1
                if n[0] > 2: return Refused(429, Limits.BODY)
        w.hook = cut; self.go(w); s = self.db(); done = s.one("select count(*) n from matches where state = 'done'")["n"]; wait = s.one("select count(*) n from matches where state = 'wait'")["n"]; self.assertTrue(done and wait, (done, wait)); ids = {x["id"] for x in s.q("select id from matches")}; self.assertEqual(s.one("select max(round) r from matches")["r"], 1); s.close()
        w.hook = None; self.go(w, 24); s = self.db(); self.assertEqual(s.one("select count(*) n from matches where state = 'wait' and round = 1 and cup = 1")["n"], 0, "hôm sau đấu tiếp đúng vòng đang dở"); self.assertTrue(ids <= {x["id"] for x in s.q("select id from matches")}); self.assertFalse([x for x in self.lines if "không đăng" in x]); s.close()
    def test_crash_while_writing(self):
        w = self.world(); real = A.Arena.settle; n = [0]
        def crash(self_, m, good, calls=()):
            n[0] += 1
            if n[0] == 5: self_.store.db.set_progress_handler(None, 0); raise RuntimeError("máy tắt")
            return real(self_, m, good, calls)
        A.Arena.settle = crash
        try: self.go(w)
        finally: A.Arena.settle = real
        self.assertTrue(any("Đấu trường hỏng" in x for x in self.lines)); self.assertTrue(self.read("bang.json")["videos"]); self.lines.clear(); self.go(w, 1); s = self.db(); self.assertFalse([x for x in self.lines if "không đăng" in x or "hỏng" in x], self.lines); self.assertEqual(s.one("select sum(games) n from elo")["n"], 2 * s.one("select count(*) n from matches where state = 'done'")["n"]); s.close()
    def test_not_enough_evidence(self):
        w = self.world(); w.odd = lambda d: {**d, "evidence": []}; [self.go(w, h) for h in range(3)]; s = self.db(); self.assertEqual({x["elo"] for x in s.q("select elo from elo")}, {1500.0}, "không đủ bằng chứng thì giữ nguyên Elo"); self.assertEqual(s.one("select count(*) n from matches where state = 'done'")["n"], 0); self.assertGreater(s.one("select count(*) n from matches where state = 'void'")["n"], 0); self.assertEqual(self.read()["videos"], []); s.close()
    def test_bad_answers_shrink_the_batch(self): w = self.world(40); w.odd = lambda d: {**d, "criteria": ["A"]} if d["match_id"] % 3 == 0 else d; self.go(w); s = self.db(); self.assertLess(s.note("so-tran"), C["batch"]["start"]); s.close(); w.odd = None; [self.go(w, h) for h in range(1, 6)]; self.assertGreater(self.read()["monitor"]["batch"], 7)
    def test_budget(self):
        w = self.world(60); c = arena(calls_per_day=60); [self.go(w, h, c) for h in range(20)]; s = self.db()
        for day in ("2026-12-31", "2027-01-01"): u = {k: s.used(day, "ai:" + k) for k in ("profile", "match", "check")}; self.assertLessEqual(sum(u.values()), 66, u); self.assertLessEqual(u["check"], 13, u)
        self.assertGreater(s.used("2026-12-31", "ai:match"), 10); s.close()
    def test_learned_limit_shrinks_the_plan(self):
        w = self.world(); self.go(w); s = self.db(); g = Gemini(w, s, "k", "2026-12-31", log=lambda x: None); g.pick("read", NOW); self.assertIsNone(g.spare(), "chưa biết hạn mức thì không đoán")
        for m in {x for v in g.models.values() for x in v}: s.keep("han-muc|" + m, "", json.dumps({"rpd": 50}), NOW)
        self.assertLessEqual(g.spare(), 200); s.close(); a = self.read()["monitor"]["cap"]; self.go(w, 1); self.assertLess(self.read()["monitor"]["cap"], a)
    def test_who_may_play(self):
        w = self.world(20); l = list(w.videos.values()); l[0]["spoken"] = "de"; l[1]["reused"] = True; l[2]["lang"] = "vi"; l[3]["empty"] = True; old = vid(500, "AI classic lecture", score=70, true=80, seconds=3000, age=2500, channel="Kênh C"); w.videos[old[0]] = old[1]; [self.go(w, h) for h in range(3)]; b = self.read(); ids = {x["id"] for x in b["videos"] + b["wait"]}
        for i in (1, 2, 3, 4): self.assertNotIn(f"vid{i:08d}", ids)
        self.assertIn(old[0], ids, "video cũ vẫn được đấu"); self.assertEqual(len(ids), 17)
    def test_leaning_referee_is_noticed(self):
        w = self.world(40); w.lean = 6; [self.go(w, h) for h in range(5)]; b = self.read(); self.assertGreater(b["monitor"]["judge"]["first"], .55, "đo được trọng tài thiên về video đứng trước"); num = [int(x["id"][3:]) for x in b["videos"]]; self.assertGreaterEqual(len(set(num[:12]) & set(range(23, 41))), 11, (num, "bốc thăm thứ tự nên bảng vẫn đúng"))
    def test_title_change_keeps_elo(self):
        w = self.world(); [self.go(w, h) for h in range(2)]; i = self.read()["wait"][0]["id"] if self.read()["wait"] else self.read()["videos"][0]["id"]; s = self.db(); e = s.one("select games from elo where video = ?", i)["games"]; s.close(); made = lambda: w.films.count(i) // 3 + w.noted.count(i); old = made(); w.videos[i]["title"] = "AI brand new title 55"; self.go(w, 2); s = self.db(); self.assertGreaterEqual(s.one("select games from elo where video = ?", i)["games"], e); self.assertGreater(made(), old, "nội dung đổi thì lập lại hồ sơ"); s.close()
    def test_compact_keeps_elo(self):
        w = self.world(); [self.go(w, h) for h in range(2)]; s = self.db(); a = {x["video"]: x["elo"] for x in s.q("select * from elo")}; s.close(); self.go(w, 24 * 70); s = self.db(); self.assertFalse([x for x in self.lines if "không đăng" in x or "hỏng" in x], self.lines[-5:]); self.assertEqual(s.one("select count(*) n from matches where at < '2027-01-05'")["n"], 0); self.assertTrue(any(x["base"] != 1500 for x in s.q("select * from elo"))); s.close()


class Load(unittest.TestCase):
    def test_200_videos(self):
        """Chịu tải: kho 200 video, và phần rà soát, lọc, tính toán phải nhanh hơn 100 video mỗi phút rất nhiều."""
        with tempfile.TemporaryDirectory() as d:
            r = random.Random(8); w = World([vid(i, f"AI subject {i * 7919} part {i}", score=70, true=r.gauss(50, 12), seconds=1800, age=r.choice((3, 40, 400))) for i in range(1, 321)]); c = arena(calls_per_day=2000, min_field=100); t = time.time()
            for h in range(4): update(d, c, w, KEYS, NOW + timedelta(hours=h), lambda x: None)
            took = time.time() - t; s = Store(os.path.join(d, "kho.db")); n = s.one("select count(*) n from matches where state = 'done'")["n"]; self.assertEqual(s.one("select count(*) n from elo where active = 1")["n"], 200); self.assertGreaterEqual(n, 400); s.close(); self.assertLess(took / 4, 60 * 320 / 100, "một lượt phải xong trong thời gian rà 320 video ở tốc độ 100 video mỗi phút")


if __name__ == "__main__": unittest.main()

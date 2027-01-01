"""Chạy trọn từng lượt cập nhật với YouTube và Gemini giả: ai vào bảng, tốn bao nhiêu token, hỏng hóc thì sao."""
import json
import os
import random
import tempfile
import unittest
from datetime import timedelta

from tests.fake import CFG, NOW, World, vid
from top100 import scoring as S
from top100.net import Lost, Refused
from top100.run import sane, update
from top100.store import Store

KEYS = {"gemini": "AIzaKHOA_BI_MAT_1", "youtube": "AIzaKHOA_BI_MAT_2"}
FAST = {**CFG, "popularity": {"weight": .1, "views": .5, "comments": .25, "live": .25}}
flat = lambda x: {k: x for k in S.WEIGHTS}
no = lambda n: f"vid{n:08d}"


class Base(unittest.TestCase):
    def setUp(self): self.dir = tempfile.TemporaryDirectory(); self.data = self.dir.name; self.lines = []
    def tearDown(self): self.dir.cleanup()
    def go(self, w, hours=0, cfg=CFG, **k): return update(self.data, cfg, w, KEYS, NOW + timedelta(hours=hours), self.lines.append, **k)
    def read(self, name="bang.json"):
        with open(os.path.join(self.data, name), encoding="utf8") as f: return json.load(f)
    def ids(self): return [int(v["id"][3:]) for v in self.read()["videos"]]
    def asked(self, w): return sum("generateContent" in u for u, *_ in w.log)
    def store(self): return Store(os.path.join(self.data, "kho.db"))


class Board(Base):
    """Chỉ một bảng, tối đa 10 buổi phỏng vấn đúng người."""
    def test_only_real_interviews_with_the_right_people(self):
        w = World([vid(1, guest="Sam Altman", score=90), vid(2, guest="Jane Doe", title="Jane Doe of Anthropic: podcast", org="Anthropic", score=80), vid(3, guest="Jane Roe", title="Jane Roe podcast about OpenAI", score=95), vid(4, kind="part"), vid(5, kind="about"), vid(6, guest=""), vid(7, title="Person 7 interview about cooking"), vid(8, title="AI agents course", guest="Person 8"),
                   vid(9, seconds=300), vid(10, age=500), vid(11, lang="ja"), vid(12, title="Person 12 interview 人工智能の未来について"), vid(13, embed=False), vid(14, channel="Kênh lạ", score=70)]); self.assertEqual(self.go(w), "ok"); b = self.read(); self.assertEqual(self.ids(), [1, 2, 14])
        self.assertEqual([(v["company"], v["tags"]["guests"]) for v in b["videos"]], [("OpenAI", ["Sam Altman"]), ("Anthropic", ["Jane Doe"]), ("", ["Person 14"])]); self.assertEqual((b["size"], b["counts"]["main"], b["counts"]["fit"]), (10, 3, 3)); self.assertEqual(sorted(w.seen), [no(1), no(2), no(14)], "video không hợp thì không tốn lượt xem nào"); self.assertNotIn(no(8), w.sifted, "nhìn tiêu đề đã biết không phải thì không hỏi AI")
        v = b["videos"][0]; self.assertTrue(v["use"] and v["headline"]); self.assertEqual(v["format"], "interview"); self.assertEqual(v["m"], 100); self.assertAlmostEqual(v["score"], .8 * 90 + .1 * v["f"] + 10, 1); self.assertEqual(v["tier"], S.tier(v["score"]))
    def test_ten_best(self):
        r = random.Random(2); l = []
        for n in range(1, 61): t = r.gauss(66, 8); l.append(vid(n, score=[round(t + r.gauss(0, 4)) for _ in range(6)], true=t, k=round(min(95, max(20, t + r.gauss(0, 6)))), views=9000))
        w = World(l); self.go(w, cfg=FAST)
        for h in range(1, 4): self.go(w, h, FAST)
        b = self.read(); self.assertEqual(len(b["videos"]), 10); self.assertTrue(all(v["confidence"] >= 70 and v["watched"] >= 45 and v["stats"]["views"] for v in b["videos"])); best = sorted(w.videos, key=lambda i: -w.videos[i]["true"]); self.assertGreaterEqual(len({v["id"] for v in b["videos"]} & set(best[:16])), 8, "bảng phải gồm những buổi hay nhất thật sự"); self.assertLessEqual(w.clips, 5)
        self.assertEqual([v["rank"] for v in b["videos"]], list(range(1, 11))); n = self.asked(w); self.go(w, 8, FAST); self.assertEqual(self.asked(w), n, "bảng đã đủ và không có gì mới thì không tốn token nào")
    def test_seats(self):
        w = World([vid(n, score=90 - n) for n in range(1, 13)] + [vid(20, guest="Elon Musk", score=65), vid(21, guest="Demis Hassabis", score=60), *[vid(n, title=f"Dario Amodei podcast episode {n * 7919}", guest="Dario Amodei", score=95, age=n) for n in range(30, 80, 16)]]); self.go(w)
        for h in (1, 2, 3): self.go(w, h)
        b = self.read()["videos"]; self.assertEqual(len(b), 10); self.assertEqual(sum(v["tags"]["guests"] == ["Dario Amodei"] for v in b), 2, "mỗi người tối đa hai video"); self.assertEqual({v["company"] for v in b}, {"", "Anthropic", "xAI", "Google"}); self.assertEqual([v["score"] for v in b], sorted((v["score"] for v in b), reverse=True))
    def test_same_talk_twice(self):
        w = World([vid(1, guest="Sam Altman", title="Sam Altman on the next decade", seconds=3600, score=70, age=3), vid(2, guest="Sam Altman", title="Podcast with OpenAI CEO Sam Altman", seconds=3615, score=85, channel="Kênh B"), vid(3, score=60)]); self.go(w); self.assertEqual(len(w.seen), 2, "buổi đăng lại ở kênh khác thì khỏi chấm lần nữa"); self.assertEqual(len(self.ids()), 2)
    def test_not_the_person_in_the_clip(self):
        w = World([vid(1, real=False), vid(2, real=[False, True, True]), vid(3)]); self.go(w); self.assertEqual(sorted(self.ids()), [2, 3], "hai lượt xem đều không thấy khách mời nói thật thì loại")
    def test_old_notes_get_plain_words(self):
        """Lượt chấm của bản trước vẫn được dùng; chỉ buổi nào lọt vào bảng mới chấm thêm một lượt để có lời nhận xét dễ hiểu."""
        w = World([vid(n, score=88 - 3 * n) for n in range(1, 13)]); s = self.store(); s.do("create table quick(video text)"); s.do("create table matches(id int)"); t = {"n": 1, "about_ai": True, "k": 70, "i": 60, "u": 60, "hype": 10, "topics": ["agi"], "format": "interview", "guest": "X", "why": "x"}
        for n in range(1, 13):
            i, v = vid(n, score=0); s.upsert({**v, "id": i, "channel_id": "UC", "thumb": ""}, NOW); s.do("update videos set triage = ? where id = ?", json.dumps(t), i)
            for k in range(3): s.look(i, f"cũ {k}", f"cũ {k}", 100 * k, 100 * k + 45, {"note": f"Lời cũ subject{n}x nói về thing{n}y", "criteria": flat(88 - 3 * n), "flaws": [], "shelf": "slow", "format": "interview", "topics": ["agi", "repos"], "companies": [], "people": []}, 88 - 3 * n, NOW.isoformat())
        s.snapshot(NOW - timedelta(hours=1), [{"id": no(n), "rank": 101 - n, "score": 50} for n in range(1, 101)]); s.close(); self.go(w); b = self.read(); self.assertEqual(self.ids(), list(range(1, 11))); self.assertEqual(sorted(w.seen), [no(n) for n in range(1, 11)], "buổi ngoài bảng thì không chấm thêm"); self.assertTrue(all(v["headline"].startswith("Chỉ rõ") for v in b["videos"]))
        self.assertEqual({v["moves"]["1h"]["state"] for v in b["videos"]}, {"new"}, "hạng trong bảng 100 video cũ không đem so thành biến động giả"); self.assertEqual({tuple(v["tags"]["topics"]) for v in b["videos"]}, {("agi",)}); s = self.store(); self.assertFalse(s.one("select 1 from sqlite_master where name in ('quick', 'matches')")); s.close()


class Saving(Base):
    """Token: trần cứng mỗi ngày, không có gì mới thì không hỏi."""
    def test_no_repeat_work(self):
        w = World([vid(n) for n in range(1, 5)]); self.go(w); n = self.asked(w); self.go(w, 1); self.assertEqual(self.asked(w), n, "không có gì mới thì không gọi AI"); b = self.read(); self.assertIsNone(b["rest"]); self.assertEqual([v["moves"]["1h"]["state"] for v in b["videos"]], ["same"] * 4); self.assertEqual(b["videos"][0]["hours"], 1.0)
    def test_ceiling_holds_all_day(self):
        cfg = {**CFG, "token": {"all_per_day": 100_000, "top10_share": .2}}; w = World([vid(n) for n in range(1, 61)]); start = 20 # giờ này là 0 giờ của ngày mới bên Google
        for h in range(5): self.go(w, start + h, cfg); b = self.read(); self.assertLessEqual(b["token"]["used"], 20_000); self.assertEqual((b["token"]["cap"], b["token"]["share"]), (20_000, .2))
        self.assertGreater(b["token"]["used"], 10_000); self.assertTrue(any("hết phần token" in x for x in self.lines)); self.assertEqual(b["rest"], "2027-01-02T08:00:00+00:00", "nói rõ bao giờ làm tiếp"); n = b["counts"]["scored"]; self.go(w, start + 24, cfg); self.assertGreater(self.read()["counts"]["scored"], n, "sang ngày mới thì làm tiếp"); self.assertEqual(len(self.read()["token"]["days"]), 2)
    def test_titles_are_collected_first(self):
        w = World([vid(n, score=90 - n) for n in range(1, 11)]); self.go(w); self.go(w, 1); n = self.asked(w); w.videos.update([vid(50), vid(51, guest="", title="Person 51 podcast")]); self.go(w, 2); self.assertEqual(self.asked(w), n, "mới hai tiêu đề thì gom lại"); self.go(w, 7); self.assertIn(no(50), w.sifted)
    def test_hopeless_videos_cost_nothing(self):
        r = random.Random(4); ch = [f"Kênh tốt {n}" for n in range(3)]; w = World([vid(n, channel=ch[n % 3], score=[round(82 + r.gauss(0, 2)) for _ in range(5)], k=92) for n in range(1, 31)] + [vid(n, channel="Kênh dở", score=[round(40 + r.gauss(0, 2)) for _ in range(5)], k=8) for n in range(100, 112)])
        for h in range(4): self.go(w, h, {**CFG, "core": {"fresh": 24}})
        w.seen.clear(); w.videos.update(vid(n, channel="Kênh dở", score=40, k=8) for n in range(200, 230)); self.go(w, 12); self.assertFalse([i for i in w.seen if int(i[3:]) >= 200], self.lines[-6:]); self.assertTrue(any("bỏ qua 3" in x or "bỏ qua 4" in x for x in self.lines[-6:]), self.lines[-6:])
    def test_minutes_a_day(self): w = World([vid(n) for n in range(1, 31)]); self.go(w, cfg={**CFG, "limits": {**CFG["limits"], "video_minutes_per_day": 9}}); s = self.store(); self.assertLessEqual(s.used("2026-12-31", "video"), 540); s.close()


class Titles(Base):
    """Tiêu đề hỏi AI theo thứ tự nào, lúc nào."""
    def test_titles_wait_while_talks_wait(self):
        """Nhiều tiêu đề dồn lại: hỏi tiêu đề đông người xem trước, và còn đủ buổi chờ xem thì chưa hỏi thêm, để dành token cho việc xem."""
        cfg = {**CFG, "core": {"fresh": 12}, "popularity": {"weight": .1, "views": .5, "comments": .25, "live": .25}}; w = World([vid(n, age=3, views=10 ** (2 + n % 5)) for n in range(1, 131)]); self.go(w, 0, cfg); self.assertEqual(len(w.sifted), 60); self.assertTrue({no(n) for n in range(1, 131) if n % 5 == 4} <= set(w.sifted))
        self.go(w, 1, cfg); self.assertEqual(len(w.sifted), 60); self.assertTrue(any("đang chờ, chưa cần hỏi thêm" in x for x in self.lines))
        self.go(w, 2, {**cfg, "core": {"fresh": 24, "waves": 1}}); self.assertGreater(len(w.sifted), 60, "buổi chờ xem đã vơi thì hỏi tiếp")


class Judging(Base):
    def test_each_look_differs(self):
        r = random.Random(3); w = World([vid(n, score=[r.randint(60, 84) for _ in range(5)]) for n in range(1, 11)]); self.go(w); two = [x for x in w.seen.values() if len(x) > 1]; self.assertTrue(two); self.assertTrue(all(len({a for _, a in x}) == len(x) for x in two), "mỗi lượt xem một đoạn khác"); self.assertTrue(all(len(x) <= 3 for x in w.seen.values()))
        asks = [json.dumps(b["contents"], ensure_ascii=False) for _, _, b, _ in w.log if b and "You score interviews" in json.dumps(b)]; self.assertTrue(asks and all("Chỉ rõ cách làm" not in x for x in asks), "lượt sau không thấy kết quả lượt trước")
    def test_disagreement_gets_a_third_and_better_judge(self):
        w = World([vid(1, score=[90, 70, 74]), vid(2, score=[80, 72]), vid(3, score=70), vid(4, score=71)]); self.go(w, cfg=FAST); v = self.read("video/" + no(1) + ".json"); self.assertEqual(len(v["looks"]), 3); self.assertEqual(v["check"]["how"], "median"); self.assertEqual(w.seen[no(1)][2][0], "gemini-3.8-flash", "hai lượt nhẹ lệch nhau thì mời mô hình tốt hơn phân xử"); self.assertIn(1, self.ids())
    def test_refused_clip_only_hurts_its_own_video(self):
        w = World([vid(n, score=70) for n in range(1, 9)]); w.hook = lambda u, p, b, h: Refused(400, "cannot open video") if b and f"watch?v={no(3)}" in json.dumps(b) else None
        for h in range(3): self.assertEqual(self.go(w, h), "ok")
        self.assertEqual(sorted(self.ids()), [1, 2, 4, 5, 6, 7, 8]); n = self.asked(w); self.go(w, 4); self.assertEqual(self.asked(w), n, "hỏng mãi thì thôi, không đốt token mỗi giờ")
    def test_one_strange_video_does_not_stop_the_board(self):
        w = World([vid(n) for n in range(1, 6)]); g = w.gemini
        def odd(url, body): d = g(url, body); return {"videos": [{**x, "A": 700} for x in d["videos"]]} if f"watch?v={no(2)}" in json.dumps(body) else d
        w.gemini = odd; self.assertEqual(self.go(w), "ok"); self.assertEqual(sorted(self.ids()), [1, 3, 4, 5]); s = self.store(); self.assertGreater(s.video(no(2))["tries"], 0); s.close()
    def test_penalty_shows_in_the_score(self): w = World([vid(1, flaws=["title_mismatch"]), vid(2)]); self.go(w); a = self.read("video/" + no(1) + ".json"); self.assertEqual((a["penalty"], a["penalties"][0]["code"]), (5, "title_mismatch")); self.assertEqual(self.ids(), [2, 1])
    def test_popularity(self):
        w = World([vid(1, views=2_000_000, comments=9000), vid(2, views=50, comments=0), vid(3)]); self.go(w, cfg=FAST); b = self.read(); v = {x["id"][-1]: x for x in b["videos"]}; self.assertEqual(self.ids(), [1, 3, 2]); self.assertEqual(b["formula"], {"q": .7, "f": .1, "m": .1, "h": .1}); self.assertIsNone(v["3"]["h"])
        for x in v.values(): h = x["q"] if x["h"] is None else x["h"]; self.assertAlmostEqual(x["score"], .7 * x["q"] + .1 * x["f"] + .1 * x["m"] + .1 * h - x["penalty"], 1)
        w.videos[no(2)]["views"] = 900_000; self.go(w, 1, FAST); self.assertEqual({x["id"][-1]: x for x in self.read()["videos"]}["2"]["stats"]["views"], 900_000, "mỗi giờ lấy lại số mới")
    def test_live_is_measured_then_judged(self):
        w = World([vid(1, live="live", seconds=0, watching=4000, views=100), vid(2, live="live", seconds=0, watching=9, age=0)]); self.go(w); w.videos[no(1)]["watching"] = 7000; self.go(w, 1); w.videos[no(1)]["watching"] = 3000; self.go(w, 2); s = self.store(); self.assertEqual((s.video(no(1))["state"], s.stats()[no(1)]["live"]), ("live", 7000), "giữ mức cao nhất"); s.close()
        w.videos[no(1)].update(live="none", watching=None, seconds=1900, views=60_000); self.go(w, 3, FAST); self.assertEqual([(x["id"], x["stats"]["live"]) for x in self.read()["videos"]], [(no(1), 7000)]); self.go(w, 80); s = self.store(); self.assertEqual(s.video(no(2))["state"], "away", "phát liên tục nhiều ngày thì thôi"); s.close()


class Hourly(Base):
    def test_first_run(self):
        w = World([vid(1, score=80), vid(2, score=60), vid(6, channel="Kênh lạ", score=90)]); self.assertEqual(self.go(w), "ok"); b = self.read(); self.assertEqual(self.ids(), [6, 1, 2]); self.assertTrue(all(v["moves"]["1h"] == {"state": "new"} for v in b["videos"])); self.assertEqual((b["updated"], b["next"]), (NOW.isoformat(), (NOW + timedelta(hours=1)).isoformat())); d = self.read("video/" + no(6) + ".json"); self.assertEqual(set(d["criteria"]), set("AKINUETO")); self.assertEqual(d["history"], [[NOW.isoformat(), 1, b["videos"][0]["score"]]])
        self.assertEqual((b["boards"]["live"], b["wait"], b["guess"], b["out"], b["learn"]), ([v["id"] for v in b["videos"]], [], [], [], None)); everything = json.dumps(b) + "".join(self.lines) + json.dumps(self.read("trang-thai.json")); self.assertNotIn("BI_MAT", everything); self.assertTrue(all("BI_MAT" not in url + json.dumps(p) for url, p, _, _ in w.log)); self.assertTrue(all(("BI_MAT" in json.dumps(h)) == ("googleapis" in url) for url, _, _, h in w.log), "khoá chỉ gửi cho Google")
        ask = next(x for _, _, x, _ in w.log if x and "fileData" in json.dumps(x)); m = ask["contents"][0]["parts"][1]["videoMetadata"]; self.assertEqual(int(m["endOffset"][:-1]) - int(m["startOffset"][:-1]), 45)
    def test_in_out_and_back(self):
        a, b, c = vid(1, score=80), vid(2, score=70), vid(3, score=90); w = World([a, b]); self.go(w); w.videos[c[0]] = c[1]; self.go(w, 1); r = self.read(); self.assertEqual(self.ids(), [3, 1, 2]); self.assertEqual(r["videos"][0]["moves"]["1h"], {"state": "new"}); self.assertEqual({k: r["videos"][1]["moves"]["1h"][k] for k in ("state", "by")}, {"state": "down", "by": 1})
        w.videos[c[0]]["privacy"] = "private"; self.go(w, 2); r = self.read(); self.assertEqual(self.ids(), [1, 2]); self.assertEqual({k: r["videos"][0]["moves"]["1h"][k] for k in ("state", "by")}, {"state": "up", "by": 1}); self.assertFalse(os.path.exists(os.path.join(self.data, "video", c[0] + ".json")))
        w.videos[c[0]]["privacy"] = "public"; s = self.store(); s.state(c[0], "seen"); s.close(); self.go(w, 3); r = self.read(); self.assertEqual(self.ids(), [3, 1, 2]); self.assertEqual(r["videos"][0]["moves"]["1h"], {"state": "re"}); self.assertEqual((r["videos"][0]["best"], r["videos"][0]["hours"], r["videos"][1]["hours"]), (1, 1.0, 3.0))
    def test_list_change(self):
        """Đổi danh sách người trong cấu hình: bảng đổi theo ngay, không hỏi lại AI về video đã sàng, và không bị coi là bảng hỏng vì ngắn đi."""
        w = World([vid(n, guest=f"Person {n}") for n in range(1, 9)]); self.go(w); self.assertEqual(len(self.ids()), 8); n = self.asked(w); cfg = {**CFG, "people": {**CFG["people"], "khác": ["Person 1", "Person 2"]}}; self.assertEqual(self.go(w, 1, cfg), "ok"); self.assertEqual(sorted(self.ids()), [1, 2]); self.assertEqual(self.go(w, 2), "ok"); self.assertEqual(len(self.ids()), 8); self.assertEqual(self.asked(w), n, "đổi qua đổi lại không tốn token")
    def test_network_down_keeps_board(self):
        w = World([vid(1), vid(2)]); self.go(w); old = self.read(); w.down = {"youtube", "gemini"}; w.videos[no(3)] = vid(3)[1]; s = self.store(); s.do("insert into videos(id, title, descr, seconds, published, state) values(?, 'Person 3 interview', '', 1900, '2026-12-01T00:00:00Z', 'new')", no(3)); s.close(); self.assertEqual(self.go(w, 1), "failed"); self.assertEqual(self.read(), old); t = self.read("trang-thai.json"); self.assertFalse(t["ok"]); self.assertEqual(t["updated"], NOW.isoformat()); self.assertTrue(t["why"])
        w.down = set(); self.assertEqual(self.go(w, 2), "ok"); self.assertIn(3, self.ids()); self.assertTrue(self.read("trang-thai.json")["ok"])
    def test_broken_step_keeps_the_rest(self):
        w = World([vid(1), vid(2)]); self.go(w); import top100.run as M; f = M.look_job; M.look_job = lambda *a: 1 / 0; w.videos[no(4)] = vid(4)[1]
        try: self.assertEqual(self.go(w, 1), "ok")
        finally: M.look_job = f
        self.assertEqual(sorted(self.ids()), [1, 2]); self.assertTrue(any("ZeroDivisionError" in x for x in self.lines))
    def test_hanging_model_is_replaced(self): w = World([vid(n) for n in range(1, 7)]); w.hook = lambda u, p, b, h: Lost("treo") if b and "3.5-flash-lite:" in u else None; self.assertEqual(self.go(w, cfg=FAST), "ok"); self.assertEqual(len(self.ids()), 6)
    def test_due_and_lease(self):
        w = World([vid(1)]); self.go(w); self.assertEqual(self.go(w, .5, due=True), "skipped"); self.assertEqual(self.go(w, .9, due=True), "ok"); s = self.store(); self.assertTrue(s.take("khác", NOW + timedelta(hours=2))); s.close(); self.assertEqual(self.go(w, 2), "skipped"); self.assertEqual(self.go(w, 3.1), "ok", "lượt trước chết giữa chừng thì sau 55 phút được chạy tiếp")
    def test_title_change_is_judged_again(self): w = World([vid(1, score=70)]); self.go(w); w.videos[no(1)].update(title="Person 1 interview, new title", score=85); self.go(w, 1); self.assertEqual(self.read()["videos"][0]["q"], 85); self.assertEqual([x[1] for x in self.read("video/" + no(1) + ".json")["scores"]], [70, 85])
    def test_moves_over_days(self): w = World([vid(n, score=50 + n) for n in range(1, 13)]); self.go(w); self.assertIsNone(sane([self.read("video/" + v["id"] + ".json") for v in self.read()["videos"]], {}, 10)); self.go(w, 24); self.go(w, 24 * 7 + 1); v = self.read()["videos"][0]; self.assertEqual({k: m["state"] in ("up", "down", "same") for k, m in v["moves"].items()}, {"1h": True, "24h": False, "7d": True, "30d": False})
    def test_old_details_are_forgotten(self):
        w = World([vid(1), vid(2, title="AI tutorial")]); self.go(w); s = self.store(); s.thin(NOW + timedelta(days=31)); self.assertEqual((s.video(no(2))["title"], s.video(no(1))["title"]), ("", w.videos[no(1)]["title"])); s.close()
    def test_time_limit(self):
        w = World([vid(n) for n in range(1, 9)]); g = w.gemini
        def slow(url, body): w.t += 400; return g(url, body)
        w.gemini = slow; self.assertEqual(self.go(w), "ok"); self.assertLess(w.t, 3600)
    def test_snapshots_thinned(self):
        s = Store(":memory:"); rows = [{"id": "a", "rank": 1, "score": 80.0}]
        for h in range(0, 24 * 40, 6): s.snapshot(NOW - timedelta(hours=24 * 40 - h), rows)
        n = s.one("select count(*) n from snaps")["n"]; s.thin(NOW); self.assertLess(s.one("select count(*) n from snaps")["n"], n); self.assertAlmostEqual(s.one("select hours h from board")["h"], 24 * 40 - 6); self.assertLess(len(s.history("a", NOW)), 60)
    def test_sane(self):
        w = World([vid(1), vid(2)]); self.go(w); rows = [self.read("video/" + v["id"] + ".json") for v in self.read()["videos"]]; self.assertIsNone(sane(rows, {}, 10)); self.assertTrue(sane(rows[::-1], {}, 10)); self.assertTrue(sane(rows, {}, 1)); bad = json.loads(json.dumps(rows)); bad[0]["criteria"]["A"] = 0; self.assertIn("công thức", sane(bad, {}, 10)); bad = json.loads(json.dumps(rows)); bad[1]["confidence"] = 50; self.assertTrue(sane(bad, {}, 10)); self.assertTrue(sane(rows, {str(i): 1 for i in range(10)}, 10), "mất quá nửa bảng là có gì hỏng")


if __name__ == "__main__": unittest.main()

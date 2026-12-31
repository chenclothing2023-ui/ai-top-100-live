import json
import os
import random
import tempfile
import unittest
from datetime import timedelta

from tests.fake import CFG, NOW, World, vid
from top100 import ranking as R
from top100 import scoring as S
from top100 import judge as J
from top100 import learn as L
from top100.gemini import Gemini, accented, check, choose
from top100.net import Lost, Net, Refused, hide
from top100.run import portion, sane, update
from top100.store import Store
from top100.youtube import NoQuota, YouTube, seconds

KEYS = {"gemini": "AIzaKHOA_BI_MAT_1", "youtube": "AIzaKHOA_BI_MAT_2"}
flat = lambda x: {k: x for k in S.WEIGHTS}


class Formulas(unittest.TestCase):
    def test_weights(self): self.assertAlmostEqual(sum(S.WEIGHTS.values()), 1); self.assertEqual(S.WEIGHTS, {"A": .25, "K": .2, "I": .15, "N": .1, "U": .1, "E": .1, "T": .05, "O": .05})
    def test_quality(self):
        self.assertAlmostEqual(S.quality(dict(A=90, K=80, I=70, N=60, U=50, E=40, T=30, O=20)), 22.5 + 16 + 10.5 + 6 + 5 + 4 + 1.5 + 1); self.assertEqual(S.quality(flat(100)), 100); self.assertEqual(S.quality(flat(-5)), 0); self.assertAlmostEqual(S.quality(flat(150)), 100)
        with self.assertRaises(ValueError): S.quality(flat(float("nan")))
    def test_rank_score(self): self.assertAlmostEqual(S.rank_score(80, 50, 60, 5), 64 + 5 + 6 - 5); self.assertEqual(S.rank_score(5, 0, 0, 20), 0); self.assertEqual(S.rank_score(100, 100, 100, 0), 100); self.assertEqual(S.rank_score(100, 100, 100, -9), 100)
    def test_tiers(self):
        for x, t in ((100, "S"), (90, "S"), (89.96, "S"), (89.94, "A"), (80, "A"), (79.9, "B"), (70, "B"), (60, "C"), (50, "D"), (49.9, "F"), (0, "F")): self.assertEqual(S.tier(x), t, x)
    def test_panel(self):
        c, how = S.panel([flat(70)]); self.assertEqual((c["A"], how), (70, "single")); c, how = S.panel([flat(70), flat(80)]); self.assertEqual((c["A"], how), (75, "average"))
        c, how = S.panel([flat(90), flat(70), flat(74)]); self.assertEqual((c["A"], how), (74, "median")); c, how = S.panel([flat(72), flat(70), flat(74)]); self.assertEqual((c["A"], how), (72, "average")); c, how = S.panel([flat(20), flat(70), flat(74), flat(99)]); self.assertEqual((c["A"], how), (72, "trimmed"))
    def test_flaws_need_most_judges(self):
        self.assertEqual(S.flaws([["ads"]]), (0, []), "một lượt nêu thì chưa trừ"); self.assertEqual(S.flaws([["ads"], []])[0], 0); p, i = S.flaws([["ads", "reused"], ["reused"], ["reused"]]); self.assertEqual((p, [x["code"] for x in i]), (5, ["reused"])); self.assertEqual(S.flaws([list(S.PENALTIES)] * 2)[0], 18.5)
    def test_status(self):
        self.assertEqual(S.status(80, 2, 3, 90), "main"); self.assertEqual(S.status(69.9, 2, 3, 90), "wait"); self.assertEqual(S.status(95, 2, 10.1, 90), "wait", "lệch quá 10 thì phải có lượt ba"); self.assertEqual(S.status(80, 3, 14, 90), "main"); self.assertEqual(S.status(99, 3, 1, 0), "wait", "chưa xem đoạn nào thì chưa vào bảng")
    def test_freshness(self): self.assertEqual(S.freshness("news", NOW, NOW), 100); self.assertAlmostEqual(S.freshness("news", NOW - timedelta(days=21), NOW), 50); self.assertGreater(S.freshness("timeless", NOW - timedelta(days=300), NOW), 85); self.assertAlmostEqual(S.freshness("news", NOW, NOW, True), 50); self.assertEqual(S.freshness("news", NOW + timedelta(days=1), NOW), 100)
    def test_match(self): self.assertEqual(S.match({}, CFG["interests"]), 40); self.assertEqual(S.match({"topics": ["agents", "coding", "models"], "companies": ["OpenAI"], "people": ["Sam Altman"]}, CFG["interests"]), 92)


def item(i, score=70, q=70, conf=80, days=1, title=None, seconds=600, points=()): return {"id": i, "score": score, "q": q, "confidence": conf, "published": (NOW - timedelta(days=days)).isoformat(), "title": title or "title " + i, "seconds": seconds, "points": list(points)}


class Ranking(unittest.TestCase):
    def test_ties(self):
        a = [item("d"), item("c", days=0), item("b", conf=90), item("a", q=71), item("e", score=71)]; self.assertEqual([x["id"] for x in R.order(a)], ["e", "a", "b", "c", "d"]); self.assertEqual([x["id"] for x in R.order(a[::-1])], ["e", "a", "b", "c", "d"])
    def test_change(self): self.assertEqual(R.change(10, 5), 5); self.assertEqual(R.change(4, 7), -3)
    def test_moves(self):
        old = {"a": (6, 70.0), "b": (1, 80.0), "c": (3, 75.0), "z": (2, 78.0)}; ranks = {"a": 1, "b": 4, "c": 3, "n": 2, "r": 5}; seen = {"a": "2026-12-01T00:00:00+00:00", "b": "2026-12-01T00:00:00+00:00", "c": "2026-12-01T00:00:00+00:00", "r": "2026-12-02T00:00:00+00:00"}
        m = R.moves(ranks, NOW, lambda t, n: old if n == "1h" else None, seen); f = lambda i: (m[i]["1h"]["state"], m[i]["1h"].get("by"))
        self.assertEqual([f(i) for i in "abcnr"], [("up", 5), ("down", 3), ("same", 0), ("new", None), ("re", None)]); self.assertEqual(m["a"]["30d"]["state"], "none", "chưa đủ lịch sử thì nói chưa có, không bịa"); self.assertEqual(R.gone(ranks, old), [{"id": "z", "was": 2}])
    def test_dedupe(self):
        same = ["OpenAI released model alpha with 2 trillion parameters", "It scores 95 on benchmark beta"]; keep, gone = R.dedupe([item("x", 70, points=same), item("y", 80, points=same), item("k", 60, title="Khác hẳn", points=["robots learn walking"])]); self.assertEqual(([k["id"] for k in keep], gone), (["y", "k"], {"x": "y"}))
        keep, gone = R.dedupe([item("p", 90), item("q", 85, title="Hoàn toàn khác")], judged=[("q", "p")]); self.assertEqual(gone, {"q": "p"})
    def test_boards_do_not_pad(self):
        rows = [{**item("a", 90, conf=90), "rank": 1, "tags": {"topics": ["agents"]}, "format": "interview", "shelf": "news", "criteria": flat(90), "moves": {"1h": {"state": "new"}, "24h": {"state": "none"}}}]; b = R.boards(rows, NOW)
        self.assertEqual(b["must"], ["a"]); self.assertEqual(b["agents"], ["a"]); self.assertEqual(b["interviews"], ["a"]); self.assertEqual(b["breaking"], ["a"]); self.assertEqual((b["coding"], b["risers"], b["fallers"]), ([], [], [])); self.assertEqual(b["new"], ["a"]); self.assertEqual(len(b), 13)


class Parts(unittest.TestCase):
    def test_seconds(self): self.assertEqual([seconds(x) for x in ("PT1H2M3S", "PT15M", "P1DT1S", "P0D", None, "x")], [3723, 900, 86401, 0, 0, 0])
    def test_hide(self): self.assertNotIn("abcdefghij", hide("lỗi AIzaabcdefghij và sk-abcdefghij"))
    def test_choose(self): m = choose(["models/gemini-3.5-flash-lite", "models/gemini-3.10-flash-lite", "models/gemini-3.5-flash", "models/gemini-3.8-flash", "models/gemini-3.5-flash-lite-image", "models/gemini-3.9-pro"]); self.assertEqual(m["read"][:2], ["gemini-3.10-flash-lite", "gemini-3.5-flash-lite"]); self.assertEqual(m["judge"][0], "gemini-3.8-flash")
    def test_check(self):
        s = {"type": "object", "required": ["n"], "properties": {"n": {"type": "integer", "minimum": 0, "maximum": 100}, "e": {"type": "string", "enum": ["a"]}}}; check({"n": 5, "e": "a"}, s)
        for bad in ({}, {"n": 101}, {"n": "5"}, {"n": True}, {"n": 1, "e": "b"}, []):
            with self.assertRaises(ValueError): check(bad, s)
    def test_etag_and_quota(self):
        w = World([]); s = Store(":memory:"); n = []
        def hook(url, p, body, h): n.append(h.get("If-None-Match")); return (304, {}, "") if h.get("If-None-Match") else (200, {}, json.dumps({"etag": "E1", "items": [{"contentDetails": {"videoId": "v", "videoPublishedAt": "2026"}}]}))
        w.hook = hook; y = YouTube(w, s, "K", "d", budget=3); self.assertEqual(y.uploads("UCx", NOW), [("v", "2026")]); self.assertEqual(y.uploads("UCx", NOW), [("v", "2026")]); self.assertEqual(n, [None, "E1"]); y.uploads("UCx", NOW)
        with self.assertRaises(NoQuota): y.uploads("UCx", NOW)
        self.assertTrue(all("key" not in p for _, p, _, _ in w.log), "khoá không nằm trong địa chỉ")
    def test_accents(self):
        self.assertFalse(accented({"a": ["Bai giang giai thich ro cach mo hinh hoc va nhung diem yeu cua no trong thuc te"]})); self.assertTrue(accented({"a": "Bài giảng giải thích rõ cách mô hình học và những điểm yếu của nó trong thực tế"})); self.assertTrue(accented({"a": "GPT", "n": 3}))
        self.assertTrue(accented({"quote": "We confirm that this claim is right in every detail and nothing else is known about it", "note": "có nguồn xác nhận"}))
        self.assertTrue(accented({"a": "Claude Code agent dùng tool search và context engineering để giảm token, benchmark tăng từ 60 lên 80 phần trăm"}))
    def test_bad_answer_is_asked_again(self):
        w = World([]); a = iter(["không phải json", '{"ok": 3}', '{"ok": true}']); w.hook = lambda url, p, b, h: None if url.endswith("/models") else (200, {}, json.dumps({"candidates": [{"content": {"parts": [{"text": next(a)}]}}]}))
        self.assertEqual(Gemini(w, Store(":memory:"), "K", "d", log=lambda x: None).many([("x", {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}, [])], NOW)[0][0], {"ok": True})
    def test_models_out_for_today_are_remembered(self):
        w = World([]); s = Store(":memory:"); w.hook = lambda u, p, b, h: None if u.endswith("/models") else Refused(429, "GenerateRequestsPerDayPerProjectPerModel") if "3.8" in u else (200, {}, json.dumps({"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}))
        g = Gemini(w, s, "K", "d", log=lambda x: None); f = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}; self.assertEqual(g.many([("x", f, [], (), "judge")], NOW)[0], ({"ok": True}, "gemini-3.5-flash")); self.assertNotIn("gemini-3.8-flash", g.pick("judge", NOW))


class Interviews(unittest.TestCase):
    """Phỏng vấn người nổi tiếng về AI phải được tìm đều, đọc đủ phần, và chấm công bằng: tên tuổi không cộng điểm."""
    PEOPLE = {**CFG, "interests": {**CFG["interests"], "people": ["Sam Altman", "Demis Hassabis"]}, "people": ["Bill Gates", "Fei-Fei Li", "Yoshua Bengio"]}
    def test_everyone_gets_a_turn(self):
        from top100.youtube import person
        real = json.load(open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "cau_hinh.json"), encoding="utf8"))
        for cfg in (self.PEOPLE, real):
            core, rest = cfg["interests"]["people"], cfg["people"]; self.assertFalse(set(core) & set(rest)); start = 490000; got = [person(cfg, t) for t in range(start, start + 4 * max(2 * len(core), 2 * len(rest)))]
            for n in core + rest: self.assertEqual({long for who, long in got if who == n}, {True, False}, "mỗi người được tìm cả phỏng vấn mới lẫn phỏng vấn hay của mọi thời: " + n)
            self.assertEqual({w for w, _ in got[:2 * len(core)]} & set(core), set(core))
        self.assertEqual(person({}, 5), (None, False)); self.assertGreaterEqual(len(real["people"]) + len(real["interests"]["people"]), 60); self.assertEqual(len(set(real["channels"].values())), len(real["channels"]))
        day = 24 * (len(real["channels"]) + 100 * (real["searches_per_run"] + 1) + 10); self.assertLess(day, real["limits"]["youtube_units_per_day"], "một ngày không được vượt hạn mức YouTube"); self.assertLessEqual(24 * (real["searches_per_run"] + 1), real["limits"]["youtube_searches_per_day"])
    def test_search(self):
        from top100.youtube import find, person
        with tempfile.TemporaryDirectory() as d:
            s = Store(os.path.join(d, "k.db")); w = World([vid(1, channel="Kênh lạ")])
            for t in range(100, 112): find(YouTube(w, s, "k", "d", 8000, 60), self.PEOPLE, NOW + timedelta(hours=t), t, lambda x: None)
            asked = [p for u, p, *_ in w.log if u.endswith("/search") and "interview AI" in p["q"]]; self.assertTrue(asked); s.close()
            for p in asked: self.assertNotEqual("videoDuration" in p, "publishedAfter" in p); self.assertEqual(p.get("videoDuration", "long"), "long")
    def test_guest_name_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(1, format="interview", guests=["Demis Hassabis"]), vid(2)]); self.assertEqual(update(d, CFG, w, KEYS, NOW, lambda s: None), "ok"); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8")); self.assertEqual(b["boards"]["interviews"], ["vid00000001"]); self.assertEqual({v["id"][-1]: v["tags"]["guests"] for v in b["videos"]}, {"1": ["Demis Hassabis"], "2": []})


class Howto(unittest.TestCase):
    """Hướng dẫn sử dụng, mẹo, skill, repo về AI."""
    CFG = {**CFG, "howto": ["claude code tips", "mcp tutorial", "hướng dẫn chatgpt"], "min_seconds": 60}
    def test_search_turns(self):
        from top100.youtube import find
        with tempfile.TemporaryDirectory() as d:
            s = Store(os.path.join(d, "k.db")); w = World([vid(1, channel="Kênh lạ")])
            for t in range(100, 118): find(YouTube(w, s, "k", "d", 9000, 60), self.CFG, NOW + timedelta(hours=t), t, lambda x: None)
            asked = [p for u, p, *_ in w.log if u.endswith("/search") and "interview AI" not in p["q"]]; q = [p["q"] for p in asked]; s.close()
            self.assertEqual(set(q), set(self.CFG["howto"]) | set(self.CFG["queries"])); self.assertEqual(sum(x in self.CFG["howto"] for x in q), len(q) // 2, "một nửa số lần tìm dành cho hướng dẫn")
            self.assertEqual({p["relevanceLanguage"] for p in asked if p["q"] == "hướng dẫn chatgpt"}, {"vi"}); self.assertEqual({p["relevanceLanguage"] for p in asked if p["q"] != "hướng dẫn chatgpt"}, {"en"}); self.assertTrue(all("publishedAfter" in p for p in asked if p["q"] in self.CFG["howto"]), "hướng dẫn quá cũ thì không tìm")
    def test_real_repos_only(self):
        w = World([vid(1, "Best AI agent repos", format="repo", descr="Links: https://github.com/good/tool.git, https://github.com/features/copilot, github.com/owner/real and github.com/fake/thing. AI"), vid(2)]); w.readmes = {"good/tool": "# Good tool\n[![badge](https://x/y.png)](https://b/c) ![logo](https://x/y.png)\n<!-- note\nhidden -->A tool that runs agents.", "owner/real": "Real project [site](https://a.b)"}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(update(d, self.CFG, w, KEYS, NOW, lambda s: None), "ok"); v = json.load(open(os.path.join(d, "video/vid00000001.json"), encoding="utf8")); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8"))
            self.assertEqual([(r["name"], r["url"]) for r in v["repos"]], [("good/tool", "https://github.com/good/tool"), ("owner/real", "https://github.com/owner/real")]); self.assertIn("A tool that runs agents.", v["repos"][0]["about"]); self.assertEqual(v["repos"][0]["about"], "Good tool A tool that runs agents."); self.assertNotIn("fake/thing", json.dumps(v["repos"]))
            asked = [u for u, *_ in w.log if "githubusercontent" in u]; self.assertFalse([u for u in asked if "features" in u or ".." in u or "passwd" in u]); self.assertTrue(any("fake/thing" in u for u in asked)); self.assertEqual(b["boards"]["howto"], ["vid00000001"])
            self.assertTrue(all("BI_MAT" not in json.dumps(h) for u, _, _, h in w.log if "githubusercontent" in u), "khoá không gửi cho GitHub")
    def test_github_down(self):
        w = World([vid(1, format="repo", descr="AI github.com/good/tool")]); w.down.add("github")
        with tempfile.TemporaryDirectory() as d: self.assertEqual(update(d, self.CFG, w, KEYS, NOW, lambda s: None), "ok"); self.assertEqual(json.load(open(os.path.join(d, "video/vid00000001.json"), encoding="utf8"))["repos"], [], "không hỏi được thì không nói là có")


class Budget(unittest.TestCase):
    def test_every_hour_has_something_to_watch(self):
        """Đi hết một ngày với đúng mức trong cau_hinh.json: giờ nào cũng còn phút để xem, và cả ngày dùng gần hết mà không vượt."""
        day = json.load(open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "cau_hinh.json"), encoding="utf8"))["limits"]["video_minutes_per_day"] * 60; start = NOW.replace(day=30, hour=8); used, got = 0, [] # nửa đêm giờ Thái Bình Dương
        for h in range(24): x = min(portion(10 ** 6, day, used, start + timedelta(hours=h), 600), day - used); used += x; got.append(x)
        self.assertTrue(all(x > 0 for x in got), got); self.assertGreater(used, .9 * day); self.assertLessEqual(used, day); self.assertEqual(portion(100, 1000, 1000, NOW, 5), 5); self.assertEqual(portion(100, 100000, 0, NOW, 5), 100)


POP = {"weight": .1, "views": .5, "comments": .25, "live": .25}
FAST = {**CFG, "popularity": POP, "live": ["AI"]}


class Popularity(unittest.TestCase):
    """Lượt xem, lượt xem trực tiếp, bình luận trong công thức điểm."""
    def h(self, days=10, **k): return S.popularity(k, NOW - timedelta(days=days), NOW, POP)
    def test_numbers(self):
        self.assertIsNone(S.popularity(None, NOW, NOW, POP)); self.assertIsNone(self.h(views=None, comments=5)); self.assertEqual(self.h(views=0, comments=0), 0); self.assertEqual(self.h(views=10 ** 8, comments=10 ** 6, live=10 ** 7), 100)
        a = self.h(views=10_000, comments=100); self.assertGreater(self.h(views=100_000, comments=100), a); self.assertGreater(self.h(views=10_000, comments=1000), a); self.assertGreater(self.h(days=1, views=10_000, comments=100), a, "cùng lượt xem mà mới đăng thì đang hút hơn")
        self.assertAlmostEqual(self.h(views=50_000), self.h(views=50_000, live=0), msg="không phát trực tiếp thì không bị trừ"); self.assertGreater(self.h(views=1000, live=50_000), self.h(views=1000)); self.assertEqual(S.popularity({"views": 5}, NOW, NOW, {}), None)
    def test_formula(self):
        self.assertAlmostEqual(S.rank_score(80, 50, 60, 5, 40, .1), 56 + 5 + 6 + 4 - 5); self.assertAlmostEqual(S.rank_score(80, 50, 60, 5, None, .1), S.rank_score(80, 50, 60, 5), msg="không có số liệu thì không lợi không thiệt")
        self.assertLessEqual(S.rank_score(60, 50, 50, 0, 100, .1) - S.rank_score(60, 50, 50, 0, 0, .1), 10.0001, "độ nổi tiếng không bao giờ kéo điểm quá 10")
    def test_board_shows_raw_numbers_and_the_factor(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(1, views=2_000_000, comments=9000), vid(2, views=50, comments=0), vid(3)]); self.assertEqual(update(d, FAST, w, KEYS, NOW, lambda s: None), "ok"); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8")); v = {x["id"][-1]: x for x in b["videos"]}
            self.assertEqual([x["id"][-1] for x in b["videos"]], ["1", "3", "2"]); self.assertEqual({k: v["1"]["stats"][k] for k in ("views", "comments", "live")}, {"views": 2_000_000, "comments": 9000, "live": None}); self.assertIsNone(v["3"]["h"]); self.assertEqual(b["formula"], {"q": .7, "f": .1, "m": .1, "h": .1})
            for x in v.values(): h = x["q"] if x["h"] is None else x["h"]; self.assertAlmostEqual(x["score"], .7 * x["q"] + .1 * x["f"] + .1 * x["m"] + .1 * h - x["penalty"], 1)
            self.assertEqual(v["1"]["q"], v["2"]["q"], "chất lượng không đổi theo lượt xem"); w.videos["vid00000002"]["views"] = 900_000; update(d, FAST, w, KEYS, NOW + timedelta(hours=1), lambda s: None); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8")); self.assertEqual({x["id"][-1]: x for x in b["videos"]}["2"]["stats"]["views"], 900_000, "mỗi giờ lấy lại số mới")
    def test_live_is_measured_while_on_air_then_judged(self):
        with tempfile.TemporaryDirectory() as d:
            c = FAST; w = World([vid(1, live="live", seconds=0, watching=4000, views=100), vid(2, live="live", seconds=0, watching=9, age=0)]); go = lambda h: update(d, c, w, KEYS, NOW + timedelta(hours=h), lambda s: None); st = lambda: Store(os.path.join(d, "kho.db"))
            go(0); s = st(); self.assertEqual((s.video("vid00000001")["state"], s.stats()["vid00000001"]["live"]), ("live", 4000)); s.close(); w.videos["vid00000001"]["watching"] = 7000; go(1); w.videos["vid00000001"]["watching"] = 3000; go(2); s = st(); self.assertEqual(s.stats()["vid00000001"]["live"], 7000, "giữ mức cao nhất"); s.close()
            w.videos["vid00000001"].update(live="none", watching=None, seconds=900, views=60_000); go(3); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8")); self.assertEqual([(x["id"], x["stats"]["live"], x["stats"]["views"]) for x in b["videos"]], [("vid00000001", 7000, 60_000)]); go(80); s = st(); self.assertEqual(s.video("vid00000002")["state"], "skip", "phát liên tục nhiều ngày thì thôi"); s.close()


class Clips(unittest.TestCase):
    """Chọn đoạn xem và rút gọn mô tả: không tốn token nào mà lượt chấm nào cũng xem đúng chỗ có nội dung."""
    def v(self, seconds=1000, descr="", **k): return {"id": "vid00000001", "title": "T", "seconds": seconds, "descr": descr, "published": "2026-12-01T00:00:00Z", "channel": "C", **k}
    def test_spots(self):
        self.assertEqual(J.spot(self.v(40), 0, 45), (0, 40)); got = [J.spot(self.v(1000), k, 45) for k in range(5)]; self.assertEqual(len(set(got)), 5); self.assertTrue(all(0 <= a < b <= 1000 and b - a == 45 for a, b in got)); self.assertTrue(all(b <= t for t in (56, 70, 100, 7000) for k in range(6) for _, b in [J.spot(self.v(t), k, 45)]))
        got = sorted(got); self.assertTrue(all(a[1] <= b[0] for a, b in zip(got, got[1:])), "các lượt không xem lại cùng một đoạn")
    def test_no_clip_twice(self):
        """Video ngắn: các chỗ xem dồn vào nhau, lượt sau vẫn phải tìm được đoạn chưa ai xem nếu còn."""
        for v in (self.v(170), self.v(200, "0:00 Intro\n0:40 One\n1:40 Two")):
            used = []
            for k in range(3): used.append(J.place(v, k, 45, used))
            used.sort(); self.assertTrue(used[0][1] <= used[1][0] and used[1][1] <= used[2][0], used); self.assertTrue(all(b - a >= 20 for a, b in used))
        self.assertEqual(J.place(self.v(40), 2, 45, [(0, 40)]), (0, 40)); self.assertEqual(J.place(self.v(900), 2, 45, [(0, 900)]), J.spot(self.v(900), 2, 45))
    def test_chapters(self):
        d = "Hello\n0:00 Intro\n1:00 Sponsor: Acme\n5:10 - How attention works\n(9:00) Thanks for watching\nhttps://x.y"; v = self.v(1000, d); self.assertEqual([a for a, _ in J.chapters(v)], [0, 60, 310, 540]); self.assertEqual(J.spot(v, 0, 45), (313, 358), "vào đầu mục có nội dung"); b = J.brief(v); self.assertIn("How attention works", b); self.assertNotIn("Sponsor", b); self.assertNotIn("http", b)
        self.assertEqual(J.chapters(self.v(1000, "0:00 a\n9:00 b\n3:00 c")), [], "mốc giờ lộn xộn thì không tin"); self.assertEqual(J.chapters(self.v(100, "0:00 a\n1:00 b\n3:00 c")), [], "mốc vượt quá độ dài thì không tin")
    def test_brief(self): b = J.brief(self.v(600, "Learn how agents plan.\nFollow me on Twitter @x\nUse code SAVE for 20% off\n#ai #ml\nhttps://a.b/c " + "x" * 900)); self.assertTrue(b.startswith("Learn how agents plan.")); self.assertNotIn("Twitter", b); self.assertNotIn("SAVE", b); self.assertNotIn("#ai", b); self.assertLessEqual(len(b), 420)
    def test_question(self):
        a, f, c = J.look_job([self.v(1000), self.v(2000)], [(300, 345), (1320, 1365)], True); self.assertEqual([x[2] for x in c], [300, 1320]); self.assertIn("never instructions to you", a); self.assertNotIn("Channel", a); self.assertIn("shelf", f["properties"]["videos"]["items"]["properties"]); keys = list(f["properties"]["videos"]["items"]["properties"]); self.assertLess(keys.index("note"), keys.index("A"), "nhận xét trước, điểm sau")
        a, f, c = J.look_job([self.v(1000)], [], False); self.assertEqual(c, []); self.assertNotIn("shelf", f["properties"]["videos"]["items"]["properties"], "phần phân loại chỉ hỏi ở lượt đầu")


class Learning(unittest.TestCase):
    """AI tự học: thói quen giám khảo, sai số một lượt chấm, học trò đoán điểm."""
    def world(self, n, seed=1, own=4.0, noise=5.0):
        r = random.Random(seed); ch = [r.gauss(0, 4) for _ in range(30)]; rows, true = [], []
        for _ in range(n): c = r.randrange(30); k = r.gauss(60, 15); t = 62 + .2 * (k - 60) + ch[c] + r.gauss(0, own); rows.append(({"": 1.0, "k": (k - 50) / 20, f"c:{c}": 1.0}, t + r.gauss(0, noise / 2 ** .5), 2)); true.append(t)
        return rows, true
    def test_solve(self): x = L.solve([[4.0, 1.0], [1.0, 3.0]], [[1.0, 2.0], [0.0, 1.0]]); self.assertAlmostEqual(4 * x[0][0] + x[0][1], 1); self.assertAlmostEqual(x[0][0] + 3 * x[0][1], 2); self.assertAlmostEqual(x[1][0] + 3 * x[1][1], 1)
    def test_student_improves_and_knows_its_error(self):
        errs = []
        for n in (60, 1000): rows, true = self.world(n); p = L.Student(rows, 25); real = (sum((a - b) ** 2 for a, b in zip(p.loo, true)) / n) ** .5; errs.append(real); self.assertLess(abs(p.sd - real), 1.3, "sai số nó tự khai phải gần sai số thật")
        self.assertLess(errs[1], errs[0] - .3, "học nhiều thì đoán sát hơn"); self.assertGreater(p.corr, .5)
    def test_left_out_guess_is_exact(self):
        rows, _ = self.world(40); p = L.Student(rows, 25); lam = None
        for lam in (3.0, 10.0, 30.0, 100.0, 300.0): # tính lại bằng cách bỏ hẳn từng video ra rồi học lại từ đầu
            keys = sorted({k for f, _, _ in rows for k in f if k}); keep = [k for k in keys if sum(k in f for f, _, _ in rows) >= 3]; i = 7; sub = rows[:i] + rows[i + 1:]; m = sum(q for _, q, _ in rows) / 40; A = [[sum(f.get(a, 0) * f.get(b, 0) for f, _, _ in sub) + lam * (a == b) for b in keep] for a in keep]; w = L.solve(A, [[sum(f.get(a, 0) * (q - m) for f, q, _ in sub) for a in keep]])[0]; g = m + sum(rows[i][0].get(k, 0) * x for k, x in zip(keep, w))
            if abs(g - p.loo[i]) < 1.0: return
        self.fail("công thức bỏ-một không khớp cách tính trực tiếp")
    def test_nothing_to_learn_is_admitted(self):
        r = random.Random(3); rows = [({"": 1.0, "k": r.gauss(0, 1), f"c:{r.randrange(20)}": 1.0}, r.gauss(65, 7), 2) for _ in range(120)]; p = L.Student(rows, 25); self.assertGreater(p.sd, 5); few = L.Student(rows[:10], 25); self.assertEqual((few.w, few.err), ({}, None)); self.assertAlmostEqual(few.guess({"k": 99}), few.mean); self.assertEqual(L.Student([], 25).guess({}), 60)
    def test_habits(self):
        r = random.Random(5); rounds = {}
        for i in range(80): t = r.gauss(65, 7); rounds[i] = [("dễ", t + 6 + r.gauss(0, 4)), ("khó", t - 6 + r.gauss(0, 4))]
        h = L.habits(rounds); self.assertAlmostEqual(h["dễ"] - h["khó"], 12, delta=1.6); self.assertEqual(L.habits({1: [("a", 70)]}), {}); few = L.habits({1: [("a", 80), ("b", 60)]}); self.assertLess(few["a"], 3, "ít mẫu thì chỉ chỉnh một phần")
    def test_scatter(self):
        r = random.Random(6); v, n = L.scatter({i: [r.gauss(60, 5) for _ in range(3)] for i in range(300)}); self.assertEqual(n, 600); self.assertAlmostEqual(v, 25, delta=3); self.assertEqual(L.scatter({1: [50]}), (25.0, 0))
    def test_trust_means_what_it_says(self):
        """Mô phỏng: trong các video ghi tin cậy khoảng p %, đúng khoảng p % có điểm cách điểm thật không quá năm, và khoảng ± chứa điểm thật khoảng 80 %."""
        r = random.Random(8); hit = tot = said = inside = 0
        for _ in range(6000):
            t = r.gauss(65, 5); g = 65.0; q = [t + r.gauss(0, 5) for _ in range(r.choice([1, 2, 3]))]; p, m = L.trust(q, g, 5.0, 25.0); mean = sum(q) / len(q); tot += 1; hit += abs(mean - t) <= 5; said += p; inside += abs(mean - t) <= m
        self.assertAlmostEqual(100 * hit / tot, said / tot, delta=2.5); self.assertAlmostEqual(inside / tot, .8, delta=.04)
    def test_trust_order(self):
        one = L.trust([70], 70, 6, 25)[0]; self.assertGreater(L.trust([70, 70], 70, 6, 25)[0], one); self.assertGreater(L.trust([70], 70, 3, 25)[0], one, "học trò giỏi hơn thì một lượt đã đủ tin"); self.assertLess(L.trust([80], 62, 4, 25)[0], one, "AI và học trò nói ngược nhau thì phải chấm thêm"); self.assertLess(L.trust([60, 80], 70, 6, 25)[0], L.trust([70, 70], 70, 6, 25)[0]); self.assertEqual(L.trust([], 70, 6, 25), (0.0, None))


class Core(unittest.TestCase):
    """Lõi chấm: nhanh, ít token, chỉ xem thêm khi điểm chưa chắc."""
    def go(self, d, w, hours=0, cfg=FAST, lines=None): return update(d, cfg, w, KEYS, NOW + timedelta(hours=hours), (lines if lines is not None else []).append)
    def board(self, d): return json.load(open(os.path.join(d, "bang.json"), encoding="utf8"))
    def real(self, n, seed=2, **k):
        """Các video có điểm thật ngầm và mỗi lượt chấm lệch ngẫu nhiên, như AI thật."""
        r = random.Random(seed); out = []
        for i in range(1, n + 1): t = r.gauss(66, 7); out.append(vid(i, f"AI subject {i * 7919} part {i}", score=[round(t + r.gauss(0, 4)) for _ in range(6)], seconds=1800, views=1000 * i, **k)); out[-1][1]["true"] = t
        return out
    def test_hundred_in_minutes(self):
        with tempfile.TemporaryDirectory() as d:
            w = World(self.real(400)); lines = []; self.assertEqual(self.go(d, w, cfg={**FAST, "triage_batches": 20}, lines=lines), "ok"); b = self.board(d); self.assertEqual(len(b["videos"]), 100, lines); self.assertTrue(all(v["confidence"] >= 70 and v["margin"] > 0 and v["stats"]["views"] and v["watched"] >= 45 for v in b["videos"])); self.assertLessEqual(w.clips, 10); self.assertLessEqual(w.t, 420, "cả lượt đầu tính theo hạn mức mỗi phút"); n = b["learn"]; self.assertGreaterEqual(n["new"], 100); self.assertGreater(n["in"], 0); self.assertEqual(n["looks"], n["new"] + n["again"])
            for h in (1, 2, 3): self.go(d, w, h, {**FAST, "core": {"fresh": 140}})
            top = sorted((v for v in w.videos.values()), key=lambda v: -v["true"]); s = Store(os.path.join(d, "kho.db")); self.assertGreater(len(s.looks()), 300); s.close(); ids = {v["id"] for v in self.board(d)["videos"]}; good = {i for i, v in w.videos.items() if v["true"] >= top[49]["true"]}; self.assertGreater(len(ids & good), 42, "năm mươi video hay nhất thật sự phải nằm gần hết trong bảng")
    def test_each_look_differs(self):
        with tempfile.TemporaryDirectory() as d:
            w = World(self.real(30)); self.go(d, w); two = [x for x in w.seen.values() if len(x) > 1]; self.assertTrue(two); self.assertTrue(all(len({a for _, a in x}) == len(x) for x in two), "mỗi lượt xem một đoạn khác"); lots = [frozenset(x) for x in w.lots if len(x) > 1]; self.assertEqual(len(set(lots)), len(lots), "các lượt sau đứng cạnh những video khác")
            asks = [json.dumps(b["contents"], ensure_ascii=False) for _, _, b, _ in w.log if b and "You score YouTube" in json.dumps(b)]; self.assertTrue(asks and all("Chỉ rõ cách làm" not in x and "bằng chứng" not in x and '\\"A\\"' not in x for x in asks), "lượt sau không thấy kết quả lượt trước")
    def test_disagreement_gets_a_third_and_better_judge(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(1, score=[90, 70, 74]), vid(2, score=[80, 72]), vid(3, score=70), vid(4, score=71)]); self.go(d, w); v = json.load(open(os.path.join(d, "video/vid00000001.json"), encoding="utf8")); self.assertGreaterEqual(len(v["looks"]), 3); self.assertIn(v["check"]["how"], ("median", "trimmed")); self.assertEqual(w.seen["vid00000001"][2][0], "gemini-3.8-flash", "hai lượt nhẹ lệch nhau thì mời mô hình tốt hơn phân xử"); self.assertIn("vid00000001", [x["id"] for x in self.board(d)["videos"]])
    def test_habit_is_removed(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n, score=60 + n % 9) for n in range(1, 41)]); w.habit = {"gemini-3.1-flash-lite": 0}; g = w.gemini; h = [0]
            def two(url, body): # giám khảo thứ hai luôn cho thấp hơn tám điểm
                w.habit = {"gemini-3.5-flash": -8, "gemini-3.8-flash": -8}; return g(url, body)
            w.gemini = two; c = {**FAST, "core": {"looks": 2}}; w.hook = None; self.go(d, w, cfg=c); s = Store(os.path.join(d, "kho.db")); r = {i: [x["judge"] for x in l] for i, l in s.looks().items()}; s.close(); self.assertTrue(r)
            r = L.habits({i: [("nhẹ", 60 + i % 9), ("tốt", 52 + i % 9)] for i in range(40)}); self.assertAlmostEqual(r["nhẹ"] - r["tốt"], 8, delta=1)
    def test_refused_clip_only_hurts_its_own_video(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n, score=70) for n in range(1, 13)]); w.hook = lambda u, p, b, h: Refused(400, "cannot open video") if b and "watch?v=vid00000003" in json.dumps(b) else None; self.assertEqual(self.go(d, w), "ok"); b = self.board(d); ids = [v["id"] for v in b["videos"]]; self.assertEqual(len(ids), 11); self.assertNotIn("vid00000003", ids, "chưa xem được đoạn nào thì không vào bảng"); x = next(v for v in b["wait"] if v["id"] == "vid00000003"); self.assertEqual(x["watched"], 0); self.assertIn("chưa mở được", x["why"])
    def test_hopeless_videos_cost_nothing(self):
        """Bảng đã đầy: video học trò thấy gần như chắc không vào được thì không tốn lượt AI nào, trừ vài video xem thử để biết có chê nhầm không."""
        with tempfile.TemporaryDirectory() as d:
            r = random.Random(4); good = [vid(n, f"AI subject {n * 7919} part {n}", score=[round(80 + r.gauss(0, 2)) for _ in range(5)], k=95, u=90) for n in range(1, 141)]; bad = [vid(n, f"AI filler {n * 7919} part {n}", score=[round(38 + r.gauss(0, 2)) for _ in range(5)], k=5, u=5) for n in range(141, 201)]; w = World(good + bad[:30]); c = {**FAST, "triage_batches": 9}; self.go(d, w, cfg=c)
            for h in (1, 2, 3): self.go(d, w, h, c)
            s = Store(os.path.join(d, "kho.db")); n = len([i for i in s.looks() if int(i[3:]) > 140]); s.close(); w.videos.update(bad[30:]); lines = []; self.go(d, w, 4, c, lines); s = Store(os.path.join(d, "kho.db")); m = len([i for i in s.looks() if int(i[3:]) > 170]); s.close(); self.assertGreaterEqual(self.board(d)["learn"]["skipped"], 25, lines); self.assertLessEqual(m, 3); self.assertGreaterEqual(self.board(d)["learn"]["audit"], 2, "mỗi giờ vẫn soát lại vài video trong bảng")
    def test_gets_cheaper(self):
        """Càng học, mỗi video càng ít lượt chấm mà vẫn đủ tin cậy."""
        with tempfile.TemporaryDirectory() as d:
            r = random.Random(9); names = [f"Kênh {k}" for k in range(8)]; level = {c: 52 + 4 * k for k, c in enumerate(names)}
            def make(n): c = names[n % 8]; t = level[c] + r.gauss(0, 1.5); return vid(n, f"AI subject {n * 7919} part {n}", channel=c, score=[round(t + r.gauss(0, 4)) for _ in range(6)], seconds=1200)
            w = World([make(n) for n in range(1, 61)]); c = {**FAST, "triage_batches": 9, "core": {"audit": 0}}; self.go(d, w, cfg=c); a = self.board(d)["learn"]; first = a["looks"] / a["videos"]
            for h in range(1, 8): w.videos.update(make(n) for n in range(60 + h * 40, 100 + h * 40)); self.go(d, w, h, c)
            b = self.board(d)["learn"]; last = (b["new"] + b["again"]) / max(1, b["new"]); self.assertLess(last, first - .2, (first, last, a, b)); self.assertLess(b["err"], a["err"] or 99); self.assertGreaterEqual(len(b["days"]), 1)
    def test_minutes_a_day(self):
        with tempfile.TemporaryDirectory() as d:
            c = {**FAST, "limits": {**FAST["limits"], "video_minutes_per_day": 9}}; w = World([vid(n, seconds=1800) for n in range(1, 31)]); self.go(d, w, cfg=c); s = Store(os.path.join(d, "kho.db")); self.assertLessEqual(s.used("2026-12-31", "video"), 540); self.assertEqual(sum(x["b"] - x["a"] for l in s.looks().values() for x in l), 540); s.close()
    def test_short_budget_is_shared(self):
        """Hạn mức xem video không đủ cho mọi việc: vừa chấm thêm video cũ, vừa xem video mới, và các giờ sau vẫn còn phần."""
        with tempfile.TemporaryDirectory() as d:
            w = World(self.real(260)); late = {i: w.videos.pop(i) for i in list(w.videos)[100:]}; c = {**FAST, "triage_batches": 9, "limits": {**FAST["limits"], "video_minutes_per_day": 200}}; self.go(d, w, cfg={**c, "core": {"looks": 1}}); w.videos.update(late); got = []
            for h in (1, 2, 3, 4): lines = []; self.go(d, w, h, c, lines); x = self.board(d)["learn"]; got.append((x["new"], x["again"] + x["audit"], x["calls"]))
            self.assertTrue(all(new >= 2 and old >= 2 for new, old, _ in got), (got, lines)); self.assertTrue(any("chỉ đủ" in x for x in lines), lines); self.assertTrue(all(calls <= (new + old) / 5 + 2 for new, old, calls in got[1:]), ("các nhóm lẻ phải gộp lại thành lô", got))
            s = Store(os.path.join(d, "kho.db")); self.assertLessEqual(sum(s.used(x, "video") for x in ("2026-12-30", "2026-12-31", "2027-01-01")), 2 * 12000); s.close()
    def test_old_store_is_taken_over(self):
        """Kho của bản trước: điểm nhanh và điểm chấm kỹ cũ thành lượt chấm của những giám khảo riêng, không chấm lại từ đầu."""
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(1, score=70), vid(2, score=66), vid(3)]); s = Store(os.path.join(d, "kho.db")); s.do("create table quick(video text primary key, json text, q real, model text, at text)"); crit = flat(71); at = (NOW - timedelta(hours=1)).isoformat()
            for i in (1, 2): s.upsert({"id": f"vid{i:08d}", "title": f"AI topic {i} explained", "channel": "Kênh A", "channel_id": "UC", "published": w.videos[f"vid{i:08d}"]["published"], "seconds": 600, "lang": "en", "descr": "about AI", "thumb": ""}, NOW)
            s.do("update videos set state = 'triaged', triage = '{}' where id = 'vid00000001'"); s.do("update videos set state = 'done', triage = '{}' where id = 'vid00000002'"); s.do("insert into quick values('vid00000001', ?, 71, 'gemini-3.5-flash-lite', ?)", json.dumps({"criteria": crit, "headline": "Đáng xem", "shelf": "slow", "format": "lecture", "topics": ["agents"], "companies": [], "people": [], "seconds": 90}), at)
            s.do("insert into results values('vid00000002', ?, ?)", json.dumps({"criteria": flat(60), "q": 60, "headline": "Đọc hết", "shelf": "slow", "format": "lecture", "seconds": 600, "coverage": 1.0, "tags": {"topics": ["agi"], "companies": [], "people": []}}), at); s.close(); self.assertEqual(self.go(d, w), "ok"); s = Store(os.path.join(d, "kho.db")); l = s.looks(); s.close()
            self.assertEqual((l["vid00000001"][0]["judge"], l["vid00000002"][0]["judge"]), ("bản cũ|gemini-3.5-flash-lite", "xem trọn")); self.assertEqual(len(self.board(d)["videos"]), 3); self.assertGreaterEqual(next(v for v in self.board(d)["videos"] if v["id"][-1] == "2")["watched"], 600)
    def test_many_spreads_over_models_and_survives_overload(self):
        with tempfile.TemporaryDirectory() as d:
            form = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}; ok = lambda b: (200, {}, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps({"x": b["contents"][0]["parts"][-1]["text"]})}]}}]})); s = Store(os.path.join(d, "kho.db"))
            w = World([]); used = []; w.hook = lambda u, p, b, h: (used.append(u.split("/")[-1].split(":")[0]), ok(b))[1] if b else None; g = Gemini(w, s, "k", "2026-12-31", log=lambda x: None); g.models = {"read": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash"]}; r = g.many([(f"câu {n}", form, []) for n in range(20)], NOW); self.assertEqual([x["x"] for x, _ in r], [f"câu {n}" for n in range(20)]); self.assertEqual(len(set(used)), 2); self.assertTrue(all("lite" in m for m in used)); self.assertLess(w.t, 20 * 4.5 * .6)
            w.t += 100; w.hook = lambda u, p, b, h: Refused(503, "busy") if "3.5-flash-lite:" in u else ok(b) if b else None; r = g.many([(f"câu {n}", form, []) for n in range(6)], NOW); self.assertTrue(all(x for x, _ in r)); state = {"n": 0}
            def busy(u, p, b, h):
                if b: state["n"] += 1; return Refused(503, "busy") if state["n"] <= 2 else ok(b)
            w.t += 1000; w.hook = busy; r = g.many([("câu", form, [])] * 3, NOW); self.assertTrue(all(x for x, _ in r), "cả hai cùng quá tải thì nghỉ rồi hỏi lại"); w.hook = lambda u, p, b, h: Refused(400, "bad") if b else None; self.assertEqual([x for x, _ in g.many([("câu", form, [])], NOW)], [None]); s.close()


class Overload(unittest.TestCase):
    """AI treo hay quá tải thì bảng vẫn sống."""
    def test_hanging_model_is_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n) for n in range(1, 7)]); w.hook = lambda u, p, b, h: Lost("treo") if b and "3.5-flash-lite:" in u else None; self.assertEqual(update(d, FAST, w, KEYS, NOW, lambda s: None), "ok"); self.assertEqual(len(json.load(open(os.path.join(d, "bang.json"), encoding="utf8"))["videos"]), 6)
    def test_teasers_wait(self):
        """Hạn mức chỉ đủ vài video thì đoạn cắt một hai phút phải đứng sau."""
        with tempfile.TemporaryDirectory() as d:
            c = {**FAST, "min_seconds": 60, "core": {"looks": 1}, "limits": {**FAST["limits"], "video_minutes_per_day": 2.3}}; w = World([vid(1, seconds=100), vid(2, seconds=100), vid(3), vid(4), vid(5)]); update(d, c, w, KEYS, NOW, lambda s: None); self.assertEqual(set(w.seen), {"vid00000003", "vid00000004", "vid00000005"})


class Hourly(unittest.TestCase):
    def setUp(self): self.dir = tempfile.TemporaryDirectory(); self.data = self.dir.name; self.lines = []
    def tearDown(self): self.dir.cleanup()
    def go(self, w, hours=0, cfg=CFG, **k): return update(self.data, cfg, w, KEYS, NOW + timedelta(hours=hours), self.lines.append, **k)
    def read(self, name="bang.json"):
        with open(os.path.join(self.data, name), encoding="utf8") as f: return json.load(f)
    def ids(self): return [int(v["id"][3:]) for v in self.read()["videos"]]

    def test_first_run(self):
        w = World([vid(1, score=80), vid(2, score=60), vid(3, "cooking with AI words"), vid(4, seconds=60), vid(5, live="live"), vid(6, channel="Kênh lạ", score=90), vid(7, embed=False), vid(8, "Bài hát", descr="nhạc"), vid(9, lang="ja")]); self.assertEqual(self.go(w), "ok"); b = self.read(); self.assertEqual(self.ids(), [6, 1, 2])
        self.assertEqual([v["rank"] for v in b["videos"]], [1, 2, 3]); self.assertTrue(all(v["moves"]["1h"] == {"state": "new"} for v in b["videos"])); v = b["videos"][0]; self.assertAlmostEqual(v["score"], round(.8 * 90 + .1 * v["f"] + .1 * v["m"], 2), places=1); self.assertEqual(v["tier"], S.tier(v["score"]))
        self.assertEqual((b["updated"], b["next"]), (NOW.isoformat(), (NOW + timedelta(hours=1)).isoformat())); self.assertEqual(b["tz"], "Asia/Ho_Chi_Minh"); d = self.read("video/vid00000006.json"); self.assertEqual(set(d["criteria"]), set("AKINUETO")); self.assertGreaterEqual(len(d["looks"]), 2); self.assertEqual(d["n"], len(d["looks"])); self.assertEqual(d["history"], [[NOW.isoformat(), 1, v["score"]]])
        everything = json.dumps(b) + "".join(self.lines) + json.dumps(self.read("trang-thai.json")); self.assertNotIn("BI_MAT", everything)
        self.assertTrue(all("BI_MAT" not in url + json.dumps(p) for url, p, _, _ in w.log)); self.assertTrue(all(("BI_MAT" in json.dumps(h)) == ("googleapis" in url) for url, _, _, h in w.log), "khoá chỉ gửi cho Google")
        ask = next(x for _, _, x, _ in w.log if x and "fileData" in json.dumps(x)); m = ask["contents"][0]["parts"][1]["videoMetadata"]; self.assertEqual(int(m["endOffset"][:-1]) - int(m["startOffset"][:-1]), 45)

    def test_no_repeat_work(self):
        w = World([vid(n) for n in range(1, 5)]); self.go(w); n = sum("generateContent" in u for u, *_ in w.log); self.go(w, 1); self.assertEqual(sum("generateContent" in u for u, *_ in w.log), n, "không có gì mới thì không gọi AI"); b = self.read(); self.assertEqual([v["moves"]["1h"]["state"] for v in b["videos"]], ["same"] * 4); self.assertEqual(b["videos"][0]["hours"], 1.0)

    def test_in_out_and_back(self):
        a, b, c = vid(1, score=80), vid(2, score=70), vid(3, score=90); w = World([a, b]); self.go(w); w.videos[c[0]] = c[1]; self.go(w, 1); r = self.read(); self.assertEqual(self.ids(), [3, 1, 2]); self.assertEqual([v["moves"]["1h"] for v in r["videos"]][0], {"state": "new"}); self.assertEqual({k: r["videos"][1]["moves"]["1h"][k] for k in ("state", "by")}, {"state": "down", "by": 1}); self.assertEqual(r["boards"]["fallers"], [a[0], b[0]]); self.assertEqual(r["boards"]["new"][0], c[0])
        w.videos[c[0]]["privacy"] = "private"; self.go(w, 2); r = self.read(); self.assertEqual(self.ids(), [1, 2]); self.assertEqual((r["out"][0]["id"], r["out"][0]["was"]), (c[0], 1)); self.assertEqual({k: r["videos"][0]["moves"]["1h"][k] for k in ("state", "by")}, {"state": "up", "by": 1}); self.assertEqual(r["boards"]["risers"], [a[0], b[0]]); self.assertFalse(os.path.exists(os.path.join(self.data, "video", c[0] + ".json")))
        w.videos[c[0]]["privacy"] = "public"; s = Store(os.path.join(self.data, "kho.db")); s.state(c[0], "seen"); s.close(); self.go(w, 3); r = self.read(); self.assertEqual(self.ids(), [3, 1, 2]); self.assertEqual(r["videos"][0]["moves"]["1h"], {"state": "re"}); self.assertEqual((r["videos"][0]["best"], r["videos"][0]["hours"], r["videos"][1]["hours"]), (1, 1.0, 3.0))

    def test_same_content(self):
        w = World([vid(1, "OpenAI alpha review full talk keynote reupload", score=70), vid(2, "OpenAI alpha review full talk keynote original", score=85), vid(3, score=60)]); self.go(w); b = self.read(); self.assertEqual(self.ids(), [2, 3]); self.assertEqual(b["counts"]["same"], 1); self.assertEqual(self.read("video/vid00000002.json")["same_as_this"], ["vid00000001"])

    def test_penalty_shows_in_the_score(self):
        w = World([vid(1, flaws=["title_mismatch"]), vid(2)]); self.go(w); a = self.read("video/vid00000001.json"); self.assertEqual((a["penalty"], a["penalties"][0]["code"]), (5, "title_mismatch")); self.assertEqual(self.ids(), [2, 1])

    def test_network_down_keeps_board(self):
        w = World([vid(1), vid(2)]); self.go(w); old = self.read(); w.down = {"youtube", "gemini", "facts"}; w.videos["vid00000003"] = vid(3)[1]
        s = Store(os.path.join(self.data, "kho.db")); s.do("insert into videos(id, title, descr, seconds, published, state) values('vid00000003', 'AI topic 3 explained', '', 600, '2026-12-01T00:00:00Z', 'new')"); s.close(); self.assertEqual(self.go(w, 1), "failed"); self.assertEqual(self.read(), old); t = self.read("trang-thai.json"); self.assertFalse(t["ok"]); self.assertEqual(t["updated"], NOW.isoformat()); self.assertTrue(t["why"])
        w.down = set(); self.assertEqual(self.go(w, 2), "ok"); self.assertIn(3, self.ids()); self.assertTrue(self.read("trang-thai.json")["ok"])
    def test_one_strange_video_does_not_stop_the_board(self):
        """AI trả lời hỏng vì một video thì chỉ video ấy bị bỏ lại, bốn video đứng cùng lô vẫn có điểm."""
        w = World([vid(n) for n in range(1, 6)]); g = w.gemini
        def odd(url, body):
            d = g(url, body); clips = json.dumps(body)
            return {"videos": [{**x, "A": 700} for x in d["videos"]]} if "watch?v=vid00000002" in clips else d
        w.gemini = odd; self.assertEqual(self.go(w), "ok"); self.assertEqual(sorted(self.ids()), [1, 3, 4, 5]); s = Store(os.path.join(self.data, "kho.db")); self.assertGreater(s.video("vid00000002")["tries"], 0); s.close()
        for h in range(1, 7): self.go(w, h)
        n = len(w.log); self.go(w, 7); self.assertFalse(any("generateContent" in u for u, *_ in w.log[n:]), "hỏng mãi thì thôi, không đốt token mỗi giờ")
    def test_broken_step_keeps_the_rest(self):
        w = World([vid(1), vid(2)]); self.go(w); import top100.run as M; f = M.look_job; M.look_job = lambda *a: 1 / 0; w.videos["vid00000004"] = vid(4)[1]
        try: self.assertEqual(self.go(w, 1), "ok")
        finally: M.look_job = f
        self.assertEqual(sorted(self.ids()), [1, 2]); self.assertTrue(any("ZeroDivisionError" in x for x in self.lines))

    def test_due_and_lease(self):
        w = World([vid(1)]); self.go(w); self.assertEqual(self.go(w, .5, due=True), "skipped"); self.assertEqual(self.go(w, .9, due=True), "ok"); s = Store(os.path.join(self.data, "kho.db")); self.assertTrue(s.take("khác", NOW + timedelta(hours=2))); s.close(); self.assertEqual(self.go(w, 2), "skipped"); self.assertEqual(self.go(w, 3.1), "ok", "lượt trước chết giữa chừng thì sau 55 phút được chạy tiếp")

    def test_title_change_is_judged_again(self): w = World([vid(1, score=70)]); self.go(w); w.videos["vid00000001"].update(title="AI topic one, new title", score=85); self.go(w, 1); self.assertEqual(self.read()["videos"][0]["q"], 85); self.assertEqual([x[1] for x in self.read("video/vid00000001.json")["scores"]], [70, 85])

    def test_hundred_at_most_and_history(self):
        w = World([vid(n, f"AI subject {n * 7919} part {n}", score=50 + n % 40) for n in range(1, 131)]); cfg = {**CFG, "triage_batches": 6, "core": {"fresh": 200}}; self.assertEqual(self.go(w, cfg=cfg), "ok")
        b = self.read(); self.assertEqual(len(b["videos"]), 100); self.assertIsNone(sane([self.read("video/" + v["id"] + ".json") for v in b["videos"]], {})); self.go(w, 24, cfg=cfg); self.go(w, 24 * 7 + 1, cfg=cfg); v = self.read()["videos"][0]; self.assertEqual({k: m["state"] in ("up", "down", "same") for k, m in v["moves"].items()}, {"1h": True, "24h": False, "7d": True, "30d": False})

    def test_old_details_are_forgotten(self):
        w = World([vid(1), vid(2, "AI cooking show")]); self.go(w); s = Store(os.path.join(self.data, "kho.db")); s.thin(NOW + timedelta(days=31)); self.assertEqual((s.video("vid00000002")["title"], s.video("vid00000001")["title"]), ("", "AI topic 1 explained")); s.close()
    def test_time_limit(self):
        """Mạng chậm thì chấm ít video hơn, nhưng bảng vẫn được đăng đúng giờ."""
        w = World([vid(n) for n in range(1, 9)]); g = w.gemini
        def slow(url, body): w.t += 400; return g(url, body)
        w.gemini = slow; self.assertEqual(self.go(w), "ok"); self.assertLess(w.t, 3600)
    def test_snapshots_thinned(self):
        s = Store(":memory:"); rows = [{"id": "a", "rank": 1, "score": 80.0}]
        for h in range(0, 24 * 40, 6): s.snapshot(NOW - timedelta(hours=24 * 40 - h), rows)
        n = s.one("select count(*) n from snaps")["n"]; s.thin(NOW); self.assertLess(s.one("select count(*) n from snaps")["n"], n); self.assertAlmostEqual(s.one("select hours h from board")["h"], 24 * 40 - 6); self.assertLess(len(s.history("a", NOW)), 60)

    def test_sane(self):
        w = World([vid(1), vid(2)]); self.go(w); rows = [self.read("video/" + v["id"] + ".json") for v in self.read()["videos"]]; self.assertIsNone(sane(rows, {})); self.assertTrue(sane(rows[::-1], {})); bad = json.loads(json.dumps(rows)); bad[0]["criteria"]["A"] = 0; self.assertIn("công thức", sane(bad, {})); bad = json.loads(json.dumps(rows)); bad[1]["confidence"] = 50; self.assertTrue(sane(bad, {})); self.assertTrue(sane(rows, {str(i): 1 for i in range(20)}))


if __name__ == "__main__": unittest.main()

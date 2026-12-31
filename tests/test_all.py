import json
import os
import tempfile
import unittest
from datetime import timedelta

from tests.fake import CFG, NOW, World, vid
from top100 import ranking as R
from top100 import scoring as S
from top100.facts import Facts, doc, quoted
from top100.gemini import Gemini, NoBudget, accented, check, choose
from top100.judge import dossier_text, merge, settle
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
    def test_two_rounds_average(self): c, how = S.combine(flat(70), flat(80)); self.assertEqual((c["A"], how), (75, "average")) # lệch đúng 10: vẫn lấy trung bình
    def test_third_round_median(self):
        with self.assertRaises(ValueError): S.combine(flat(60), flat(71))
        for order in ((60, 90, 70), (90, 60, 70), (70, 90, 60), (90, 70, 60)):
            c, how = S.combine(*map(flat, order)); self.assertEqual((S.quality(c), how), (70, "median"), order)
    def test_penalty_once(self):
        p, i = S.penalty([{"code": "ads", "where": "P", "points": 4}, {"code": "ads", "where": "P", "points": 5}]); self.assertEqual((p, len(i)), (5, 1))
        self.assertEqual(S.penalty([{"code": "ads", "where": "P", "points": 4}, {"code": "ads", "where": "T", "points": 3}])[0], 0, "đã trừ trong tiêu chí T thì không trừ nữa")
        self.assertEqual(S.penalty([{"code": "title_mismatch", "where": "P", "points": 99}])[0], 10); self.assertEqual(S.penalty([{"code": k, "where": "P", "points": 99} for k in S.PENALTIES])[0], 20); self.assertEqual(S.penalty([{"code": "other", "where": "P", "points": 9}])[0], 0)
    def test_freshness(self): self.assertEqual(S.freshness("news", NOW, NOW), 100); self.assertAlmostEqual(S.freshness("news", NOW - timedelta(days=21), NOW), 50); self.assertGreater(S.freshness("timeless", NOW - timedelta(days=300), NOW), 85); self.assertAlmostEqual(S.freshness("news", NOW, NOW, True), 50); self.assertEqual(S.freshness("news", NOW + timedelta(days=1), NOW), 100)
    def test_match(self): self.assertEqual(S.match({}, CFG["interests"]), 40); self.assertEqual(S.match({"topics": ["agents", "coding", "models"], "companies": ["OpenAI"], "people": ["Sam Altman"]}, CFG["interests"]), 92)
    def test_agreement_is_not_truth(self):
        """Hai lượt chấm giống hệt nhau nhưng không có bằng chứng thì độ tin cậy vẫn thấp."""
        none = [{"verdict": "unclear", "cited": False}] * 4; e = S.evidence_score(1, none); self.assertLess(e, S.MIN_EVIDENCE); self.assertLess(S.confidence(1, none, 0, e), S.MIN_CONFIDENCE)
        good = [{"verdict": "supported", "cited": True}] * 4; self.assertEqual(S.evidence_score(1, good), 100); self.assertGreaterEqual(S.confidence(1, good, 20, 100), 85)
    def test_status(self):
        self.assertEqual(S.status(60, 70, False, False), "main"); self.assertEqual(S.status(59.9, 95, False, False), "low"); self.assertEqual(S.status(80, 69.9, False, False), "wait"); self.assertEqual(S.status(99, 99, True, False), "out"); self.assertEqual(S.status(99, 99, False, True), "prelim")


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
    def test_quote_must_be_real(self):
        d = doc("X", "Model alpha released", "https://x", "The company said that alpha has 2 trillion parameters in total."); self.assertTrue(quoted("alpha has 2 trillion parameters", d)); self.assertFalse(quoted("alpha has 3 trillion parameters", d)); self.assertFalse(quoted("alpha has", d))
        c = [{"claim": "c", "t": 1, "type": t, "cited": False, "weight": 5} for t in ("fact", "demo", "opinion", "fact")]; r = [{"n": 1, "verdict": "supported", "material": False, "doc": 1, "quote": "bịa ra hoàn toàn không có thật", "note": ""}, {"n": 4, "verdict": "contradicted", "material": True, "doc": 1, "quote": "alpha has 2 trillion parameters", "note": "sai"}]
        o = settle(c, [{**d, "n": 1}], r); self.assertEqual([x["verdict"] for x in o], ["unclear", "shown", "firsthand", "contradicted"]); self.assertEqual([x["material"] for x in o], [False, False, False, True]); self.assertIsNone(o[0]["source"])
    def test_blind_dossier(self):
        v = {"title": "Sam Altman at Big Channel", "channel": "Big Channel", "seconds": 600, "published": "2026-12-01T00:00:00Z"}; d = {"format": "interview", "ads": 0, "coverage": 1, "people": ["Sam Altman"], "points": [{"t": 1, "text": "sam altman says hello"}]}
        self.assertIn("Big Channel", dossier_text(v, d, [])); t = dossier_text(v, d, [], blind=True); self.assertNotIn("altman", t.lower()); self.assertNotIn("big channel", t.lower())
    def test_etag_and_quota(self):
        w = World([]); s = Store(":memory:"); n = []
        def hook(url, p, body, h): n.append(h.get("If-None-Match")); return (304, {}, "") if h.get("If-None-Match") else (200, {}, json.dumps({"etag": "E1", "items": [{"contentDetails": {"videoId": "v", "videoPublishedAt": "2026"}}]}))
        w.hook = hook; y = YouTube(w, s, "K", "d", budget=3); self.assertEqual(y.uploads("UCx", NOW), [("v", "2026")]); self.assertEqual(y.uploads("UCx", NOW), [("v", "2026")]); self.assertEqual(n, [None, "E1"]); y.uploads("UCx", NOW)
        with self.assertRaises(NoQuota): y.uploads("UCx", NOW)
        self.assertTrue(all("key" not in p for _, p, _, _ in w.log), "khoá không nằm trong địa chỉ")
    def test_gemini_limits(self):
        w = World([]); s = Store(":memory:"); state = {"n": 0}
        def hook(url, p, body, h):
            if url.endswith("/models"): return None
            state["n"] += 1; return Refused(429, '{"retryDelay": "7s"}') if state["n"] == 1 else Refused(429, "GenerateRequestsPerDayPerProjectPerModel") if "3.8" in url else (200, {}, json.dumps({"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}))
        w.hook = hook; g = Gemini(w, s, "K", "d", calls=9, log=lambda x: None); sch = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}; d, m = g.ask("judge", "x", sch, NOW); self.assertEqual((d, m), ({"ok": True}, "gemini-3.5-flash")); self.assertIn(8.0, w.naps)
        self.assertNotIn("gemini-3.8-flash", g.pick("judge", NOW), "nhớ mô hình đã hết lượt trong ngày"); g.made = 9
        with self.assertRaises(NoBudget): g.ask("judge", "x", sch, NOW)
        self.assertFalse(Gemini(w, s, "K", "d", video_run=600).room(601))
    def test_accents(self):
        self.assertFalse(accented({"a": ["Bai giang giai thich ro cach mo hinh hoc va nhung diem yeu cua no trong thuc te"]})); self.assertTrue(accented({"a": "Bài giảng giải thích rõ cách mô hình học và những điểm yếu của nó trong thực tế"})); self.assertTrue(accented({"a": "GPT", "n": 3}))
        self.assertTrue(accented({"quote": "We confirm that this claim is right in every detail and nothing else is known about it", "note": "có nguồn xác nhận"}))
        self.assertTrue(accented({"a": "Claude Code agent dùng tool search và context engineering để giảm token, benchmark tăng từ 60 lên 80 phần trăm"}))
    def test_bad_answer_is_asked_again(self):
        w = World([]); a = iter(["không phải json", '{"ok": 3}', '{"ok": true}']); w.hook = lambda url, p, b, h: None if url.endswith("/models") else (200, {}, json.dumps({"candidates": [{"content": {"parts": [{"text": next(a)}]}}]}))
        self.assertEqual(Gemini(w, Store(":memory:"), "K", "d", log=lambda x: None).ask("judge", "x", {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}, NOW)[0], {"ok": True})


class Interviews(unittest.TestCase):
    """Phỏng vấn người nổi tiếng về AI phải được tìm đều, đọc đủ phần, và chấm công bằng: tên tuổi không cộng điểm."""
    PEOPLE = {**CFG, "interests": {**CFG["interests"], "people": ["Sam Altman", "Demis Hassabis"]}, "people": ["Bill Gates", "Fei-Fei Li", "Yoshua Bengio"], "shares": {"interview": .4}}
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
    def test_read_first_until_share_is_met(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = {**self.PEOPLE, "limits": {**CFG["limits"], "video_minutes_per_run": 60}}; w = World([vid(n, f"Talk number {n} on AI agents", seconds=3000) for n in range(1, 7)] + [vid(9, "Demis Hassabis on AI and science", seconds=3000, format="interview", guests=["Demis Hassabis"]), vid(8, "Fei-Fei Li on AI and vision", seconds=3000, format="interview", guests=["Fei-Fei Li"])]); seen = []
            for h in range(5):
                n = len(w.log); update(d, cfg, w, KEYS, NOW + timedelta(hours=h), lambda s: None)
                for u, _, b, _ in w.log[n:]:
                    if b and "fileData" in json.dumps(b): i = b["contents"][0]["parts"][0]["fileData"]["fileUri"][-3:]; seen.append(i) if i not in seen else None
            self.assertEqual(len({"008", "009"} & set(seen[:2])), 1, f"hai video đầu: một phỏng vấn, một video khác: {seen}"); self.assertTrue({"008", "009"} <= set(seen[:5]), seen)
            b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8")); self.assertEqual({v["id"][-1] for v in b["videos"] if v["id"] in b["boards"]["interviews"]}, {"8", "9"}); v = next(v for v in b["videos"] if v["id"].endswith("9")); self.assertEqual(v["tags"]["guests"], ["Demis Hassabis"]); self.assertEqual(v["tags"]["people"][0], "Demis Hassabis")
            others = {v["score"] for v in b["videos"]}; self.assertLess(max(others) - min(others), 8.1, "cùng chất lượng thì có khách nổi tiếng cũng không cao hơn, ngoài phần M hợp người dùng")
    def test_insider(self):
        """Lời người trong cuộc đáng tin hơn câu không nguồn, kém hơn điều đã có nguồn độc lập; toàn lời tự kể thì vẫn chưa đủ để vào bảng chính."""
        c = lambda *v: [{"verdict": x, "cited": False} for x in v]; W = S.WORTH; self.assertTrue(W["unclear"] < W["insider"] < W["firsthand"] < W["supported"])
        self.assertLess(S.evidence_score(1, c(*["insider"] * 6)), S.MIN_EVIDENCE); e = S.evidence_score(1, c("insider", "insider", "firsthand", "firsthand", "firsthand", "supported")); self.assertGreaterEqual(e, S.MIN_EVIDENCE); self.assertGreaterEqual(S.confidence(1, c("insider", "insider", "firsthand", "firsthand", "firsthand", "supported"), 4, e), S.MIN_CONFIDENCE)
        x = settle([{"claim": "We train on 100,000 chips", "t": 1, "type": "insider", "cited": False, "weight": 4}], [], []); self.assertEqual((x[0]["verdict"], x[0]["source"]), ("insider", None))
    def test_blind_hides_the_guest(self):
        v = {"title": "Sam Altman on AGI", "channel": "Kênh A", "seconds": 600, "published": "2026-12-01"}; d = {"format": "interview", "ads": 0, "coverage": 1, "people": ["Sam Altman", "Fei-Fei Li"], "points": [{"t": 1, "text": "Altman says chips are short, and Li agrees; the limit is Linux"}]}; t = dossier_text(v, d, [], blind=True)
        for n in ("Altman", "Sam", "Fei-Fei", " Li "): self.assertNotIn(n, t)
        self.assertIn("limit is Linux", t); self.assertIn("Sam Altman", dossier_text(v, d, []))
    def test_length(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(1, "Five hour AI interview", seconds=5 * 3600, guests=["Bill Gates"], format="interview"), vid(2, "Seven hour AI stream", seconds=7 * 3600)]); update(d, {**self.PEOPLE, "max_seconds": 21600}, w, KEYS, NOW, lambda s: None); s = Store(os.path.join(d, "kho.db")); self.assertEqual((s.video("vid00000001")["state"], s.video("vid00000002")["why"]), ("done", "quá dài")); s.close()


class Howto(unittest.TestCase):
    """Hướng dẫn sử dụng, mẹo, skill, repo về AI."""
    CFG = {**CFG, "howto": ["claude code tips", "mcp tutorial", "hướng dẫn chatgpt"], "shares": {"interview": .35, "howto": .35}, "min_seconds": 60}
    def test_search_turns(self):
        from top100.youtube import find
        with tempfile.TemporaryDirectory() as d:
            s = Store(os.path.join(d, "k.db")); w = World([vid(1, channel="Kênh lạ")])
            for t in range(100, 118): find(YouTube(w, s, "k", "d", 9000, 60), self.CFG, NOW + timedelta(hours=t), t, lambda x: None)
            asked = [p for u, p, *_ in w.log if u.endswith("/search") and "interview AI" not in p["q"]]; q = [p["q"] for p in asked]; s.close()
            self.assertEqual(set(q), set(self.CFG["howto"]) | set(self.CFG["queries"])); self.assertEqual(sum(x in self.CFG["howto"] for x in q), len(q) // 2, "một nửa số lần tìm dành cho hướng dẫn")
            self.assertEqual({p["relevanceLanguage"] for p in asked if p["q"] == "hướng dẫn chatgpt"}, {"vi"}); self.assertEqual({p["relevanceLanguage"] for p in asked if p["q"] != "hướng dẫn chatgpt"}, {"en"}); self.assertTrue(all("publishedAfter" in p for p in asked if p["q"] in self.CFG["howto"]), "hướng dẫn quá cũ thì không tìm")
    def test_real_repos_only(self):
        w = World([vid(1, "Best AI agent repos", format="repo", descr="Links: https://github.com/good/tool.git, https://github.com/features/copilot and github.com/fake/thing.", repos=["good/tool", "owner/real", "not a repo", "../../etc/passwd"]), vid(2)]); w.readmes = {"good/tool": "# Good tool\n[![badge](https://x/y.png)](https://b/c) ![logo](https://x/y.png)\n<!-- note\nhidden -->A tool that runs agents.", "owner/real": "Real project [site](https://a.b)"}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(update(d, self.CFG, w, KEYS, NOW, lambda s: None), "ok"); v = json.load(open(os.path.join(d, "video/vid00000001.json"), encoding="utf8")); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8"))
            self.assertEqual([(r["name"], r["url"]) for r in v["repos"]], [("good/tool", "https://github.com/good/tool"), ("owner/real", "https://github.com/owner/real")]); self.assertIn("A tool that runs agents.", v["repos"][0]["about"]); self.assertEqual(v["repos"][0]["about"], "Good tool A tool that runs agents."); self.assertNotIn("fake/thing", json.dumps(v["repos"]))
            asked = [u for u, *_ in w.log if "githubusercontent" in u]; self.assertFalse([u for u in asked if "features" in u or ".." in u or "passwd" in u]); self.assertTrue(any("fake/thing" in u for u in asked)); self.assertEqual(b["boards"]["howto"], ["vid00000001"])
            self.assertTrue(all("BI_MAT" not in json.dumps(h) for u, _, _, h in w.log if "githubusercontent" in u), "khoá không gửi cho GitHub")
            # README là một nguồn đối chiếu, số thứ tự nối tiếp các nguồn khác
            t = next(json.dumps(x, ensure_ascii=False) for _, _, x, _ in w.log if x and "results" in json.dumps(x["generationConfig"]) and "good/tool" in json.dumps(x)); self.assertIn("A tool that runs agents", t)
    def test_github_down(self):
        w = World([vid(1, format="repo", repos=["good/tool"])]); w.down.add("github")
        with tempfile.TemporaryDirectory() as d: self.assertEqual(update(d, self.CFG, w, KEYS, NOW, lambda s: None), "ok"); self.assertEqual(json.load(open(os.path.join(d, "video/vid00000001.json"), encoding="utf8"))["repos"], [], "không hỏi được thì không nói là có")
    def test_every_group_gets_its_part(self):
        """Đủ cả ba nhóm thì thời gian đọc chia gần đúng 35, 35, 30 phần trăm, dù nhóm nào được đoán điểm cao hơn."""
        vs = [vid(n, f"Lecture number {n:02d} on AI models", seconds=1200) for n in range(1, 21)] + [vid(n, f"Interview number {n:02d} on AI", seconds=1200, format="interview", guests=["Bill Gates"]) for n in range(21, 41)] + [vid(n, f"Tips number {n:02d} for AI tools", seconds=1200, format="tips", u=20) for n in range(41, 61)]
        with tempfile.TemporaryDirectory() as d:
            w = World(vs); cfg = {**self.CFG, "limits": {**CFG["limits"], "video_minutes_per_run": 80}}
            for h in range(5): update(d, cfg, w, KEYS, NOW + timedelta(hours=h), lambda s: None)
            n = [int(i) for i in {b["contents"][0]["parts"][0]["fileData"]["fileUri"][-3:] for u, _, b, _ in w.log if b and "fileData" in json.dumps(b)}]; k = [sum(a <= x <= a + 19 for x in n) for a in (1, 21, 41)]
            self.assertGreaterEqual(len(n), 15); [self.assertAlmostEqual(x / len(n), p, delta=.12, msg=str(k)) for x, p in zip(k, (.3, .35, .35))]
    def test_empty_groups_do_not_block(self):
        w = World([vid(n) for n in range(1, 6)])
        with tempfile.TemporaryDirectory() as d: update(d, self.CFG, w, KEYS, NOW, lambda s: None); self.assertEqual(len(json.load(open(os.path.join(d, "bang.json"), encoding="utf8"))["videos"]), 5)
    def test_practical_use_counts_for_order_only(self):
        from top100.judge import useful
        self.assertEqual(useful({"format": "tips", "i": 20, "u": 80}), 80); self.assertEqual(useful({"format": "news", "i": 20, "u": 80}), 20); self.assertEqual(useful({"format": "tips", "i": 60}), 60)
    def test_short_tips(self):
        w = World([vid(1, "Ten AI tips in 90 seconds", seconds=90, format="tips"), vid(2, seconds=40)])
        with tempfile.TemporaryDirectory() as d: update(d, self.CFG, w, KEYS, NOW, lambda s: None); self.assertEqual(json.load(open(os.path.join(d, "bang.json"), encoding="utf8"))["boards"]["howto"], ["vid00000001"])


class Budget(unittest.TestCase):
    def test_every_hour_has_something_to_read(self):
        """Đi hết một ngày với đúng mức trong cau_hinh.json: giờ nào cũng còn phút để đọc, và cả ngày dùng gần hết mà không vượt."""
        lim = json.load(open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "cau_hinh.json"), encoding="utf8"))["limits"]; start = NOW.replace(day=30, hour=8) # nửa đêm giờ Thái Bình Dương
        for run, day, least in ((lim["video_minutes_per_run"] * 60, lim["video_minutes_per_day"] * 60, 600), (lim["ai_calls_per_run"], lim["ai_calls_per_day"], 8)):
            used, got = 0, []
            for h in range(24): x = min(portion(run, day, used, start + timedelta(hours=h), least), day - used); used += x; got.append(x)
            self.assertTrue(all(x > 0 for x in got), got); self.assertGreater(used, .9 * day); self.assertLessEqual(used, day); self.assertLessEqual(max(got), run)
        self.assertEqual(portion(100, 1000, 1000, NOW, 5), 5); self.assertEqual(portion(100, 100000, 0, NOW, 5), 100)


class Manuals(unittest.TestCase):
    """Tài liệu chính thức của các hãng làm nguồn đối chiếu."""
    INDEX = "# Docs\n- [Create custom subagents](https://docs.x.com/en/sub.md): Isolated helpers for one task\n- [Billing](https://docs.x.com/en/billing.md): Prices\n- [Agent skills](https://docs.x.com/en/skills.md): Folders with instructions\n- [Elsewhere subagents](https://evil.example/sub.md): subagents subagents\n" + "".join(f"- [Topic{n} page](https://docs.x.com/en/p{n}.md): about topic{n}\n" for n in range(30))
    PAGE = "---\nname: x\n---\n# Create custom subagents\n\nIntro line that says nothing special about anything here.\n\nEach subagent runs in its own [context window](https://docs.x.com/c.md) and returns only a summary to the main agent.\n\n```\ncode subagent context window code code code code code\n```\n\n" + "Filler paragraph about colours and themes of the terminal window.\n\n" * 20
    def facts(self, d, robots="User-agent: *\nAllow: /", site=None, manuals=None):
        w = World([]); logs = []; site = site or {}
        def hook(u, p, b, h):
            if u.endswith("/robots.txt"):
                if isinstance(robots, Exception): raise robots
                return 200, {}, robots
            if u in site: return 200, {}, site[u]
            if u.endswith("llms.txt"): return 200, {}, self.INDEX
            if u.endswith("/en/sub.md"): return 200, {}, self.PAGE
            if "docs.x.com" in u: raise Refused(404, "no")
        w.hook = hook; s = Store(os.path.join(d, "kho.db")); return Facts(w, s, {}, NOW, logs.append, manuals or {"X Docs": "https://docs.x.com/llms.txt"}), w, logs
    Q = ("subagents isolated context window", "Subagents run in their own context window and return a summary to the main agent.")
    def test_finds_the_right_page_and_passage(self):
        with tempfile.TemporaryDirectory() as d:
            f, w, logs = self.facts(d); r = f.manual(*self.Q); self.assertEqual([x["url"] for x in r], ["https://docs.x.com/en/sub"]); self.assertEqual(r[0]["source"], "X Docs"); self.assertIn("runs in its own context window and returns only a summary", r[0]["text"]); self.assertNotIn("code code", r[0]["text"]); self.assertLess(len(r[0]["text"]), 1300)
            self.assertTrue(quoted("runs in its own context window and returns only a summary", r[0])); self.assertFalse(any("evil" in u for u, *_ in w.log), "liên kết sang máy chủ khác không được theo"); n = len(w.log); f.manual(*self.Q); self.assertEqual(len(w.log), n, "đã có trong kho thì không tải lại")
            c = f.collect([{"claim": self.Q[1], "query": self.Q[0], "type": "fact"}]); self.assertEqual(c[0]["url"], "https://docs.x.com/en/sub"); self.assertEqual(f.manual("banana cake", "Bananas are yellow."), [])
    def test_robots(self):
        for bad in ("User-agent: *\nDisallow: /", Refused(403, "no"), Lost("mất mạng")):
            with tempfile.TemporaryDirectory() as d: f, w, logs = self.facts(d, bad); self.assertEqual(f.manual(*self.Q), []); self.assertEqual({u for u, *_ in w.log}, {"https://docs.x.com/robots.txt"}); self.assertEqual(len(logs), 1)
        with tempfile.TemporaryDirectory() as d: f, w, _ = self.facts(d, "User-agent: *\nDisallow: /en/"); self.assertEqual(f.manual(*self.Q), []); self.assertFalse(any("/en/" in u for u, *_ in w.log))
        with tempfile.TemporaryDirectory() as d: f, _, _ = self.facts(d, Refused(404, "no")); self.assertEqual(len(f.manual(*self.Q)), 1)
    def test_sitemap_and_html(self):
        with tempfile.TemporaryDirectory() as d:
            u = "https://www.y.com/news/agents-write-to-agents"; f, _, _ = self.facts(d, manuals={"Y": "https://www.y.com/sitemap.xml"}, site={"https://www.y.com/sitemap.xml": f"<urlset><url><loc>{u}</loc></url><url><loc>https://www.y.com</loc></url>" + "".join(f"<url><loc>https://www.y.com/news/other-{n}</loc></url>" for n in range(9)) + "</urlset>", u: "<html><head><script>var agents='x'</script></head><body><nav>menu agents</nav><p>By October, 88 percent of the messages were one agent writing to another agent.</p></body></html>"})
            r = f.manual("agents write to agents", "88 percent of messages are agents writing to agents"); self.assertEqual(r[0]["url"], u); self.assertIn("88 percent of the messages", r[0]["text"]); self.assertNotIn("var agents", r[0]["text"]); self.assertNotIn("menu", r[0]["text"])
    def test_wikipedia_relaxes_and_429_is_retried_once(self):
        with tempfile.TemporaryDirectory() as d:
            f, w, logs = self.facts(d); seen = []
            def hook(u, p, b, h):
                if "wikipedia" in u: seen.append(p["gsrsearch"]); return 200, {}, json.dumps({"query": {"pages": {"1": {"title": "Agent", "fullurl": "https://en.wikipedia.org/wiki/Agent", "extract": "An agent"}}}} if " OR " in p["gsrsearch"] else {})
                if "gdelt" in u: seen.append("g"); raise Refused(429, "slow down")
            w.hook = hook; self.assertEqual(f.wikipedia("software agent context window")[0]["title"], "Agent"); self.assertEqual(seen, ["software agent context window", "software OR agent OR context OR window"]); seen.clear(); f.gdelt("x1 agent"); f.gdelt("y1 agent"); self.assertEqual(seen, ["g", "g"], "thử lại đúng một lần rồi nghỉ hết lượt này")


class Quotes(unittest.TestCase):
    def test_only_the_real_words_count(self):
        d = doc("X", "Skills", "https://x", "A subagent runs in its own context window and returns only its final summary to the parent agent. Prices start at 5 dollars."); q = lambda s: quoted(s, d)
        self.assertEqual(q("Runs in its own context window"), "Runs in its own context window"); self.assertEqual(q("Each subagent runs in its own context window and returns only its final summary"), "subagent runs in its own context window and returns only its final summary")
        for bad in ("", "own context", "Prices start at 6 dollars", "A subagent shares the context window of the parent agent and costs less than expected", "Prices start at 5", "gent runs in its own context window"): self.assertEqual(q(bad), "" if bad != "Prices start at 5" else bad, bad)


POP = {"weight": .1, "views": .5, "comments": .25, "live": .25}
FAST = {**CFG, "popularity": POP, "quick": {"clips": 2, "seconds": 45, "batch": 5, "per_run": 100, "per_hour": 10, "minutes_per_day": 160}, "live": ["AI"]}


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
            w = World([vid(1, views=2_000_000, comments=9000), vid(2, views=50, comments=0), vid(3)]); self.assertEqual(update(d, {**FAST, "quick": None}, w, KEYS, NOW, lambda s: None), "ok"); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8")); v = {x["id"][-1]: x for x in b["videos"]}
            self.assertEqual([x["id"][-1] for x in b["videos"]], ["1", "3", "2"]); self.assertEqual({k: v["1"]["stats"][k] for k in ("views", "comments", "live")}, {"views": 2_000_000, "comments": 9000, "live": None}); self.assertIsNone(v["3"]["h"]); self.assertEqual(b["formula"], {"q": .7, "f": .1, "m": .1, "h": .1})
            for x in v.values(): h = x["q"] if x["h"] is None else x["h"]; self.assertAlmostEqual(x["score"], .7 * x["q"] + .1 * x["f"] + .1 * x["m"] + .1 * h - x["penalty"], 1)
            self.assertEqual(v["1"]["q"], v["2"]["q"], "chất lượng không đổi theo lượt xem"); w.videos["vid00000002"]["views"] = 900_000; update(d, {**FAST, "quick": None}, w, KEYS, NOW + timedelta(hours=1), lambda s: None); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8")); self.assertEqual({x["id"][-1]: x for x in b["videos"]}["2"]["stats"]["views"], 900_000, "mỗi giờ lấy lại số mới")
    def test_live_is_measured_while_on_air_then_judged(self):
        with tempfile.TemporaryDirectory() as d:
            c = {**FAST, "quick": None}; w = World([vid(1, live="live", seconds=0, watching=4000, views=100), vid(2, live="live", seconds=0, watching=9, age=0)]); go = lambda h: update(d, c, w, KEYS, NOW + timedelta(hours=h), lambda s: None); st = lambda: Store(os.path.join(d, "kho.db"))
            go(0); s = st(); self.assertEqual((s.video("vid00000001")["state"], s.stats()["vid00000001"]["live"]), ("live", 4000)); s.close(); w.videos["vid00000001"]["watching"] = 7000; go(1); w.videos["vid00000001"]["watching"] = 3000; go(2); s = st(); self.assertEqual(s.stats()["vid00000001"]["live"], 7000, "giữ mức cao nhất"); s.close()
            w.videos["vid00000001"].update(live="none", watching=None, seconds=900, views=60_000); go(3); b = json.load(open(os.path.join(d, "bang.json"), encoding="utf8")); self.assertEqual([(x["id"], x["stats"]["live"], x["stats"]["views"]) for x in b["videos"]], [("vid00000001", 7000, 60_000)]); go(80); s = st(); self.assertEqual(s.video("vid00000002")["state"], "skip", "phát liên tục nhiều ngày thì thôi"); s.close()


class Quick(unittest.TestCase):
    """Chấm nhanh: 100 video có điểm trong vài phút."""
    def go(self, d, w, hours=0, cfg=FAST, lines=None): return update(d, cfg, w, KEYS, NOW + timedelta(hours=hours), (lines if lines is not None else []).append)
    def board(self, d): return json.load(open(os.path.join(d, "bang.json"), encoding="utf8"))
    def test_hundred_in_minutes(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n, glance=40 + n % 50, seconds=1800, views=1000 * n) for n in range(1, 401)]); lines = []; self.assertEqual(self.go(d, w, lines=lines), "ok"); b = self.board(d); g = b["guess"]; q = [x for x in g if x["quick"]]
            self.assertEqual((len(q), b["counts"]["quick"], len(b["videos"])), (100, 100, 0), "điểm nhanh không đưa video vào bảng chính"); self.assertEqual([x["score"] for x in q], sorted((x["score"] for x in q), reverse=True)); self.assertTrue(all(x["tier"] in "SABCDF" and x["watched"] == 90 and x["stats"]["views"] for x in q))
            self.assertLessEqual(w.clips, 10, "mỗi câu tối đa mười đoạn video"); self.assertLessEqual(w.t, 300, "cả lượt dưới năm phút tính theo hạn mức mỗi phút"); self.assertTrue(any("Chấm nhanh 100 trong 100" in x for x in lines), lines)
            self.go(d, w, 1); b = self.board(d); self.assertGreater(len(b["videos"]) + len(b["wait"]), 8, "lượt sau đọc kỹ như thường"); s = Store(os.path.join(d, "kho.db")); self.assertEqual(len(s.quicks()), 110, "sau đó mỗi giờ chỉ chấm nhanh thêm mười video"); s.close(); self.assertTrue(all(v["id"] not in {x["id"] for x in b["guess"]} for v in b["videos"]))
    def test_every_quick_score_has_counts_and_is_listed(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n, glance=60, seconds=9000 if n % 3 else 700, views=5000 * n, comments=n) for n in range(1, 301)]); self.go(d, w); s = Store(os.path.join(d, "kho.db")); s.do("delete from stats"); s.do("delete from quick where video > 'vid00000100'"); s.do("update videos set priority = 1 where id in (select video from quick)"); q = len(s.quicks()); s.close()
            lines = []; c = {**FAST, "quick": {**FAST["quick"], "per_hour": 100, "minutes_per_day": 999}, "limits": {**FAST["limits"], "ai_calls_per_run": 0}}; self.go(d, w, 1, c, lines); g = [x for x in self.board(d)["guess"] if x["quick"]]; self.assertGreater(q, 0); s = Store(os.path.join(d, "kho.db")); self.assertEqual(len(g), min(len(s.quicks()), 100), lines); s.close(); self.assertTrue(all(x["stats"] for x in g), "điểm nhanh nào cũng phải có số lượt xem trước khi tính")
    def test_quick_scores_lean_towards_the_checked_ones(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n, glance=85, score=65, seconds=600) for n in range(1, 31)]); self.go(d, w); a = {x["id"]: x["score"] for x in self.board(d)["guess"]}; lines = []; c = {**FAST, "limits": {**FAST["limits"], "ai_calls_per_run": 60}}
            self.go(d, w, 1, c, lines); s = Store(os.path.join(d, "kho.db")); n = len(s.results()); s.close(); self.assertGreaterEqual(n, 8); lines = []; self.go(d, w, 2, {**c, "limits": {**c["limits"], "ai_calls_per_run": 0}}, lines); g = {x["id"]: x["score"] for x in self.board(d)["guess"]}; i = next(iter(g)); self.assertTrue(any("lệch trung vị -20" in x for x in lines), lines); self.assertAlmostEqual(a[i] - g[i], 16, 0, "chấm kỹ thấp hơn 20 điểm chất lượng thì điểm nhanh hạ theo 0,8 lần khi video chưa có số lượt xem")
    def test_clips_refused_then_text_only(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n) for n in range(1, 13)]); w.hook = lambda u, p, b, h: Refused(400, "cannot open video") if b and "clip 1" in json.dumps(b) else Lost("treo") if b and "fileData" in json.dumps(b) else None; self.go(d, w); g = self.board(d)["guess"]; self.assertEqual(sum(x["quick"] for x in g), 12); self.assertTrue(all(x["watched"] == 0 for x in g), "chưa xem đoạn nào thì phải nói là chưa xem")
    def test_minutes_a_day(self):
        with tempfile.TemporaryDirectory() as d:
            c = {**FAST, "quick": {**FAST["quick"], "minutes_per_day": 15}}; w = World([vid(n, seconds=1800) for n in range(1, 31)]); self.go(d, w, cfg=c); s = Store(os.path.join(d, "kho.db")); self.assertEqual(sorted(x["seconds"] for x in s.quicks().values()), [0] * 20 + [90] * 10); self.assertEqual(s.used("2026-12-31", "luot"), 900); s.close()
    def test_many_spreads_over_models_and_survives_overload(self):
        with tempfile.TemporaryDirectory() as d:
            form = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}; ok = lambda b: (200, {}, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps({"x": b["contents"][0]["parts"][-1]["text"]})}]}}]})); s = Store(os.path.join(d, "kho.db"))
            w = World([]); used = []; w.hook = lambda u, p, b, h: (used.append(u.split("/")[-1].split(":")[0]), ok(b))[1] if b else None; g = Gemini(w, s, "k", "2026-12-31", log=lambda x: None); g.models = {"read": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash"]}; r = g.many([(f"câu {n}", form, []) for n in range(20)], NOW); self.assertEqual([x["x"] for x, _ in r], [f"câu {n}" for n in range(20)]); self.assertEqual(len(set(used)), 2); self.assertTrue(all("lite" in m for m in used)); self.assertLess(w.t, 20 * 4.5 * .6)
            w.t += 100; w.hook = lambda u, p, b, h: Refused(503, "busy") if "3.5-flash-lite:" in u else ok(b) if b else None; r = g.many([(f"câu {n}", form, []) for n in range(6)], NOW); self.assertTrue(all(x for x, _ in r)); state = {"n": 0}
            def busy(u, p, b, h):
                if b: state["n"] += 1; return Refused(503, "busy") if state["n"] <= 2 else ok(b)
            w.t += 1000; w.hook = busy; r = g.many([("câu", form, [])] * 3, NOW); self.assertTrue(all(x for x, _ in r), "cả hai cùng quá tải thì nghỉ rồi hỏi lại"); w.hook = lambda u, p, b, h: Refused(400, "bad") if b else None; self.assertEqual([x for x, _ in g.many([("câu", form, [])], NOW)], [None]); s.close()


class SlowModels(unittest.TestCase):
    """Những gì đã gặp ở lượt chạy thật đầu tiên: mô hình chính treo, lần đọc bỏ trống phần cần kiểm chứng, hàng nghìn video dồn lại."""
    def go(self, d, w, hours=0, lines=None): return update(d, CFG, w, KEYS, NOW + timedelta(hours=hours), (lines if lines is not None else []).append)
    def board(self, d): return json.load(open(os.path.join(d, "bang.json"), encoding="utf8"))
    def test_hanging_model_is_replaced(self):
        for bad in (Lost("TimeoutError: The read operation timed out"), Refused(503, "The model is overloaded")):
            with tempfile.TemporaryDirectory() as d:
                w = World([vid(1), vid(2)]); lines = []; w.hook = lambda u, p, b, h: bad if "gemini-3.8-flash:" in u else None; self.assertEqual(self.go(d, w, lines=lines), "ok"); self.assertEqual(len(self.board(d)["videos"]), 2)
                n = sum("gemini-3.8-flash:" in u for u, *_ in w.log); self.assertTrue(n == 1 if isinstance(bad, Lost) else n <= 1 + w.t // 150, "treo thì cả lượt không gọi lại, quá tải thì nghỉ vài phút"); self.assertTrue(any("chuyển sang mô hình khác" in x for x in lines)); st = json.load(open(os.path.join(d, "trang-thai.json"), encoding="utf8")); self.assertFalse(st.get("why"), st)
                w.hook = None; w.videos.update([vid(3)]); self.go(d, w, 1); self.assertGreater(sum("gemini-3.8-flash:" in u for u, *_ in w.log), n, "giờ sau thử lại mô hình tốt")
    def test_light_scores_are_redone_by_a_better_model(self):
        with tempfile.TemporaryDirectory() as d:
            busy = lambda u, p, b, h: Refused(503, "overloaded") if "-flash:" in u else None; w = World([vid(1, score=60)]); w.hook = busy; self.go(d, w); s = Store(os.path.join(d, "kho.db")); r = s.result("vid00000001"); self.assertTrue(r["check"]["light"]); self.assertTrue(all("lite" in x["model"] for x in r["check"]["rounds"])); s.close()
            self.go(d, w, 1); s = Store(os.path.join(d, "kho.db")); self.assertTrue(s.result("vid00000001")["check"]["light"], "vẫn quá tải thì để đó"); s.close()
            w.hook = None; w.videos["vid00000001"]["score"] = 80; lines = []; self.go(d, w, 2, lines); s = Store(os.path.join(d, "kho.db")); r = s.result("vid00000001"); s.close(); self.assertFalse(r["check"]["light"]); self.assertEqual(r["q"], 80); self.assertEqual(self.board(d)["videos"][0]["id"], "vid00000001"); self.assertTrue(any("mô hình tốt hơn" in x for x in lines)); n = len(w.log); self.go(d, w, 3); self.assertFalse(any("criteria" in json.dumps(b["generationConfig"]) for _, _, b, _ in w.log[n:] if b), "chấm lại xong thì thôi")
    def test_one_bad_video_does_not_stop_the_rest(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n) for n in range(1, 5)]); w.hook = lambda u, p, b, h: Refused(400, "API key problem") if b and "vid00000002" in json.dumps(b) and "fileData" in json.dumps(b) else None; self.go(d, w); self.assertEqual({v["id"][-1] for v in self.board(d)["videos"]}, {"1", "3", "4"})
    def test_everything_down(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n) for n in range(1, 6)]); w.hook = lambda u, p, b, h: Lost("treo") if "generateContent" in u else None; self.assertIn(self.go(d, w), ("ok", "failed")); self.assertLess(sum("generateContent" in u for u, *_ in w.log), 6, "mọi mô hình đều treo thì thôi, không gọi mãi")
    def test_empty_notes_are_read_again(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(1)]); w.hook = lambda u, p, b, h: Lost("treo") if b and "criteria" in json.dumps(b.get("generationConfig")) else None; self.go(d, w); s = Store(os.path.join(d, "kho.db")); self.assertEqual(s.video("vid00000001")["state"], "read")
            p = json.loads(s.q("select json from parts")[0]["json"]); s.do("update parts set json = ?", json.dumps({**p, "claims": []})); s.close(); w.hook = None; n = sum("fileData" in json.dumps(b) for _, _, b, _ in w.log if b); self.go(d, w, 1); self.assertEqual(sum("fileData" in json.dumps(b) for _, _, b, _ in w.log if b), n + 1); self.assertEqual(len(self.board(d)["videos"]), 1)
    def test_longer_parts_need_fuller_notes(self):
        from top100.judge import read_form
        n = [(read_form(s)["properties"]["points"]["minItems"], read_form(s)["properties"]["claims"]["minItems"]) for s in (90, 300, 800, 2400)]; self.assertEqual(n, [(2, 1), (4, 3), (8, 4), (12, 5)])
        with tempfile.TemporaryDirectory() as d: w = World([vid(1, seconds=800)]); self.go(d, w); b = next(b for _, _, b, _ in w.log if b and "fileData" in json.dumps(b)); self.assertEqual(b["generationConfig"]["responseJsonSchema"]["properties"]["points"]["minItems"], 8)
    def test_backlog(self):
        with tempfile.TemporaryDirectory() as d:
            w = World([vid(n) for n in range(1, 251)]); f = lambda: sum("videos" in b["generationConfig"]["responseJsonSchema"]["properties"] for _, _, b, _ in w.log if b); self.go(d, w); self.assertEqual(f(), 9, "250 video, mỗi câu 30 video, hỏi hết trong một lượt"); w.videos.update([vid(n) for n in range(300, 500)]); self.go(d, w, 1); self.assertEqual(f(), 9 + CFG["triage_batches"])
    def test_teasers_wait(self):
        with tempfile.TemporaryDirectory() as d:
            c = {**CFG, "min_seconds": 60}; w = World([vid(1, seconds=90), vid(2, seconds=600), vid(3, seconds=90, format="tips")]); w.hook = lambda u, p, b, h: Lost("treo") if b and "fileData" in json.dumps(b) else None; update(d, c, w, KEYS, NOW, lambda s: None); s = Store(os.path.join(d, "kho.db")); p = [s.video(f"vid0000000{n}")["priority"] for n in (1, 2, 3)]; s.close(); self.assertAlmostEqual(p[1] - p[0], 15 - .15 * 8.5, 1); self.assertAlmostEqual(p[2] - p[1], .15 * 8.5, 1, "cùng mức đáng đọc thì video ngắn được đọc trước")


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
        self.assertEqual((b["updated"], b["next"]), (NOW.isoformat(), (NOW + timedelta(hours=1)).isoformat())); self.assertEqual(b["tz"], "Asia/Ho_Chi_Minh"); d = self.read("video/vid00000006.json"); self.assertEqual(set(d["criteria"]), set("AKINUETO")); self.assertTrue(d["claims"][0]["source"]["url"].startswith("https://openai.com/")); self.assertEqual(len(d["check"]["rounds"]), 2); self.assertEqual(d["history"], [[NOW.isoformat(), 1, v["score"]]])
        everything = json.dumps(b) + "".join(self.lines) + json.dumps(self.read("trang-thai.json")); self.assertNotIn("BI_MAT", everything)
        self.assertTrue(all("BI_MAT" not in url + json.dumps(p) for url, p, _, _ in w.log)); self.assertTrue(all(("BI_MAT" in json.dumps(h)) == ("googleapis" in url) for url, _, _, h in w.log), "khoá chỉ gửi cho Google")
        ask = next(x for _, _, x, _ in w.log if x and "fileData" in json.dumps(x)); self.assertEqual(ask["contents"][0]["parts"][0]["videoMetadata"]["endOffset"], "600s")

    def test_no_repeat_work(self):
        w = World([vid(n) for n in range(1, 5)]); self.go(w); n = sum("generateContent" in u for u, *_ in w.log); self.go(w, 1); self.assertEqual(sum("generateContent" in u for u, *_ in w.log), n, "không có gì mới thì không gọi AI"); b = self.read(); self.assertEqual([v["moves"]["1h"]["state"] for v in b["videos"]], ["same"] * 4); self.assertEqual(b["videos"][0]["hours"], 1.0)

    def test_in_out_and_back(self):
        a, b, c = vid(1, score=80), vid(2, score=70), vid(3, score=90); w = World([a, b]); self.go(w); w.videos[c[0]] = c[1]; self.go(w, 1); r = self.read(); self.assertEqual(self.ids(), [3, 1, 2]); self.assertEqual([v["moves"]["1h"] for v in r["videos"]][0], {"state": "new"}); self.assertEqual({k: r["videos"][1]["moves"]["1h"][k] for k in ("state", "by")}, {"state": "down", "by": 1}); self.assertEqual(r["boards"]["fallers"], [a[0], b[0]]); self.assertEqual(r["boards"]["new"][0], c[0])
        w.videos[c[0]]["privacy"] = "private"; self.go(w, 2); r = self.read(); self.assertEqual(self.ids(), [1, 2]); self.assertEqual((r["out"][0]["id"], r["out"][0]["was"]), (c[0], 1)); self.assertEqual({k: r["videos"][0]["moves"]["1h"][k] for k in ("state", "by")}, {"state": "up", "by": 1}); self.assertEqual(r["boards"]["risers"], [a[0], b[0]]); self.assertFalse(os.path.exists(os.path.join(self.data, "video", c[0] + ".json")))
        w.videos[c[0]]["privacy"] = "public"; s = Store(os.path.join(self.data, "kho.db")); s.state(c[0], "done"); s.close(); self.go(w, 3); r = self.read(); self.assertEqual(self.ids(), [3, 1, 2]); self.assertEqual(r["videos"][0]["moves"]["1h"], {"state": "re"}); self.assertEqual((r["videos"][0]["best"], r["videos"][0]["hours"], r["videos"][1]["hours"]), (1, 1.0, 3.0))

    def test_third_round_and_halo(self):
        w = World([vid(1, score=(90, 70, 74)), vid(2, score=(80, 72))]); self.go(w); d = self.read("video/vid00000001.json"); self.assertEqual((d["q"], d["check"]["how"], len(d["check"]["rounds"])), (74, "median", 3)); self.assertIn("thiên vị danh tiếng", d["check"]["notes"][0]); self.assertEqual([r["blind"] for r in d["check"]["rounds"]], [False, True, True])
        d = self.read("video/vid00000002.json"); self.assertEqual((d["q"], d["check"]["how"]), (76, "average"))
        asks = [json.dumps(b, ensure_ascii=False) for u, _, b, _ in w.log if b and "criteria" in json.dumps(b["generationConfig"])]; self.assertTrue(all("lý do A" not in a and '"score": 90' not in a for a in asks), "lượt sau không được thấy kết quả lượt trước"); models = [u.split("/")[-1] for u, _, b, _ in w.log if b and "criteria" in json.dumps(b["generationConfig"])]; self.assertNotEqual(models[0], models[1])

    def test_gates(self):
        w = World([vid(1, score=90), vid(2, facts="contradicted", score=95), vid(3, facts="unclear", score=88), vid(4, lie=True, score=88)]); self.go(w); b = self.read(); self.assertEqual(self.ids(), [1]); self.assertEqual({v["id"] for v in b["wait"]}, {"vid00000003", "vid00000004"}); self.assertEqual(b["counts"]["wrong"], 1); self.assertNotIn("vid00000002", [v["id"] for v in b["videos"] + b["wait"]])

    def test_same_content(self):
        p = [f"Fact number {k} about model alpha training on cluster beta" for k in range(6)]; w = World([vid(1, "OpenAI alpha review", points=p, score=70), vid(2, "All about alpha AI", points=p, score=85), vid(3, score=60)]); self.go(w); b = self.read(); self.assertEqual(self.ids(), [2, 3]); self.assertEqual(b["counts"]["same"], 1); self.assertEqual(self.read("video/vid00000002.json")["same_as_this"], ["vid00000001"])

    def test_penalty_needs_both_rounds(self):
        d = [{"code": "title_mismatch", "where": "P", "points": 8, "why": "hứa quá"}]; w = World([vid(1, defects=d), vid(2)]); self.go(w); a = self.read("video/vid00000001.json"); self.assertEqual((a["penalty"], a["penalties"][0]["code"]), (8, "title_mismatch")); self.assertEqual(self.ids(), [2, 1])

    def test_network_down_keeps_board(self):
        w = World([vid(1), vid(2)]); self.go(w); old = self.read(); w.down = {"youtube", "gemini", "facts"}; w.videos["vid00000003"] = vid(3)[1]
        s = Store(os.path.join(self.data, "kho.db")); s.do("insert into videos(id, title, descr, seconds, published, state) values('vid00000003', 'AI topic 3 explained', '', 600, '2026-12-01T00:00:00Z', 'new')"); s.close(); self.assertEqual(self.go(w, 1), "failed"); self.assertEqual(self.read(), old); t = self.read("trang-thai.json"); self.assertFalse(t["ok"]); self.assertEqual(t["updated"], NOW.isoformat()); self.assertTrue(t["why"])
        w.down = set(); self.assertEqual(self.go(w, 2), "ok"); self.assertIn(3, self.ids()); self.assertTrue(self.read("trang-thai.json")["ok"])
    def test_one_strange_video_does_not_stop_the_board(self):
        w = World([vid(1), vid(2, points=["ok"]), vid(3)]); g = w.gemini
        def odd(url, body): d = g(url, body); return {**d, "topics": ["agents"], "claims": [{**d["claims"][0], "query": None}]} if "fileData" in body["contents"][0]["parts"][0] and body["contents"][0]["parts"][0]["fileData"]["fileUri"].endswith("2") else d
        w.gemini = odd; self.assertEqual(self.go(w), "ok"); self.assertEqual(self.ids(), [1, 3])
        import top100.judge as J; m = J.merge; J.merge = lambda p, s: 1 / 0
        try: w.videos["vid00000004"] = vid(4)[1]; self.assertEqual(self.go(w, 1), "ok")
        finally: J.merge = m
        self.assertEqual(self.ids(), [1, 3]); self.assertTrue(any("ZeroDivisionError" in x for x in self.lines))
    def test_one_service_down(self): w = World([vid(1), vid(2)]); w.down = {"facts"}; self.assertEqual(self.go(w), "ok"); self.assertEqual(self.ids(), []); self.assertEqual(len(self.read()["wait"]), 2) # không có nguồn đối chiếu thì chưa được vào bảng chính

    def test_long_video_is_read_over_hours(self):
        cfg = {**CFG, "limits": {**CFG["limits"], "video_minutes_per_run": 40}}; w = World([vid(1, seconds=5400)]); self.go(w, cfg=cfg); self.assertEqual(self.ids(), []); self.assertTrue(self.read()["guess"][0]["reading"]); self.go(w, 1, cfg=cfg); self.assertEqual(self.ids(), []); self.go(w, 2, cfg=cfg); self.assertEqual(self.ids(), [1]); self.assertEqual(self.read("video/vid00000001.json")["coverage"], 1.0)
        parts = [b["contents"][0]["parts"][0]["videoMetadata"] for _, _, b, _ in w.log if b and "fileData" in b["contents"][0]["parts"][0]]; self.assertEqual([(p["startOffset"], p["endOffset"]) for p in parts], [("0s", "2400s"), ("2400s", "4800s"), ("4800s", "5400s")])

    def test_due_and_lease(self):
        w = World([vid(1)]); self.go(w); self.assertEqual(self.go(w, .5, due=True), "skipped"); self.assertEqual(self.go(w, .9, due=True), "ok"); s = Store(os.path.join(self.data, "kho.db")); self.assertTrue(s.take("khác", NOW + timedelta(hours=2))); s.close(); self.assertEqual(self.go(w, 2), "skipped"); self.assertEqual(self.go(w, 3.1), "ok", "lượt trước chết giữa chừng thì sau 55 phút được chạy tiếp")

    def test_title_change_is_judged_again(self): w = World([vid(1, score=70)]); self.go(w); w.videos["vid00000001"].update(title="AI topic one, new title", score=85); self.go(w, 1); self.assertEqual(self.read()["videos"][0]["q"], 85); self.assertEqual([x[1] for x in self.read("video/vid00000001.json")["scores"]], [70, 85])

    def test_new_evidence(self):
        w = World([vid(1, facts="unclear", score=88)]); self.go(w); self.assertEqual(self.ids(), []); w.videos["vid00000001"]["facts"] = "supported"; self.go(w, 24); self.assertEqual(self.ids(), []); self.go(w, 24 * 4); self.assertEqual(self.ids(), [1], "có nguồn mới thì từ danh sách chờ được lên bảng")

    def test_hundred_at_most_and_history(self):
        w = World([vid(n, f"AI subject {n * 7919} part {n}", score=50 + n % 40) for n in range(1, 121)]); cfg = {**CFG, "triage_batches": 6, "limits": {**CFG["limits"], "ai_calls_per_run": 2000, "ai_calls_per_day": 10 ** 6, "video_minutes_per_run": 3000, "video_minutes_per_day": 10 ** 6}}
        from top100 import run as M; q = M.Run.queue; M.Run.queue = lambda s: s.store.q("select * from videos where state = 'triaged' order by id"); limit = M.LIMIT; M.LIMIT = 1e9
        try: self.assertEqual(self.go(w, cfg=cfg), "ok")
        finally: M.Run.queue = q; M.LIMIT = limit
        b = self.read(); self.assertEqual(len(b["videos"]), 100); self.assertEqual(sane(b["videos"] and [self.read("video/" + v["id"] + ".json") for v in b["videos"]], {}), None); self.go(w, 24, cfg=cfg); self.go(w, 24 * 7 + 1, cfg=cfg); v = self.read()["videos"][0]; self.assertEqual({k: m["state"] in ("up", "down", "same") for k, m in v["moves"].items()}, {"1h": True, "24h": False, "7d": True, "30d": False})

    def test_old_details_are_forgotten(self):
        w = World([vid(1), vid(2, "AI cooking show")]); self.go(w); s = Store(os.path.join(self.data, "kho.db")); s.thin(NOW + timedelta(days=31)); self.assertEqual((s.video("vid00000002")["title"], s.video("vid00000001")["title"]), ("", "AI topic 1 explained")); s.close()
    def test_time_limit(self):
        """Mạng chậm thì chấm ít video hơn, nhưng bảng vẫn được đăng đúng giờ."""
        w = World([vid(n) for n in range(1, 9)]); g = w.gemini
        def slow(url, body): w.t += 400; return g(url, body)
        w.gemini = slow; self.assertEqual(self.go(w), "ok"); self.assertTrue(0 < len(self.ids()) < 4, self.ids())
    def test_snapshots_thinned(self):
        s = Store(":memory:"); rows = [{"id": "a", "rank": 1, "score": 80.0}]
        for h in range(0, 24 * 40, 6): s.snapshot(NOW - timedelta(hours=24 * 40 - h), rows)
        n = s.one("select count(*) n from snaps")["n"]; s.thin(NOW); self.assertLess(s.one("select count(*) n from snaps")["n"], n); self.assertAlmostEqual(s.one("select hours h from board")["h"], 24 * 40 - 6); self.assertLess(len(s.history("a", NOW)), 60)

    def test_sane(self):
        w = World([vid(1), vid(2)]); self.go(w); rows = [self.read("video/" + v["id"] + ".json") for v in self.read()["videos"]]; self.assertIsNone(sane(rows, {})); self.assertTrue(sane(rows[::-1], {})); bad = json.loads(json.dumps(rows)); bad[0]["criteria"]["A"] = 0; self.assertIn("công thức", sane(bad, {})); bad = json.loads(json.dumps(rows)); bad[1]["evidence"] = 50; self.assertTrue(sane(bad, {})); self.assertTrue(sane(rows, {str(i): 1 for i in range(20)}))


if __name__ == "__main__": unittest.main()

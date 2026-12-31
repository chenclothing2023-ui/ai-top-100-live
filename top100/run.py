"""
Một lượt cập nhật: tìm video mới, đọc và chấm vài video đáng xem nhất, xếp hạng lại toàn bộ, lưu bảng của giờ này rồi đăng.
Chạy: python -m top100.run --data du-lieu [--if-due]. Khoá lấy từ biến môi trường GEMINI_API_KEY và YOUTUBE_API_KEY.
"""
import argparse
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import ranking as R
from . import scoring as S
from .facts import Facts
from .gemini import Blocked, Gemini, NoBudget, Unreadable
from .judge import HOWTO, TRIAGE, TRIAGE_ASK, Judge, triage_text, useful
from .net import Lost, Net, Refused, hide
from .publish import publish, trouble
from .store import Store
from .youtube import NoQuota, YouTube, find

EVERY = 60 # phút
LIMIT = 25 * 60 # giây: quá mức này thì không bắt đầu chấm thêm video, để lượt nào cũng kịp xếp hạng và đăng bảng
ABOUT = re.compile(r"\b(ai|a\.i\.|agi|asi|llms?|gpt|chatgpt|openai|anthropic|claude|gemini|deepmind|grok|xai|deepseek|qwen|mistral|perplexity|llama|nvidia|copilot|machine learning|deep learning|neural|transformer|agents?|agentic|robots?|robotics|humanoid|"
                   r"alignment|superintelligence|artificial intelligence|model|prompt|rag|reasoning|benchmark|codex|cursor|mcp|notebooklm|ollama|n8n|antigravity|windsurf|langchain|hugging ?face|comfyui|midjourney|trí tuệ nhân tạo)\b", re.I)


def pacific(now): return now.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat() # hạn mức của Google tính lại lúc nửa đêm giờ Thái Bình Dương


def portion(per_run, per_day, used, now, least):
    """Phần được dùng trong lượt này: chia đều số còn lại của ngày cho các giờ còn lại, cho phép hơi trội vì có giờ GitHub bỏ lượt. Không chia thì vài giờ đầu ngày dùng hết, cả buổi sau không chấm được video nào."""
    p = now.astimezone(ZoneInfo("America/Los_Angeles")); hours = 24 - p.hour - p.minute / 60
    return int(min(per_run, max(least, 1.3 * max(0, per_day - used) / max(1, hours))))


class Run:
    def __init__(self, store, yt, ai, facts, cfg, now, log): self.store, self.yt, self.ai, self.facts, self.cfg, self.now, self.log, self.bad, self.worked = store, yt, ai, facts, cfg, now, log, [], False; self.start = ai.clock()

    def step(self, name, f):
        """Một bước hỏng thì ghi lại rồi làm tiếp bước sau; hỏng hết thì cả lượt coi như thất bại và bảng cũ được giữ."""
        try: f()
        except (NoQuota, NoBudget) as e: self.log(f"{name}: {e}")
        except (Lost, Refused) as e: self.log(f"{name} lỗi: {e}"); self.bad.append(f"{name}: {hide(e)[:200]}")
        except Exception as e: self.log(f"{name} hỏng: {hide(repr(e))[:300]}"); self.bad.append(f"{name}: {type(e).__name__}")

    # ---- Tìm video mới, cập nhật thông tin video cũ
    def discover(self):
        turn = int(self.now.timestamp() // 3600); got = find(self.yt, self.cfg, self.now, turn, self.log); new = [i for i in got if self.store.video(i) is None]
        ranked = [r["video"] for r in self.store.q("select video from snap_rows where at = (select max(at) from snaps)")]
        rest = [r["id"] for r in self.store.q("select id from videos where state in ('done', 'reading', 'triaged') order by checked limit 100")]
        old = list(dict.fromkeys((ranked if turn % 6 == 0 else []) + rest))[:150]; info = self.yt.details(new + old, self.now); n = 0; self.worked = True
        for i in new:
            v = info.get(i)
            if v is None: continue
            self.store.upsert(v, self.now); why = self.unfit(v); n += why is None
            if why: self.store.state(i, "skip", why)
        for i in old:
            if i not in info or not info[i]["ok"]: self.store.state(i, "gone", "video đã bị xoá, chuyển riêng tư hoặc không cho phát ngoài YouTube"); continue
            if self.store.upsert(info[i], self.now) == "changed": self.again(i, "tiêu đề hoặc thời lượng đổi")
        self.log(f"Tìm thấy {len(got)} video, {len(new)} chưa từng thấy, {n} hợp lệ")

    def unfit(self, v):
        if v["live"]: return "đang hoặc sắp phát trực tiếp"
        if not v["ok"]: return "không công khai hoặc không cho phát ngoài YouTube"
        if v["seconds"] < self.cfg["min_seconds"]: return "quá ngắn"
        if v["seconds"] > self.cfg["max_seconds"]: return "quá dài"
        if v["lang"] and v["lang"] not in self.cfg["languages"]: return "ngôn ngữ ngoài danh sách"
        if not ABOUT.search(v["title"] + " " + v["descr"][:800]): return "không nói về AI"

    def again(self, i, why):
        """Dữ liệu đổi thì chấm lại từ đầu; kết quả cũ vẫn hiện cho tới khi có kết quả mới."""
        self.store.do("delete from parts where video = ?", i); self.store.do("update videos set state = 'triaged', read_to = 0, priority = priority + 15 where id = ?", i); self.log(f"Chấm lại {i}: {why}")

    # ---- Đoán trước video nào đáng xem, chỉ theo tiêu đề và mô tả
    def triage(self):
        waiting = self.store.one("select count(*) n from videos where state = 'new'")["n"]
        for _ in range(self.cfg["triage_batches"] * (3 if waiting > 200 else 1)): # mới chạy lần đầu hoặc bị dồn thì sàng nhiều hơn
            rows = self.store.q("select * from videos where state = 'new' order by published desc limit 30")
            if not rows: return
            r, _m = self.ai.ask("read", TRIAGE_ASK + "\n\n" + triage_text(rows), TRIAGE, self.now, viet=True); by = {x["n"]: x for x in r["videos"]}; self.worked = True
            for n, v in enumerate(rows, 1):
                x = by.get(n)
                if x is None:
                    self.store.do("update videos set tries = tries + 1, state = case when tries >= 2 then 'skip' else 'new' end where id = ?", v["id"]); continue
                if not x["about_ai"]: self.store.state(v["id"], "skip", "không nói về AI"); continue
                p = .45 * x["k"] + .4 * useful(x) - .25 * x["hype"] + 15; long = v["seconds"] / 3600
                p -= 2 * max(0, long - 2) if x["guest"].strip() else 4 * max(0, long - 1) # video rất dài tốn nhiều lượt đọc; phỏng vấn vốn dài nên trừ nhẹ hơn
                if v["seconds"] < 180 and x["format"] not in HOWTO: p -= 15 # đoạn cắt một hai phút chỉ đáng đọc trước khi nó là mẹo dùng được ngay
                self.store.do("update videos set state = 'triaged', triage = ?, priority = ? where id = ?", json.dumps(x, ensure_ascii=False), round(p, 2), v["id"])

    # ---- Đọc và chấm
    def queue(self):
        """Đang đọc dở thì đọc tiếp trước. Còn lại theo mức đáng xem; cứ năm video thì một video lấy ngẫu nhiên, để kênh lạ và tiêu đề khiêm tốn cũng có cơ hội."""
        first = self.store.q("select * from videos where state in ('reading', 'read') and tries < 4 order by priority desc limit 3")
        luck = self.store.q("select * from videos where state = 'triaged' and tries < 4 and priority > 20 order by substr(id, ?, 3), id limit 2", 1 + self.now.hour % 8)
        spent = self.reading(); left = {}; share = self.cfg.get("shares", {}); rest = max(0, 1 - sum(share.values())); out = first + []
        for r in self.store.q("select * from videos where state = 'triaged' and tries < 4 order by priority desc, id limit 600"): left.setdefault(self.group(json.loads(r["triage"] or "{}")), []).append(r)
        for r in first: g = self.group(json.loads(r["triage"] or "{}")); spent[g] = spent.get(g, 0) + r["seconds"] - (r["read_to"] or 0)
        while len(out) < 16 and any(left.values()): # nhóm nào đang được đọc ít hơn phần của mình nhất thì tới lượt
            every = sum(spent.values()) or 1; g = max((g for g in left if left[g]), key=lambda g: (share.get(g, rest) - spent.get(g, 0) / every, share.get(g, rest), g)); r = left[g].pop(0); out.append(r); spent[g] = spent.get(g, 0) + r["seconds"]
            if len(out) == len(first) + 4: out += luck[:1]
        return list({r["id"]: r for r in out}.values())

    def group(self, d):
        """Ba nhóm chia nhau thời gian đọc: phỏng vấn người nổi tiếng, hướng dẫn cùng mẹo, skill, repo, và phần còn lại. Nhóm chỉ quyết định đọc trước hay sau; điểm thì chấm như nhau."""
        g = "interview" if d.get("guests") or (d.get("guest") or "").strip() else "howto" if d.get("format") in HOWTO else "other"
        return g if g in self.cfg.get("shares", {}) else "other"

    def reading(self):
        """Số giây đã đọc cho từng nhóm trong bảy ngày qua. Chia nhóm theo lúc sàng lọc, y như khi xếp lượt, để hai bên không lệch nhau."""
        out = {}
        for p in self.store.q("select p.a, p.b, v.triage from parts p join videos v on v.id = p.video where p.at > ?", (self.now - timedelta(days=7)).isoformat()): g = self.group(json.loads(p["triage"] or "{}")); out[g] = out.get(g, 0) + p["b"] - p["a"]
        return out

    def judge(self):
        j = Judge(self.ai, self.store, self.facts, self.now, self.log); done = lost = 0
        for v in self.queue():
            if not self.ai.room(300) or self.ai.clock() - self.start > LIMIT: break
            try: r = j.run(v, [x for x in self.store.results() if not x.get("gone")])
            except NoBudget as e: self.log(f"Dừng ở {v['id']}: {e}"); break
            except Unreadable as e: self.store.state(v["id"], "unreadable", f"AI không mở được video: {e}"); continue
            except Blocked as e: self.store.state(v["id"], "unreadable", f"AI từ chối đọc: {e}"); continue
            except (Lost, Refused) as e: # một video hỏng thì làm video khác; hỏng hai lần liền là do dịch vụ, chờ giờ sau
                self.store.do("update videos set tries = tries + 1 where id = ?", v["id"]); self.log(f"Không chấm được {v['id']}: {hide(e)[:200]}"); lost += 1
                if lost > 1 or not self.ai.pick("judge", self.now): raise e
                continue
            except Exception as e: # một video lạ không được làm hỏng bảng xếp hạng của mọi giờ sau: bỏ qua nó, thử lại vài lần rồi thôi
                self.store.do("update videos set tries = tries + 1, why = ? where id = ?", f"lỗi khi chấm: {type(e).__name__}", v["id"]); self.log(f"Lỗi khi chấm {v['id']}: {hide(repr(e))[:300]}"); continue
            if r is None: self.store.state(v["id"], "skip", "không có lời nói hay nội dung để chấm"); continue
            for n, x in enumerate(r["check"]["rounds"], 1):
                k = (self.store.one("select max(n) n from evals where video = ?", v["id"])["n"] or 0) + (n == 1); self.store.do("insert into evals values(?,?,?,?,?,?,?,?)", v["id"], max(1, k), n, x["blind"], "", json.dumps(x["criteria"]), x["q"], self.now.isoformat())
            for p in r["pairs"]: self.store.do("insert or replace into pairs values(?,?,?,?,?)", v["id"], p["id"], p["verdict"], p["why"], self.now.isoformat())
            old = self.store.result(v["id"]); r["score"] = self.score(r); r["status"] = self.status(r); self.store.save_result(r, self.now, "chấm lại" if old else "chấm lần đầu"); self.store.do("update videos set state = 'done', tries = 0 where id = ?", v["id"]); done += 1; self.worked = True
            self.log(f"{v['id']} Q={r['q']} bằng chứng={r['evidence']} tin cậy={r['confidence']} {r['status']}: {r['title'][:60]}")
        self.log(f"Chấm xong {done} video, {self.ai.made} lượt AI, {self.ai.video // 60} phút video")

    def recheck(self):
        """Mỗi lượt đối chiếu lại nhiều nhất một video dễ lỗi thời hoặc đang thiếu bằng chứng. Có bằng chứng mới thì mới chấm lại."""
        if not self.ai.room() or self.ai.made + 3 > self.ai.calls: return
        weak = [r for r in self.store.results() if not r.get("gone") and r["check"].get("light")]
        if weak and any("lite" not in m for m in self.ai.pick("judge", self.now)): # lúc trước các mô hình tốt đều quá tải nên bản nhẹ phải chấm cả hai lượt: giờ chấm lại
            from .judge import build, merge
            r = max(weak, key=lambda r: r["q"]); v = self.store.video(r["id"]); parts = self.store.q("select * from parts where video = ? order by a", r["id"])
            if parts:
                d = merge(parts, v["seconds"]); d["found"] = r["repos"]; new = build(v, d, r["claims"], Judge(self.ai, self.store, self.facts, self.now, self.log).score(v, d, r["claims"]), [], self.now); new["pairs"], new["verified"] = r["pairs"], r["verified"]
                new["score"] = self.score(new); new["status"] = self.status(new); self.store.save_result(new, self.now, "chấm lại bằng mô hình tốt hơn"); self.log(f"Chấm lại {r['id']} bằng mô hình tốt hơn: Q {r['q']} thành {new['q']}"); return
        limit = {"news": 5, "fast": 14, "slow": 60, "timeless": 180}
        old = [r for r in self.store.results() if not r.get("gone") and (self.now - S.when(r["verified"])).days >= (3 if r["status"] in ("wait", "low") else limit[r["shelf"]])]
        for r in sorted(old, key=lambda r: r["verified"])[:1]:
            v = self.store.video(r["id"]); parts = self.store.q("select * from parts where video = ? order by a", r["id"])
            if not parts: continue
            from .judge import build, merge
            d = merge(parts, v["seconds"]); j = Judge(self.ai, self.store, self.facts, self.now, self.log); claims = j.verify(v, d); key = lambda c: [(x["claim"], x["verdict"], x["outdated"], x["material"]) for x in c]
            if key(claims) == key(r["claims"]): r["verified"] = self.now.isoformat(); self.store.save_result(r, self.now, "đối chiếu lại"); continue
            new = build(v, d, claims, j.score(v, d, claims), [], self.now); new["pairs"] = r["pairs"]; new["score"] = self.score(new); new["status"] = self.status(new); self.store.save_result(new, self.now, "có bằng chứng mới"); self.log(f"Có bằng chứng mới cho {r['id']}: Q {r['q']} thành {new['q']}")

    # ---- Xếp hạng, không cần AI
    def score(self, r):
        r["f"] = round(S.freshness(r["shelf"], S.when(r["published"]), self.now, r["superseded"]), 2); r["m"] = round(S.match(r["tags"], self.cfg["interests"]), 2)
        return round(S.rank_score(r["q"], r["f"], r["m"], r["penalty"]), 2)
    def status(self, r): return S.status(r["evidence"], r["confidence"], r["material_error"], False)

    def rank(self):
        all_ = []
        for r in self.store.results():
            v = self.store.video(r["id"])
            if v is None or v["state"] == "gone": continue
            r["title"], r["thumb"], r["channel"] = v["title"], v["thumb"], v["channel"]; r["score"] = self.score(r); r["status"] = self.status(r); r["tier"] = S.tier(r["score"]); all_.append(r)
        same = [(p["a"], p["b"]) for p in self.store.q("select a, b from pairs where verdict = 'same_content'")]
        keep, twins = R.dedupe([r for r in all_ if r["status"] == "main"], judged=same)
        for a, b in twins.items(): self.store.do("update videos set twin = ? where id = ?", b, a)
        rows = keep[:R.SIZE]
        for n, r in enumerate(rows, 1): r["rank"] = n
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
        return rows, [r for r in all_ if r["status"] in ("wait", "low")], R.gone(ranks, self.store.rows_of(last) if last else {}), twins, [r for r in all_ if r["status"] == "out"]


def sane(rows, before):
    """Soát bảng trước khi đăng. Có gì lạ thì trả về lý do, và bảng cũ được giữ nguyên."""
    if [r["rank"] for r in rows] != list(range(1, len(rows) + 1)): return "thứ hạng không liền nhau"
    if len({r["id"] for r in rows}) != len(rows): return "có video lặp lại"
    if any(round(a["score"], 2) < round(b["score"], 2) for a, b in zip(rows, rows[1:])): return "điểm không giảm dần"
    for r in rows:
        if not (0 <= r["score"] <= 100 and 0 <= r["q"] <= 100): return f"điểm ngoài khoảng ở {r['id']}"
        if abs(S.quality(r["criteria"]) - r["q"]) > .1: return f"điểm chất lượng không khớp công thức ở {r['id']}"
        if r["evidence"] < S.MIN_EVIDENCE or r["confidence"] < S.MIN_CONFIDENCE or r["material_error"]: return f"video chưa đủ điều kiện lọt vào bảng: {r['id']}"
    if len(before) >= 10 and len(rows) < len(before) / 2: return f"bảng đột ngột ngắn đi: {len(before)} còn {len(rows)}"


def update(data, cfg, net, keys, now, log, due=False, make=None):
    """Trọn một lượt. Trả về 'ok', 'skipped' (chưa tới giờ hoặc đang có lượt khác chạy) hoặc 'failed'."""
    os.makedirs(data, exist_ok=True); store = Store(os.path.join(data, "kho.db")); me = uuid.uuid4().hex
    try:
        last = store.one("select max(end) e from runs where ok = 1")["e"]
        if due and last and now - S.when(last) < timedelta(minutes=EVERY - 12): log("Chưa tới giờ cập nhật"); return "skipped"
        if not store.take(me, now): log("Đang có một lượt cập nhật khác chạy"); return "skipped"
        lines = []; say = lambda s: (lines.append(hide(s)), log(hide(s))); store.do("insert or replace into runs values(?, null, 0, '')", now.isoformat()); day = pacific(now); lim = cfg["limits"]
        yt = YouTube(net, store, keys["youtube"], day, lim["youtube_units_per_day"], lim["youtube_searches_per_day"]); calls = portion(lim["ai_calls_per_run"], lim["ai_calls_per_day"], store.used(day, "ai"), now, 8); film = portion(lim["video_minutes_per_run"] * 60, lim["video_minutes_per_day"] * 60, store.used(day, "video"), now, 600)
        ai = Gemini(net, store, keys["gemini"], day, calls, lim["ai_calls_per_day"], lim["video_minutes_per_day"] * 60, film, say)
        if make: yt, ai = make(yt, ai)
        r = Run(store, yt, ai, Facts(net, store, cfg["feeds"], now, say, cfg.get("manuals")), cfg, now, say)
        for name, f in (("Tìm video", r.discover), ("Sàng lọc", r.triage), ("Chấm điểm", r.judge), ("Đối chiếu lại", r.recheck)): r.step(name, f)
        if r.bad and not r.worked: # không nguồn nào trả lời: bảng tính lại cũng chẳng có gì mới, giữ bảng cũ và nói thật
            store.do("update runs set end = ?, note = ? where at = ?", now.isoformat(), "\n".join(lines)[-4000:], now.isoformat()); trouble(data, now, "; ".join(r.bad)); return "failed"
        rows, wait, out, twins, wrong = r.rank(); before = store.rows_of(store.last_snap()) if store.last_snap() else {}; why = sane(rows, before)
        if why: say("Không đăng bảng mới: " + why); store.do("update runs set end = ?, note = ? where at = ?", now.isoformat(), "\n".join(lines)[-4000:], now.isoformat()); trouble(data, now, why); return "failed"
        store.snapshot(now, rows); publish(data, store, cfg, now, rows, wait, out, twins, wrong, r.bad); store.thin(now)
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

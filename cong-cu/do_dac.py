"""
Đo thật xem cách chấm nào đáng tin nhất trên mỗi token. Cùng một nhóm video được chấm theo nhiều cách, rồi so các cách với nhau và với bản xem trọn video.
Chạy bằng quy trình "Đo cách chấm" trên GitHub. Không đụng tới kho hay bảng đang đăng: chỉ ghi ra do-dac.json. Tính cả vào hạn mức chung trong ngày của khoá Gemini.
"""
import argparse
import json
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from top100 import judge as J
from top100.gemini import API, Gemini, check, choose
from top100.net import Lost, Net, Refused, hide
from top100.store import Store


def main():
    p = argparse.ArgumentParser(); p.add_argument("--kho", default="du-lieu/kho.db"); p.add_argument("--so", type=int, default=60); p.add_argument("--tron", type=int, default=60, help="số phút dành cho xem trọn video"); a = p.parse_args()
    key = os.environ["GEMINI_API_KEY"].strip(); st = Store(a.kho); rnd = random.Random(7); net = Net(); ai = Gemini(net, st, key, "do"); names = choose([m["name"] for m in net.json(API + "models", {"pageSize": 1000}, headers=ai._h())[2]["models"] if "generateContent" in m.get("supportedGenerationMethods", [])])
    lite = [m for m in names["read"] if "lite" in m]; full = [m for m in names["judge"] if "lite" not in m]; one, two = lite[0], lite[-1]; print("mô hình:", names, flush=True)
    done = [dict(r) for r in st.q("select v.* from videos v join results r on r.video = v.id")]; rest = [dict(r) for r in st.q("select v.* from videos v join quick k on k.video = v.id where v.id not in (select video from results) order by v.id")]
    rows = done + rnd.sample(rest, min(len(rest), a.so - len(done))); by = {v["id"]: v for v in rows}; out = []; last = {}

    def ask(name, model, lot, k, sec, first, think="low", whole=False):
        prompt, form, clips = J.look_job(lot, [k] * len(lot), sec, first)
        if whole: clips = [("Video 1:", lot[0]["id"], 0, lot[0]["seconds"])]
        r = {"way": name, "model": model, "ids": [v["id"] for v in lot], "sec": sum(b - x for _, _, x, b in clips)}
        for n in range(6):
            t = time.time()
            try:
                _, _, b = net.json(API + f"models/{model}:generateContent", body=ai._body(prompt, form, clips, think), headers=ai._h(), timeout=200, tries=1); u = b.get("usageMetadata") or {}
                d = ai._read(b, form, True); return r | {"s": round(time.time() - t, 1), "tries": n + 1, "use": {"in": u.get("promptTokenCount"), "out": u.get("candidatesTokenCount"), "think": u.get("thoughtsTokenCount", 0), "kind": {x["modality"]: x["tokenCount"] for x in u.get("promptTokensDetails", [])}}, "videos": d["videos"]}
            except Refused as e: r["why"] = f"{e} {re.findall(r'quotaId[^,]*', e.body)[:2]}"[:300]; time.sleep(25 if e.code == 429 else 8 + 6 * n)
            except (Lost, ValueError, KeyError) as e: r["why"] = hide(repr(e))[:200]; time.sleep(5)
            if e_stop(r["why"]): break
        return r

    def e_stop(w): return "400" in w[:12] or "403" in w[:12]

    def go(name, model, size, k, sec, first=False, think="low"):
        """Một cách chấm trên cả nhóm. Mỗi cách xếp lô theo một thứ tự khác, để điểm không dính vào video đứng cạnh."""
        o = rows[:]; random.Random(name).shuffle(o); lots = [o[i:i + size] for i in range(0, len(o), size)]; t = time.time(); jobs = []
        with ThreadPoolExecutor(6) as pool:
            for lot in lots:
                w = max(0, 4.6 - (time.time() - last.get(model, 0))); time.sleep(w); last[model] = time.time(); jobs.append(pool.submit(ask, name, model, lot, k, sec, first, think))
            got = [j.result() for j in jobs]
        out.extend(got); ok = [g for g in got if "videos" in g]; tok = lambda x: sum(g["use"].get(x) or 0 for g in ok); n = max(1, sum(len(g["ids"]) for g in ok))
        print(f"{name}: {len(ok)}/{len(got)} câu, {time.time() - t:.0f} giây; mỗi video {tok('in') / n:.0f} token vào, {tok('out') / n:.0f} ra, {tok('think') / n:.0f} nghĩ", [g.get("why") for g in got if "videos" not in g][:2], flush=True); save()

    def save(): json.dump({"at": datetime.now(timezone.utc).isoformat(), "rows": [{k: v[k] for k in ("id", "title", "seconds")} for v in rows], "out": out}, open("do-dac.json", "w", encoding="utf8"), ensure_ascii=False)

    go("xem45-a", one, 5, 0, 45, first=True); go("xem45-b", two, 5, 1, 45)
    go("chu-5", one, 5, 0, 0); go("chu-10", one, 10, 0, 0); go("chu-5-itnghi", one, 5, 0, 0, think="minimal"); go("chu-5-hai", two, 5, 0, 0); go("xem20", one, 5, 0, 20)
    left = a.tron * 60; gold = [] # bản chuẩn: xem trọn video, mỗi câu một video, mô hình tốt nhất gọi được
    for v in done + sorted((v for v in rows if v not in done and 120 <= v["seconds"] <= 900), key=lambda v: rnd.random()):
        if v["seconds"] <= left: gold.append(v); left -= v["seconds"]
    model = (full or lite)[0]
    for v in gold:
        g = ask("tron", model, [v], 0, 1, False, whole=True)
        if "videos" not in g: print("  đổi mô hình:", g.get("why"), flush=True); g = ask("tron", one, [v], 0, 1, False, whole=True)
        out.append(g); print("tron", v["id"], g["model"], v["seconds"], g.get("use"), g.get("why"), flush=True); save(); time.sleep(5)
    go("chu-1", one, 1, 0, 0) # nhiều câu nhất nên để cuối, lỡ hết lượt thì cũng đã có mọi thứ khác


if __name__ == "__main__": main()

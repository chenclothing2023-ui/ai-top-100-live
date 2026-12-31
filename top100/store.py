"""Kho dữ liệu SQLite: video, bằng chứng, các lượt chấm, bảng theo giờ, hạn mức đã dùng."""
import json
import sqlite3
from datetime import timedelta

from .scoring import when

SCHEMA = """
create table if not exists videos(id text primary key, title text, channel text, channel_id text, published text, seconds int, lang text, descr text, thumb text, state text default 'new',
  why text default '', first_seen text, checked text, triage text, priority real default 0, tries int default 0, read_to int default 0, twin text);
create index if not exists v_state on videos(state, priority);
create table if not exists looks(video text, n int, judge text, model text, a int, b int, json text, q real, at text, primary key(video, n));
create table if not exists study(at text primary key, json text);
create table if not exists results(video text primary key, json text, at text);
create table if not exists score_log(video text, at text, q real, r real, conf real, why text);
create table if not exists stats(video text primary key, views int, comments int, live int, at text);
create table if not exists snaps(at text primary key, n int);
create table if not exists snap_rows(at text, video text, rank int, score real, primary key(at, video));
create index if not exists s_video on snap_rows(video, at);
create table if not exists board(video text primary key, first_in text, last_in text, hours real default 0, best int, best_at text);
create table if not exists used(day text, what text, n real, primary key(day, what));
create table if not exists cache(key text primary key, tag text, body text, at text);
create table if not exists profiles(video text primary key, json text, state text, tries int default 0, tokens int, model text, at text);
create table if not exists elo(video text primary key, elo real, base real, games int default 0, w int default 0, d int default 0, l int default 0, active int default 0, joined text, last text);
create table if not exists cups(id integer primary key, started text, ended text, rounds int, n int);
create table if not exists entries(cup int, video text, points real default 0, bye int default 0, primary key(cup, video));
create table if not exists matches(id integer primary key, cup int, round int, a text, b text, state text, flip int, json text, result real, ea real, eb real, delta real, tries int default 0, at text, unique(cup, round, a), unique(cup, round, b));
create index if not exists m_a on matches(a, at); create index if not exists m_b on matches(b, at); create index if not exists m_state on matches(state);
create table if not exists arena_snaps(at text, video text, rank int, elo real, primary key(at, video));
create table if not exists arena_runs(at text primary key, json text);
create table if not exists notes(k text primary key, v text);
create table if not exists runs(at text primary key, end text, ok int, note text);
create table if not exists lease(id int primary key check(id = 1), owner text, until text);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=20, isolation_level=None); self.db.row_factory = sqlite3.Row; self.db.executescript(SCHEMA)
        has = {r["name"] for r in self.q("pragma table_info(stats)")}
        for k in ("likes", "dislikes"):
            if k not in has: self.db.execute(f"alter table stats add column {k} int")

    def q(self, sql, *a): return self.db.execute(sql, a).fetchall()
    def one(self, sql, *a): return self.db.execute(sql, a).fetchone()
    def do(self, sql, *a): return self.db.execute(sql, a).rowcount
    def close(self): self.db.close()

    # ---- Không cho hai lượt cập nhật chạy chồng nhau
    def take(self, owner, now, minutes=55):
        self.db.execute("begin immediate")
        try:
            r = self.one("select * from lease where id = 1"); free = r is None or r["until"] <= now.isoformat() or r["owner"] == owner
            if free: self.do("insert or replace into lease values(1, ?, ?)", owner, (now + timedelta(minutes=minutes)).isoformat())
        finally: self.db.execute("commit")
        return free
    def release(self, owner): self.do("delete from lease where owner = ?", owner)

    # ---- Hạn mức và bộ nhớ đệm
    def used(self, day, what): r = self.one("select n from used where day = ? and what = ?", day, what); return r["n"] if r else 0
    def use(self, day, what, n=1): self.do("insert into used values(?, ?, ?) on conflict(day, what) do update set n = n + excluded.n", day, what, n)
    def cached(self, key): return self.one("select * from cache where key = ?", key)
    def note(self, k, v=None):
        """Một ô nhớ nhỏ. Không đưa v thì đọc ra."""
        if v is None: r = self.one("select v from notes where k = ?", k); return json.loads(r["v"]) if r else None
        self.do("insert or replace into notes values(?, ?)", k, json.dumps(v)); return v
    def keep(self, key, tag, body, at): self.do("insert or replace into cache values(?, ?, ?, ?)", key, tag, body, at.isoformat())

    # ---- Video
    def video(self, i): return self.one("select * from videos where id = ?", i)
    def upsert(self, v, now):
        """Thêm video mới, hoặc cập nhật nếu tiêu đề hay mô tả đổi. Trả về new, changed hoặc same."""
        old = self.video(v["id"])
        if old is None:
            self.do("insert into videos(id, title, channel, channel_id, published, seconds, lang, descr, thumb, first_seen, checked) values(?,?,?,?,?,?,?,?,?,?,?)",
                    v["id"], v["title"], v["channel"], v["channel_id"], v["published"], v["seconds"], v["lang"], v["descr"], v["thumb"], now.isoformat(), now.isoformat())
            return "new"
        diff = old["title"] != v["title"] or old["seconds"] != v["seconds"]
        self.do("update videos set title=?, channel=?, seconds=?, lang=?, descr=?, thumb=?, checked=? where id=?", v["title"], v["channel"], v["seconds"], v["lang"] or old["lang"], v["descr"], v["thumb"], now.isoformat(), v["id"])
        return "changed" if diff else "same"
    def count(self, v, now):
        """Số liệu công khai của YouTube, giữ nguyên như nhận được. Người xem trực tiếp thì giữ mức cao nhất từng đo, vì phát xong là YouTube không cho biết nữa."""
        if v.get("views") is None and not v.get("watching"): return
        self.do("insert into stats(video, views, comments, live, at, likes, dislikes) values(?, ?, ?, ?, ?, ?, ?) on conflict(video) do update set views = excluded.views, comments = excluded.comments, live = max(coalesce(live, 0), excluded.live), at = excluded.at, likes = excluded.likes, dislikes = excluded.dislikes", v["id"], v.get("views"), v.get("comments"), v.get("watching") or 0, now.isoformat(), v.get("likes"), v.get("dislikes"))
    def stats(self): return {r["video"]: {"views": r["views"], "comments": r["comments"], "live": r["live"] or None, "likes": r["likes"], "dislikes": r["dislikes"], "at": r["at"]} for r in self.q("select * from stats")}
    def looks(self):
        """Mọi lượt chấm, theo video và theo thứ tự chấm."""
        out = {}
        for r in self.q("select * from looks order by video, n"): out.setdefault(r["video"], []).append(json.loads(r["json"]) | {"judge": r["judge"], "model": r["model"], "a": r["a"], "b": r["b"], "q": r["q"], "at": r["at"]})
        return out
    def look(self, i, judge, model, a, b, d, q, at):
        n = self.one("select coalesce(max(n), 0) + 1 n from looks where video = ?", i)["n"]; self.do("insert into looks values(?,?,?,?,?,?,?,?,?)", i, n, judge, model, a, b, json.dumps(d, ensure_ascii=False), round(q, 2), at)
        self.do("update videos set state = 'seen', tries = 0 where id = ?", i)
    def state(self, i, s, why=""): self.do("update videos set state = ?, why = ? where id = ?", s, why[:400], i)

    def result(self, i): r = self.one("select json from results where video = ?", i); return json.loads(r["json"]) if r else None
    def results(self): return [json.loads(r["json"]) for r in self.q("select json from results")]
    def save_result(self, v, now, why):
        old = self.result(v["id"]); self.do("insert or replace into results values(?, ?, ?)", v["id"], json.dumps(v, ensure_ascii=False), now.isoformat())
        if old is None or len(old.get("looks", [])) != len(v["looks"]):
            self.do("insert into score_log values(?,?,?,?,?,?)", v["id"], now.isoformat(), v["q"], v.get("score"), v["confidence"], why)

    # ---- Bảng theo giờ
    def last_snap(self): r = self.one("select max(at) a from snaps"); return r["a"]
    def snap_at(self, target, slack=None):
        """Bảng gần nhất có từ trước mốc target. slack: cũ hơn mốc quá chừng này thì coi như không có."""
        r = self.one("select max(at) a from snaps where at <= ?", target.isoformat())["a"]
        if r is None or (slack and when(r) < target - slack): return None
        return self.rows_of(r)
    def rows_of(self, at): return {r["video"]: (r["rank"], r["score"]) for r in self.q("select * from snap_rows where at = ?", at)}

    def snapshot(self, now, rows):
        """Lưu bảng của giờ này trong một lần ghi, cộng giờ có mặt và thứ hạng cao nhất."""
        t = now.isoformat(); last = self.last_snap(); before = self.rows_of(last) if last else {}
        self.db.execute("begin immediate")
        try:
            if last: # bảng trước còn hiện cho tới lúc này
                h = max(0.0, (now - when(last)).total_seconds() / 3600)
                for i in before: self.do("update board set hours = hours + ? where video = ?", h, i)
            self.do("insert into snaps values(?, ?)", t, len(rows))
            for v in rows:
                self.do("insert into snap_rows values(?,?,?,?)", t, v["id"], v["rank"], round(v["score"], 2))
                self.do("insert into board(video, first_in, last_in, best, best_at) values(?,?,?,?,?) on conflict(video) do update set last_in = excluded.last_in, "
                        "best_at = case when excluded.best < best then excluded.best_at else best_at end, best = min(best, excluded.best)", v["id"], t, t, v["rank"], t)
            self.db.execute("commit")
        except BaseException: self.db.execute("rollback"); raise

    def history(self, i, now):
        """Điểm vẽ biểu đồ: theo giờ trong 48 giờ gần nhất, sau đó mỗi ngày một điểm."""
        hour, day = [], {}
        for r in self.q("select * from snap_rows where video = ? order by at", i):
            if now - when(r["at"]) <= timedelta(hours=48): hour.append([r["at"], r["rank"], r["score"]])
            else: day[r["at"][:10]] = [r["at"], r["rank"], r["score"]]
        return list(day.values())[-120:] + hour

    def thin(self, now):
        """Bảng cũ hơn 35 ngày chỉ giữ mỗi ngày một bản, để kho không phình mãi."""
        old, keep = [r["at"] for r in self.q("select at from snaps where at < ? order by at", (now - timedelta(days=35)).isoformat())], {}
        for a in old: keep[a[:10]] = a
        for a in old:
            if keep[a[:10]] != a: self.do("delete from snap_rows where at = ?", a); self.do("delete from snaps where at = ?", a)
        self.do("delete from used where day < ?", (now - timedelta(days=40)).date().isoformat()); self.do("delete from cache where at < ?", (now - timedelta(days=60)).isoformat())
        # thông tin video không dùng nữa thì không giữ quá 30 ngày; chỉ để lại mã để khỏi xét lại
        self.do("update videos set title = '', channel = '', descr = '', thumb = '', triage = null where state in ('skip', 'gone', 'unreadable') and checked < ?", (now - timedelta(days=30)).isoformat())
        self.do("delete from stats where at < ? or video in (select id from videos where state in ('skip', 'gone', 'unreadable'))", (now - timedelta(days=30)).isoformat()); self.do("delete from looks where video in (select id from videos where state in ('skip', 'gone', 'unreadable') and checked < ?)", (now - timedelta(days=30)).isoformat())
        self.do("delete from runs where at < ?", (now - timedelta(days=40)).isoformat()); self.do("delete from study where at < ?", (now - timedelta(days=120)).isoformat())

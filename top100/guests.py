"""
Ai được vào bảng: người nổi tiếng trong ngành AI, và người của các công ty ghi trong cấu hình (OpenAI, Anthropic, xAI làm ra Grok, Google làm ra Gemini).
Ở đây chỉ so chữ nên không tốn token: video nào rõ ràng không phải thì bị loại trước khi hỏi tới AI.
"""
import re
import unicodedata

TALK = r"interview\w*|podcasts?|conversations?|in conversation|fireside|sits? down|sat down|q ?& ?a|episode|ep\.? ?\d+|joins|guests?|chats? with|talks? (?:to|with)|speaks (?:to|with)|one[- ]on[- ]one|panel"
ECHO = re.compile(r"\b(react\w*|recap|summary|summari[sz]ed|parody|deepfake|explained|breakdown|documentary|in \d+ minutes?|motivation(?:al)?|compilation|best moments|full audiobook)\b", re.I)
HEAD = 500 # chỉ xét chừng này chữ đầu của mô tả; phần sau thường là liên kết và tên nhắc qua


def plain(s): return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in unicodedata.normalize("NFD", s.lower().replace("đ", "d")) if not unicodedata.combining(c))))


class Guests:
    def __init__(self, cfg):
        self.companies = list(cfg["companies"]); self.names, self.orgs, self.met = {}, {}, {}
        for org, l in cfg["people"].items():
            for n in l: self.names[plain(n)] = n; self.orgs[n] = org if org in self.companies else ""
        self.stars = set(cfg["stars"]); any_ = lambda l: re.compile(r"\b(" + "|".join(sorted(map(re.escape, l), key=len, reverse=True)) + r")\b")
        # Người nổi bật nhất thì tiêu đề hay chỉ ghi họ: "Altman on…", "Hassabis: …". Họ quá ngắn hay quá phổ biến thì không nhận
        self.full = any_(self.names); self.last = any_({plain(n).split()[-1] for n in self.stars if len(plain(n).split()[-1]) > 3} or {"-"})
        self.firm = re.compile(r"\b(" + "|".join(cfg["companies"].values()) + r")\b", re.I); self.talk = re.compile(r"\b(" + TALK + r")\b", re.I)

    def near(self, v):
        """Có thể là buổi phỏng vấn đúng người không, nhìn tiêu đề và đầu mô tả. Trả về 0 là không; số càng lớn càng đáng hỏi AI trước."""
        t = v["title"]; d = (v["descr"] or "")[:HEAD]; p = plain(t); q = plain(d)
        if ECHO.search(t): return 0
        named = bool(self.full.search(p) or self.last.search(p)); talk = bool(self.talk.search(t)); told = bool(self.talk.search(d))
        if named: return 2 + talk + told
        firm = bool(self.firm.search(t))
        if self.full.search(q) and (talk or told or firm): return 2 + talk
        if firm and (talk or told): return 1 + talk
        return 0

    def who(self, guest):
        """Những người có trong danh sách được nêu tên là khách mời."""
        if guest not in self.met: found = set(self.full.findall(plain(guest))); self.met[guest] = [n for k, n in self.names.items() if k in found] if found else []
        return self.met[guest]

    def company(self, t):
        """Công ty của khách: theo danh sách nếu có tên, không thì theo lời AI đọc được trong tiêu đề và mô tả."""
        l = self.who(t.get("guest", "")) # người đã có trong danh sách thì tin danh sách: AI có lúc ghi nhầm người của Microsoft thành người của Google
        return next((self.orgs[n] for n in l if self.orgs[n]), "") if l else t.get("org") if t.get("org") in self.companies else ""

    def refuse(self, t):
        """Vì sao buổi này không thuộc bảng; None là thuộc."""
        if t.get("kind") != "full": return NOT_FULL
        if not t.get("guest", "").strip(): return "không rõ khách mời"
        if not self.who(t["guest"]) and not self.company(t): return STRANGER

    def fame(self, t):
        """Mức nổi bật của khách, thay cho 'hợp chủ đề': người trong nhóm nổi bật nhất 100, người có trong danh sách 75, người khác của các công ty trên 50."""
        l = self.who(t.get("guest", "")); return 100.0 if any(n in self.stars for n in l) else 75.0 if l else 50.0

    def key(self, t): return (self.who(t.get("guest", "")) or [plain(t.get("guest", ""))])[0]


NOT_FULL, STRANGER, AWAY = "không phải buổi phỏng vấn trọn vẹn", "khách mời ngoài danh sách", "ngoài bảng phỏng vấn"

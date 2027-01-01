#!/usr/bin/env bash
# Cất và lấy kho dữ liệu trên GitHub.
#   lay: lấy kho.db mới nhất còn nguyên vẹn từ mục phát hành "kho", và các tệp JSON đang đăng ở nhánh du-lieu.
#   luu: cất kho.db vào ô cũ nhất trong bốn ô (hỏng một bản vẫn còn ba bản trước), rồi đăng JSON và trang web lên nhánh du-lieu.
# Bảng chỉ được đăng khi có bang.json hợp lệ, nên một lượt hỏng không bao giờ xoá mất bảng cũ.
set -euo pipefail
cd "$(dirname "$0")/.."; D=du-lieu

nguyen() { python3 -I - "$1" <<'PY'
import sqlite3, sys
try: sys.exit(0 if sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True).execute("pragma quick_check").fetchone()[0] == "ok" else 1)
except sqlite3.Error: sys.exit(1)
PY
}

lay() {
  mkdir -p $D
  if ! ds=$(gh release view kho --json assets --jq '.assets | sort_by(.updatedAt) | reverse | .[].name' 2>loi.txt); then
    # Chỉ khi GitHub nói rõ là chưa có kho thì mới được bắt đầu từ đầu. Lỗi mạng thì dừng, kẻo ghi đè lịch sử bằng kho rỗng.
    if grep -qi "release not found" loi.txt; then echo "Chưa có kho, bắt đầu từ đầu"; else cat loi.txt; exit 1; fi
  fi
  ok=0
  for f in ${ds:-}; do
    rm -f "$f"; gh release download kho -p "$f" -O "$f" || continue
    gunzip -c "$f" > $D/kho.db 2>/dev/null && nguyen $D/kho.db && { echo "Lấy kho từ $f"; ok=1; break; }
    echo "$f bị hỏng, thử bản trước"
  done
  rm -f kho-?.db.gz
  if [ -n "${ds:-}" ] && [ $ok = 0 ]; then echo "Có kho nhưng không bản nào dùng được, dừng lại để không mất lịch sử"; exit 1; fi
  if git fetch -q --depth 1 origin du-lieu 2>/dev/null; then git archive FETCH_HEAD | tar -x -C $D; fi
}

luu() {
  nguyen $D/kho.db
  if ! ds=$(gh release view kho --json assets --jq '.assets | sort_by(.updatedAt) | reverse | .[].name' 2>/dev/null); then # mất mạng thì lệnh tạo dưới đây cũng báo lỗi, và lượt này dừng
    ds=""; gh release create kho --title "Kho dữ liệu" --notes "Kho điểm và lịch sử của AI TOP 10. Máy tự cập nhật, đừng xoá." --target "${GITHUB_SHA:-main}"
  fi
  # Ô còn trống thì dùng trước, hết ô trống thì thay ô cũ nhất. Không chọn ô theo giờ: mỗi ngày chạy cùng một giờ thì ngày nào cũng ghi đè đúng một ô.
  f=""; for n in 0 1 2 3; do grep -qx "kho-$n.db.gz" <<<"$ds" || { f="kho-$n.db.gz"; break; }; done
  [ -n "$f" ] || f=$(grep -x 'kho-[0-3]\.db\.gz' <<<"$ds" | tail -1)
  python3 -I -c "import sqlite3; c = sqlite3.connect('$D/kho.db'); c.execute('pragma wal_checkpoint(truncate)'); c.execute('vacuum')"
  gzip -c $D/kho.db > "$f"
  gh release upload kho "$f" --clobber; rm -f "$f"
  python3 -I -c "import json; json.load(open('$D/bang.json', encoding='utf8'))['videos']" 2>/dev/null || { echo "Chưa có bảng hợp lệ để đăng"; return 0; }
  t=$(mktemp -d); cp -r $D/. "$t"; rm -f "$t"/kho.db* "$t"/*.tmp; cp web/index.html "$t"/; touch "$t"/.nojekyll
  dia=$(git config --get remote.origin.url); quyen=$(git config --get http.https://github.com/.extraheader || true); goc=$PWD
  cd "$t"; git init -q -b du-lieu; git config user.name "ai-top-100"; git config user.email "ai-top-100@users.noreply.github.com"
  [ -z "$quyen" ] || git config http.https://github.com/.extraheader "$quyen"
  git add -A; git commit -qm "Bảng lúc $(TZ=Asia/Ho_Chi_Minh date '+%H:%M %d/%m/%Y')"
  for n in 1 2 3 4; do git push -qf "$dia" du-lieu && { echo "Đã đăng bảng"; cd "$goc"; rm -rf "$t"; return 0; }; sleep $((n * ${CHO:-5})); done
  echo "Không đăng được bảng, bảng cũ vẫn còn nguyên"; exit 1
}

"$1"

#!/usr/bin/env bash
# Thử cong-cu/kho.sh với GitHub giả (một kho git trên đĩa và một lệnh gh giả).
set -euo pipefail
R=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; mkdir -p "$T/bin" "$T/kho"; export KHO="$T/kho" CHO=0
cat > "$T/bin/gh" <<'GH'
#!/usr/bin/env bash
[ -z "${HONG:-}" ] || { echo "dial tcp: connection refused" >&2; exit 1; }
[ "$2" = create ] && { touch "$KHO/.co"; exit; }
[ -e "$KHO/.co" ] || { echo "release not found" >&2; exit 1; }
case $2 in
  view) ls -t --time-style=full-iso "$KHO";;
  upload) cp "$4" "$KHO/$4"; touch -d "+${DEM:-0} seconds" "$KHO/$4";;
  download) cp "$KHO/$5" "$7";;
esac
GH
chmod +x "$T/bin/gh"; export PATH="$T/bin:$PATH" GIT_CONFIG_GLOBAL="$T/gc" GIT_CONFIG_NOSYSTEM=1; git config --global user.name t; git config --global user.email t@example.invalid; git config --global init.defaultBranch main
git init -q --bare "$T/xa.git"; mkdir "$T/a"; cp -r "$R/cong-cu" "$R/web" "$T/a/"; cd "$T/a"; git init -q; git remote add origin "$T/xa.git"; git add -A; git commit -qm 1; git push -q origin main
dung() { echo "HỎNG: $1"; exit 1; }
so() { python3 -I -c "import sqlite3; print(sqlite3.connect('du-lieu/kho.db').execute('select max(n) from t').fetchone()[0])"; }
ghi() { python3 -I -c "import sqlite3; c = sqlite3.connect('du-lieu/kho.db'); c.execute('create table if not exists t(n)'); c.execute('insert into t values($1)'); c.commit()"; }
bash cong-cu/kho.sh lay > log; grep -q "bắt đầu từ đầu" log || dung "lần đầu"
ghi 1; bash cong-cu/kho.sh luu > log; grep -q "Chưa có bảng" log || dung "chưa có bảng thì không đăng"; ! git ls-remote --exit-code origin du-lieu >/dev/null || dung "đăng bảng rỗng"
echo '{"videos":[1]}' > du-lieu/bang.json; mkdir -p du-lieu/video; echo '{}' > du-lieu/video/x.json; ghi 2; DEM=5 bash cong-cu/kho.sh luu > log; grep -q "Đã đăng" log || dung "đăng bảng"
git fetch -q origin du-lieu; ds=$(git ls-tree -r --name-only FETCH_HEAD | sort | tr '\n' ' '); [ "$ds" = ".nojekyll bang.json index.html video/x.json " ] || dung "nhánh du-lieu có: $ds"
rm -rf du-lieu; bash cong-cu/kho.sh lay > log; [ "$(so)" = 2 ] || dung "lấy lại kho"; [ -e du-lieu/video/x.json ] || dung "lấy lại JSON"
echo hong > "$KHO/kho-9.db.gz"; touch -d "+60 seconds" "$KHO/kho-9.db.gz"; rm -rf du-lieu; bash cong-cu/kho.sh lay > log; grep -q "kho-9.db.gz bị hỏng" log && [ "$(so)" = 2 ] || dung "bản mới nhất hỏng thì dùng bản trước"
for f in "$KHO"/kho-?.db.gz; do echo hong > "$f"; done; rm -rf du-lieu; ! bash cong-cu/kho.sh lay > log || dung "hỏng hết thì phải dừng"
rm -rf du-lieu; ! HONG=1 bash cong-cu/kho.sh lay > log 2>&1 || dung "mất mạng thì phải dừng, không được bắt đầu lại từ đầu"
# Mỗi ngày chạy cùng một giờ: bốn lượt liền phải nằm ở bốn ô khác nhau, lượt thứ năm thay ô cũ nhất
rm -f "$KHO"/kho-?.db.gz; mkdir -p du-lieu; rm -f du-lieu/kho.db; echo '{"videos":[1]}' > du-lieu/bang.json
trong() { gunzip -c "$1" > "$T/x.db"; python3 -I -c "import sqlite3; print(sqlite3.connect('$T/x.db').execute('select max(n) from t').fetchone()[0])"; }
for n in 1 2 3 4 5 6; do ghi $n; DEM=$((n * 10)) bash cong-cu/kho.sh luu > log; done; co=$(for f in "$KHO"/kho-?.db.gz; do trong "$f"; done | sort | tr '\n' ' '); [ "$co" = "3 4 5 6 " ] || dung "bốn ô phải giữ bốn lượt gần nhất, lại là: $co"
echo "Kho dữ liệu: 9 phép thử đạt"

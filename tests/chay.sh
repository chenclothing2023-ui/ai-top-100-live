#!/usr/bin/env bash
# Chạy mọi bài thử cùng lúc, mỗi nhóm một tiến trình. Nhóm nào hỏng thì in ra và trả về lỗi.
cd "$(dirname "$0")/.."; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; hong=0; declare -A viec
for n in tests.test_tinh tests.test_bang.{Board,Saving,Titles,Judging,Others,Hourly}; do timeout 300 python3 -W ignore -m unittest "$n" > "$T/$n" 2>&1 & viec[$!]=$n; done
bash tests/thu_kho.sh > "$T/kho" 2>&1 & viec[$!]=kho
for p in "${!viec[@]}"; do wait "$p" && echo "đạt: ${viec[$p]}, $(grep -E '^Ran|phép thử' "$T/${viec[$p]}")" || { hong=1; echo "HỎNG: ${viec[$p]}"; cat "$T/${viec[$p]}"; }; done
exit $hong

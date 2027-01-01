# AI TOP 100 LIVE: máy chủ xếp hạng

Mỗi giờ một lần, chương trình này tìm video AI mới trên YouTube, để AI xem lướt vài đoạn ngắn rồi chấm điểm, tự đo xem điểm đã đủ chắc chưa, rồi xếp hạng lại.
Bảng được đăng thành tệp JSON ở nhánh `du-lieu`; app Xem Song Ngữ và trang web đọc từ đó.

Chạy trên GitHub Actions nên không cần mở app, không cần bật máy tính. Python 3.12 trở lên, không cần cài thêm thư viện nào.

## Đưa vào hoạt động

1. Đặt mã này vào một kho GitHub **công khai**. Kho công khai được chạy Actions miễn phí và cho app đọc bảng mà không cần đăng nhập; kho riêng tư chỉ có 2.000 phút miễn phí mỗi tháng, không đủ cho 24 lượt mỗi ngày.
2. Lấy hai khoá:
   - **Gemini**: vào https://aistudio.google.com/apikey, tạo khoá trong một dự án mới. Đừng dùng chung dự án với khoá dịch trong app, vì hai bên sẽ ăn lượt của nhau.
   - **YouTube Data API v3**: vào https://console.cloud.google.com, chọn dự án, mở APIs & Services, Library, bật "YouTube Data API v3", rồi Credentials, Create credentials, API key. Giới hạn khoá chỉ dùng cho YouTube Data API v3.
3. Trong kho: Settings, Secrets and variables, Actions, New repository secret. Thêm `GEMINI_API_KEY` và `YOUTUBE_API_KEY`. GitHub mã hoá hai khoá này; chúng không nằm trong mã, trong app hay trong bảng.
4. Mở thẻ Actions, chọn "Cập nhật AI TOP 100", bấm Run workflow cho lượt đầu. Từ đó máy tự chạy.
5. Trong app: Cài đặt, AI TOP 100 LIVE, Máy chủ xếp hạng, nhập `tên/kho`.

Trang web cho máy tính (không bắt buộc): Settings, Pages, Deploy from a branch, chọn nhánh `du-lieu`.

## Một lượt làm gì

| Bước | Tệp | Việc |
|---|---|---|
| Tìm | `top100/youtube.py` | Hỏi API chính thức của YouTube: các kênh trong `cau_hinh.json`, cộng hai câu tìm kiếm mỗi giờ: một câu theo chủ đề hoặc theo hướng dẫn, mẹo, skill, repo (luân phiên), một câu tìm phỏng vấn của một người nổi tiếng về AI (luân phiên). Cứ hai lần tìm video mới thì một lần tìm video cũ hơn |
| Sàng lọc | `top100/run.py` `triage` | AI đoán theo tiêu đề và mô tả, 30 video một câu hỏi. Đây chỉ là "đánh giá sơ bộ", không phải điểm |
| Tự học | `top100/learn.py` | Học lại từ mọi lượt chấm đã có, chạy ngay trên máy chủ, không tốn token: đoán video nào có cơ hội vào bảng, và điểm nào đã đủ chắc |
| Chấm | `top100/judge.py`, `top100/run.py` `watch`, `top100/gemini.py` | Gemini xem một đoạn 45 giây của mỗi video qua đường dẫn YouTube (cách Google cho phép), năm video một câu hỏi, nhiều câu cùng lúc. Điểm nào chưa đủ chắc thì chấm thêm lượt nữa |
| Tính điểm | `top100/scoring.py` | Gộp các lượt và áp công thức, không cần AI |
| Xếp hạng | `top100/ranking.py`, `run.py` `rank` | Bỏ trùng, xử lý đồng điểm, tính biến động 1 giờ, 24 giờ, 7 ngày, 30 ngày |
| Đấu trường | `top100/arena.py`, `top100/elo.py` | Khoảng 200 video đấu từng cặp, xếp hạng bằng Elo. Xem mục [Đấu trường AI](#đấu-trường-ai) |
| Soát và đăng | `run.py` `sane`, `top100/publish.py`, `cong-cu/kho.sh` | Bảng có gì lạ thì không đăng, giữ bảng cũ |

### Điểm

    Q = 0,25A + 0,20K + 0,15I + 0,10N + 0,10U + 0,10E + 0,05T + 0,05O
    R = MAX(0, MIN(100, 0,7Q + 0,1F + 0,1M + 0,1H − P))

### Lõi chấm: nhanh, ít token, và biết khi nào mình chưa chắc

**Một lượt chấm** là một đoạn 45 giây cộng tiêu đề và mô tả đã rút gọn. AI ghi nhận xét trước rồi mới cho tám điểm. Mỗi video có thể có một tới năm lượt, các lượt cố ý khác nhau: đoạn khác, mô hình khác, đứng cạnh những video khác, và không thấy điểm của lượt trước. Đoạn xem chọn theo mục lục trong mô tả (nếu có), tránh phần chào hỏi và quảng cáo.

**Điểm** là trung bình các lượt; có lượt lệch nhau quá 10 điểm thì lấy lượt ở giữa; từ bốn lượt thì bỏ cao nhất và thấp nhất. Lỗi (nội dung khác tiêu đề, quảng cáo quá nhiều…) chỉ bị trừ khi ít nhất hai lượt cùng nêu, và chỉ trừ một nửa mức tối đa.

**Độ tin cậy** là xác suất điểm hiện ra cách ý chung của các giám khảo AI không quá 5 điểm. Từ 70 % trở lên mới vào bảng. Nó tính từ ba thứ đo được: số lượt, các lượt lệch nhau bao nhiêu, và điểm có khớp với điều máy đoán trước hay không. Dưới mức đó thì chấm thêm ngay trong cùng lượt chạy, tối đa năm lượt; hai lượt lệch nhau quá 10 điểm thì lượt thứ ba dùng mô hình tốt hơn.

**Tự học** (`top100/learn.py`) sau mỗi đợt chấm:

- *Thói quen của từng giám khảo*: mô hình nào hay cho cao hay thấp hơn thì được chỉnh lại.
- *Sai số của một lượt chấm*: đo từ những video có nhiều lượt. Mỗi giờ soát lại hai video trong bảng để con số này luôn là số thật.
- *Học trò*: một phép hồi quy nhỏ đoán trước điểm từ kênh, chủ đề, độ dài, kết quả sàng tiêu đề… Nó **không** cho điểm, chỉ quyết định nên tốn token vào đâu. Đoán càng sát thì càng nhiều video chỉ cần một lượt, và video gần như chắc không vào được bảng (dưới 10 % cơ hội) thì khỏi xem. Trong số bị bỏ, thỉnh thoảng vẫn xem vài video để biết nó có chê nhầm không. Sai số của nó luôn đo trên video nó chưa thấy khi học.

**Chia hạn mức:** khoá miễn phí cho xem 8 giờ video mỗi ngày, tức khoảng 620 lượt chấm. Phần này được rải đều cho các giờ còn lại trong ngày; khi bảng chính chưa đủ 100 video thì mỗi giờ được dùng nhiều gấp ba. Không đủ cho mọi việc thì chia đôi: một nửa soát và chấm thêm video cũ, một nửa xem video mới. Các nhóm video lẻ được gộp lại thành lô năm để khỏi trả tiền lời dặn nhiều lần.

Số đo từng lượt chạy nằm ở mục `learn` trong `bang.json`, app và trang web đều hiện.

**Độ tin cậy này không phải gì:** nó cho biết các mô hình AI (cùng một hãng) có thống nhất với nhau hay không, chứ không chứng minh video nói đúng sự thật, và chưa được so với điểm của người thật. Máy chủ không còn đối chiếu với nguồn ngoài; đó là cái giá của việc chấm nhanh và ít token.

### Số đo thật ngày 31/12/2026

60 video, khoá miễn phí, cùng một nhóm video cho mọi cách:

| Cách chấm | Token mỗi video (vào + ra + suy nghĩ) | 60 video mất |
|---|---|---|
| **Đoạn 45 giây, 5 video một câu, 3.5 Flash Lite** (đang dùng, lượt đầu) | 1.697 + 198 + 0 | 64 giây |
| **Đoạn 45 giây, 5 video một câu, 3.1 Flash Lite** (đang dùng, lượt sau) | 1.681 + 140 + 134 | 55 giây |
| Đoạn 20 giây, 5 video một câu | 896 + 133 + 0 | 64 giây |
| Chỉ đọc tiêu đề và mô tả, 5 video một câu | 260 + 136 + 0 | 61 giây |
| Chỉ đọc tiêu đề và mô tả, 10 video một câu | 212 + 137 + 0 | 54 giây |
| Chỉ đọc tiêu đề và mô tả, mỗi câu một video | 642 + 150 + 0 | 297 giây |
| Xem trọn video (6 video, dài 3 tới 15 phút) | khoảng 19.400 + 150 + 0 | chưa đo cả nhóm |

Hỏi năm video một câu nhanh gần gấp năm và phần chữ rẻ bằng một nửa so với hỏi từng video. Lên mười video chỉ bớt thêm khoảng 47 token mỗi video, trong khi điểm dễ dính vào video đứng cạnh hơn, nên dừng ở năm.
Đoạn 20 giây rẻ hơn gần một nửa, nhưng **chưa có số liệu** cho thấy nó đáng tin bằng đoạn 45 giây nên chưa dùng. Sai số của một lượt chấm được đo liên tục khi chạy thật (`learn.noise`).

### Dựa trên những bài nghiên cứu nào

| Ý dùng ở đây | Bài |
|---|---|
| Nhiều mô hình nhỏ chấm rồi gộp lại, thay cho một mô hình lớn | [Replacing Judges with Juries](https://arxiv.org/abs/2404.18796) |
| Chỉ hỏi thêm khi chưa đủ chắc | [Trust or Escalate](https://arxiv.org/abs/2407.18370), [Adaptive-Consistency](https://arxiv.org/abs/2305.11860) |
| Chấm theo lô nhỏ, mỗi lượt xáo lại lô | [BatchEval](https://arxiv.org/abs/2401.00437), [Judged in Company](https://arxiv.org/abs/2610.40241) |
| Các giám khảo AI hay sai giống nhau, thêm lượt không có nghĩa là thêm bằng chứng | [Nine Judges, Two Effective Votes](https://arxiv.org/abs/2605.29800) |
| Nhận xét trước, cho điểm sau | [Large Language Models are not Fair Evaluators](https://arxiv.org/abs/2305.17926) |
| Dùng phép đoán rẻ kết hợp với ít lượt đo để có khoảng sai số | [AutoEval Done Right](https://arxiv.org/abs/2403.07008) |
| Chọn đoạn hay thay vì lấy đều | [From Frames to Clips](https://arxiv.org/abs/2510.02262) |

### Sức hút H: lượt xem, bình luận, người xem trực tiếp

- H từ 0 tới 100, tính theo bậc mười từ số công khai của YouTube, lấy lại mỗi giờ. Lượt xem chiếm một nửa (nửa theo tổng, nửa theo mỗi ngày, để video mới không thua thiệt), bình luận một phần tư, số người xem trực tiếp cùng lúc một phần tư. Con số nào không có thì chia lại cho các con số còn lại. Không có số nào thì phần của H lấy theo Q, không lợi cũng không thiệt.
- YouTube chỉ cho biết số người xem trực tiếp trong lúc đang phát, nên máy đo mỗi giờ khi buổi phát còn diễn ra và giữ mức cao nhất. Buổi nào phát xong thì vào hàng chờ chấm như video thường. Buổi phát xong trước khi máy tìm thấy thì không có con số này.
- H chỉ chiếm 10 % (`popularity.weight` trong `cau_hinh.json`, đặt 0 là tắt và quay về 0,8Q). Nó không chạm vào Q hay độ tin cậy.
- **Rủi ro cần biết:** quy định dành cho nhà phát triển của YouTube không cho dùng số liệu API như lượt xem để tạo ra điểm số mới, trừ khi được YouTube duyệt riêng. Chủ kho đã biết và chọn dùng. Nếu YouTube nhắc nhở thì đặt `popularity.weight` về 0. Trang web ghi rõ đây là điểm của AI TOP 100 LIVE, không phải của YouTube.

### Phỏng vấn, hướng dẫn, mẹo, skill, repo

- Các câu tìm kiếm mỗi giờ luân phiên giữa chủ đề, hướng dẫn (`howto`) và phỏng vấn (`people`). Điểm chất lượng chấm như mọi video khác: khách nổi tiếng không được cộng điểm. Riêng M (mức hợp với bạn, 10 % điểm) có tính người, hãng và chủ đề trong `interests`.
- Repo chỉ hiện khi README của nó có thật trên GitHub. README là lời của chính tác giả; máy chủ **không** kiểm tra repo có tốt hay có mã độc không.

## Đấu trường AI

Một bảng thứ hai, tách khỏi TOP 100 LIVE: video không được cho điểm riêng mà **đấu từng cặp**. Gemini chỉ làm trọng tài, trả về A, B hoặc T (ngang nhau) cho từng tiêu chí. Mọi phép tính nằm ở `top100/elo.py`, không nhờ AI.

**Hồ sơ.** Mỗi video được đọc một lần thành hồ sơ ngắn bằng tiếng Anh (chủ đề, luận điểm, bằng chứng kèm mốc giờ, điểm mới, giá trị thực tế, hạn chế), tối đa 500 token. Phần bằng chứng có thể kèm nhận xét cũ bằng tiếng Việt. Mọi trận sau chỉ đọc hồ sơ. Video đã được bảng chính xem từ 90 giây trở lên thì hồ sơ đầu tiên viết từ các nhận xét cũ, không tốn thời lượng video; khi dư thời lượng thì máy xem thật ba đoạn 30 giây rồi viết lại. Video không nói tiếng Anh, không nói về AI, đăng lại của người khác hoặc trùng nội dung bị loại. Không giới hạn ngày đăng: cứ hai giờ có một câu tìm kiếm riêng cho đấu trường, luân phiên giữa mới và cũ.

**Thể thức Thụy Sĩ.** Mỗi giải bốn vòng. Vòng đầu ghép video có Elo gần nhau, từ vòng hai ghép video cùng điểm. Thắng 1, hoà 0,5, thua 0 nhưng vẫn đấu tiếp. Không gặp lại đối thủ trong cùng giải. Lẻ người thì một video được miễn đấu, có điểm Swiss, Elo giữ nguyên. Xong cả vòng mới ghép vòng sau. Sang giải mới điểm Swiss về 0, Elo giữ nguyên.

**Một trận:**

    Điểm        = tổng (trọng số × phiếu), phiếu là 1 (hơn), 0,5 (ngang), 0 (kém)
    Hệ số       = 0,6 + 0,4 ÷ (1 + số ngày tuổi ÷ 30)        tính lại ở mỗi trận
    Chung cuộc A = 100 × ĐiểmA × HệsốA ÷ (ĐiểmA × HệsốA + ĐiểmB × HệsốB)
    Hơn từ 10 điểm là thắng, dưới 10 là hoà
    Elo mới     = Elo cũ + 32 × (kết quả − 1 ÷ (1 + 10^((Elo đối thủ − Elo mình) ÷ 400)))

Hai video ngang nhau về nội dung thì video mới thắng nhờ hệ số thời gian: video một năm tuổi phải được khoảng 57 % số điểm nội dung mới hoà, và khoảng 66 % mới thắng video vừa đăng.

**Trọng số.** Độ chính xác 24, hữu ích 16, chiều sâu 12, tính mới 12, còn giá trị hiện tại 8, rõ ràng 8, lượt xem 5, lượt thích 6, lượt không thích 4, bình luận 5. Quy định cho nhà phát triển của YouTube không cho dùng số liệu API để tạo điểm số mới nếu chưa được duyệt riêng, nên `engagement` đang tắt: các con số này chỉ hiện để tham khảo, 20 % của chúng chia lại cho sáu tiêu chí nội dung (thành 30, 20, 15, 15, 10, 10). YouTube không còn công khai lượt không thích, nên mục ấy luôn để trống.

**Giữ kết quả đáng tin:**

- Thứ tự hai video trong câu hỏi được bốc thăm. Trọng tài phải nêu bằng chứng và lý do trước rồi mới chọn A, B, T.
- Trọng tài thứ hai (mô hình khác, đảo thứ tự) chấm lại 7 % số trận ngẫu nhiên, và các trận sát nhau, thiếu hay mâu thuẫn bằng chứng, hoặc quanh hạng 100. Hai lần chấm được lấy trung bình. Lời giải thích đăng lên là của trọng tài có kết luận trùng với kết quả; hai bên trái ngược thành ra hoà thì ghi rõ là họ không cùng kết luận.
- Số bằng chứng không có trong hồ sơ thì bị bỏ; lời giải thích có con số mà hồ sơ không có thì không dùng. Không đủ bằng chứng thì hoãn, hỏi lại; vẫn không đủ thì bỏ trận, Elo giữ nguyên.
- Mỗi trận chỉ được cộng Elo một lần, trong một lần ghi. Trước khi đăng, máy tính lại Elo của mọi video từ nhật ký trận; lệch là không đăng.
- Đủ 10 trận mới có thứ hạng chính thức. Không có trận mới thì không có biến động thứ hạng.

**Hạn mức miễn phí.** 500 câu hỏi mỗi ngày: 20 % lập hồ sơ, 60 % thi đấu, 20 % chấm lại (lúc kho chưa đủ 200 video thì 45, 40, 15). Gần hết thì thôi lập hồ sơ mới, dành cho các trận quanh hạng 100. Máy đọc hạn mức thật trong lời từ chối của Google rồi tự giữ dưới mức ấy; hết thì dừng, giờ sau đấu tiếp đúng trận đang dở. Máy không bao giờ tự chuyển sang gói trả phí; nếu Google báo khoá thuộc gói trả phí thì mọi câu hỏi AI dừng hẳn.

**Đo thật ngày 31/12/2026.** 72 cặp hồ sơ thật, mỗi cặp hỏi theo cả hai thứ tự, Gemini 3.1 Flash Lite, chín trận mỗi câu:

| Cách hỏi | Token mỗi trận | Đảo thứ tự thì kết quả trái ngược | Tương quan hai lần chấm |
|---|---|---|---|
| Chọn A, B, T trước, lý do sau | khoảng 620 | 25 % | 0,44 và 0,51 |
| **Bằng chứng và lý do trước, chọn sau** (đang dùng) | khoảng 605 | 11 % | 0,79 và 0,76 |

Với 36 cặp có Elo sát nhau, là loại trận khó nhất, tỉ lệ trái ngược của cách đang dùng vẫn là 24 %. Vì vậy một trận đơn lẻ chưa nói lên nhiều; thứ hạng chỉ đáng tin sau nhiều trận. Con số này cho biết trọng tài AI có nhất quán không, **không** chứng minh nó đúng: kết quả chưa được so với người thật. Khi chạy thật, `monitor.judge` trong `dau-truong.json` đo liên tục.

Dựa trên: [Elo và thể thức Thụy Sĩ cho giám khảo AI](https://arxiv.org/abs/2402.06782), [thứ tự trước sau làm lệch giám khảo AI](https://arxiv.org/abs/2406.07791), [thắng thua giữa ba bên có thể xoay vòng](https://arxiv.org/abs/2502.14074), [bốn vòng Thụy Sĩ thay cho đấu vòng tròn](https://arxiv.org/abs/2601.20330).

**Chỉnh:** mọi con số ở trên nằm trong mục `arena` của `cau_hinh.json`; cấu hình vô lý thì máy báo lỗi chứ không chạy.

| Mục | Nghĩa |
|---|---|
| `on` | Bật, tắt đấu trường. Bảng TOP 100 LIVE không bị ảnh hưởng |
| `season` | Tăng số này là mở mùa mới: mọi video về Elo khởi đầu, xoá các trận cũ, giữ hồ sơ |
| `pool`, `leaders`, `rounds`, `official` | Số video thi đấu, số hạng chính thức, số vòng mỗi giải, số trận tối thiểu |
| `elo`, `k`, `win`, `bye` | Elo khởi đầu, hệ số K, mức chênh để thắng, điểm Swiss khi miễn đấu |
| `weights`, `engagement`, `time` | Trọng số, có tính số liệu tương tác hay không, hệ số thời gian |
| `profile` | Số đoạn, số giây mỗi đoạn, số video mỗi câu hỏi, độ dài hồ sơ, `fresh` số video mới mỗi giờ khi kho đã đủ |
| `batch` | Số trận mỗi câu hỏi; máy tự tăng giảm trong khoảng này theo chất lượng câu trả lời |
| `budget`, `budget_build`, `calls_per_day`, `video_share`, `video_share_build` | Chia hạn mức |
| `recheck` | Trận nào được chấm lại |
| `seats` | Chỗ dành cho nhóm thách đấu: sát ngưỡng, mới, cũ quay lại |

## Giới hạn cần biết

- **Hạn mức miễn phí.** Loại miễn phí của Gemini xem tối đa 8 giờ video YouTube mỗi ngày; `cau_hinh.json` để mức 7 giờ 45 phút, bằng khoảng 620 lượt chấm 45 giây. Số video không bị ép cho đủ 100.
- **Giờ chạy có thể trễ.** GitHub không bảo đảm chạy đúng phút. Lịch đặt ba mốc mỗi giờ để bù; mốc nào chưa đủ giờ thì tự bỏ qua. Nếu cần đúng giờ tuyệt đối thì phải thuê máy chủ riêng và chạy cùng lệnh bằng cron.
- **AI vẫn có thể sai.** AI chỉ xem vài đoạn ngắn và không đối chiếu nguồn ngoài. Trang chi tiết ghi rõ đã xem đoạn nào để bạn tự kiểm tra.
- Khoá miễn phí của Gemini: Google có thể dùng nội dung gửi lên để cải thiện sản phẩm. Ở đây chỉ gửi video công khai và lời dặn chấm điểm.

## Chỉnh

`cau_hinh.json`: `channels` (kênh theo dõi), `queries` (câu tìm theo chủ đề), `howto` (câu tìm hướng dẫn, mẹo, skill, repo), `people` (người nổi tiếng cần tìm phỏng vấn, cộng với người trong `interests`), `interests` (sở thích, dùng cho M), `popularity` (tỉ trọng của sức hút và từng con số), `core` (lõi chấm: `seconds` số giây mỗi đoạn, `batch` số video mỗi câu hỏi, `fresh` số video mới mỗi giờ khi bảng đã đầy, `looks` số lượt tối đa mỗi video, `waves` số đợt nối nhau, `audit` số video soát lại mỗi giờ, `noise` phương sai ban đầu của một lượt chấm), `live` (câu tìm buổi đang phát trực tiếp), `limits` (mức dùng tối đa mỗi ngày).
`arena` (đấu trường) xem ở mục trên.
Máy chủ chỉ dùng gói miễn phí: gặp khoá thuộc gói trả phí thì tự dừng gọi AI, để không bao giờ phát sinh tiền ngoài ý muốn.

## Lưu trữ và sự cố

- Kho điểm và lịch sử là một tệp SQLite, cất ở mục phát hành `kho`, bốn bản xoay vòng. Đừng xoá mục này: mất nó là mất lịch sử hạng.
- Lượt hỏng: bảng cũ còn nguyên, `trang-thai.json` ghi lý do, app và trang web báo cho người xem. Chi tiết nằm ở nhật ký trong thẻ Actions, khoá đã được che.
- Không chạy chồng: có khoá trong kho dữ liệu và `concurrency` của Actions.

## Kiểm thử

    python3 -W ignore -m unittest tests.test_all tests.test_arena   # YouTube, Gemini và GitHub đều là bản giả, không tốn lượt nào
    bash tests/thu_kho.sh                          # cất và lấy kho, kể cả khi mất mạng hay kho hỏng
    python3 -W ignore -m tests.mau <thư mục>       # sinh bảng mẫu để xem thử trang web, app cũng dùng nó làm dữ liệu kiểm thử; thêm chữ dau-truong để có đấu trường mẫu

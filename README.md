# AI TOP 10: máy chủ xếp hạng

Mỗi giờ một lần, chương trình này tìm trên YouTube các buổi phỏng vấn với **những người nổi tiếng trong ngành AI** và **người của OpenAI, Anthropic, xAI (Grok), Google (Gemini)**, để AI xem vài đoạn ngắn rồi chấm điểm, và giữ lại **10 buổi** đáng xem nhất.
Bảng được đăng thành tệp JSON ở nhánh `du-lieu`; app Xem Song Ngữ và trang web đọc từ đó.

Chạy trên GitHub Actions nên không cần mở app, không cần bật máy tính. Python 3.12 trở lên, không cần cài thêm thư viện nào. (Tên kho còn chữ "top-100" vì app đang đọc theo địa chỉ này.)

## Đưa vào hoạt động

1. Đặt mã này vào một kho GitHub **công khai**: được chạy Actions miễn phí và cho app đọc bảng mà không cần đăng nhập.
2. Lấy hai khoá:
   - **Gemini**: vào https://aistudio.google.com/apikey, tạo khoá. Tốt nhất là tạo trong một dự án riêng, không chung với khoá dịch phim trong app: hai dự án thì hai phần miễn phí, không ai lấy lượt của ai.
   - **YouTube Data API v3**: vào https://console.cloud.google.com, chọn dự án, mở APIs & Services, Library, bật "YouTube Data API v3", rồi Credentials, Create credentials, API key. Giới hạn khoá chỉ dùng cho YouTube Data API v3.
3. Trong kho: Settings, Secrets and variables, Actions, New repository secret. Thêm `GEMINI_API_KEY` và `YOUTUBE_API_KEY`. GitHub mã hoá hai khoá này; chúng không nằm trong mã, trong app hay trong bảng.
4. Mở thẻ Actions, chọn "Cập nhật AI TOP 10", bấm Run workflow cho lượt đầu. Từ đó máy tự chạy.

Trang web cho máy tính (không bắt buộc): Settings, Pages, Deploy from a branch, chọn nhánh `du-lieu`.

## Chia token: 80 % dịch phim, 20 % TOP 10

Mục `token` trong `cau_hinh.json`: `all_per_day` là tổng token dự tính cho một ngày, `top10_share` là phần của bảng này. Với 300.000 và 0,2 thì TOP 10 được tối đa **60.000 token mỗi ngày**. Đây là trần cứng: chạm trần thì máy không hỏi AI nữa, bảng cũ vẫn hiện, sang ngày mới (15 giờ Việt Nam vào mùa đông, 14 giờ vào mùa hè) làm tiếp.

Hạn mức miễn phí của Google còn tính theo số câu hỏi. App dịch phim bằng các mô hình Flash-Lite, nên ở những mô hình ấy TOP 10 cũng chỉ được lấy 20 % số câu mỗi ngày và mỗi phút. Nhờ vậy dù hai khoá nằm chung một dự án thì phần dịch phim vẫn còn ít nhất 80 %.

Máy chủ không thấy được app đã dùng bao nhiêu token; nó chỉ giữ cho phần của mình không vượt mức.

**Những chỗ tiết kiệm:**

- Lọc người và công ty bằng cách so chữ trong tiêu đề và mô tả, không hỏi AI.
- Chỉ hỏi AI về tiêu đề chưa từng hỏi; bảng đã đủ 10 thì gom tiêu đề lại, 6 giờ hỏi một lần. Mỗi tiêu đề chỉ hỏi một lần trong đời.
- Một lượt chạy hỏi tối đa hai câu về tiêu đề (60 video, đông người xem hỏi trước). Còn đủ buổi hay đang chờ xem thì chưa hỏi thêm tiêu đề, để dành token cho việc xem và chấm.
- Chỉ xem video có từ 20 % cơ hội vào bảng. Buổi đăng lại ở kênh khác thì không chấm lần nữa.
- Không có gì mới thì cả lượt chạy không tốn token nào.

Trang web và app hiện số token hôm nay đã dùng; mục `token` trong `bang.json` có số của từng ngày.

## Một lượt làm gì

| Bước | Tệp | Việc |
|---|---|---|
| Tìm | `top100/youtube.py` | Hỏi API chính thức của YouTube: các kênh phỏng vấn trong `cau_hinh.json`, cộng vài câu tìm theo tên người và công ty, xoay vòng |
| Lọc người | `top100/guests.py` | Tiêu đề hay mô tả có tên người trong danh sách, hoặc tên một trong bốn công ty kèm dấu hiệu phỏng vấn. Không tốn token |
| Sàng tiêu đề | `run.py` `triage`, `judge.py` `sift_job` | AI đọc tiêu đề và mô tả, 30 video một câu: có phải buổi phỏng vấn trọn vẹn không, khách là ai, làm ở đâu. Đoạn cắt, video bàn tán về người khác, giọng AI giả thì loại |
| Chấm | `run.py` `watch`, `judge.py` `look_job` | Gemini xem một đoạn 45 giây của mỗi video, năm video một câu. Điểm chưa đủ chắc thì xem đoạn khác bằng mô hình khác, tối đa ba lượt |
| Tính điểm | `top100/scoring.py`, `top100/learn.py` | Gộp các lượt, áp công thức, tính độ tin cậy. Không cần AI |
| Chọn 10 | `top100/ranking.py` `choose` | Bỏ trùng, mỗi người tối đa 2 video, mỗi công ty ít nhất 1 chỗ nếu có buổi từ 50 điểm. Không đủ 10 thì để trống, không độn |
| Soát và đăng | `run.py` `sane`, `top100/publish.py`, `cong-cu/kho.sh` | Bảng có gì lạ thì không đăng, giữ bảng cũ |

### Điểm

    Q = 0,25A + 0,20K + 0,15I + 0,10N + 0,10U + 0,10E + 0,05T + 0,05O
    R = MAX(0, MIN(100, 0,7Q + 0,1F + 0,1M + 0,1H − P))

- **Q** chất lượng nội dung: đúng và có bằng chứng (A), chiều sâu (K), tầm quan trọng (I), điểm mới (N), dùng được vào việc (U, xét cho đúng người xem ghi ở `viewer`), giải thích cặn kẽ (E), không lan man (T), khách quan (O).
- **F** độ mới. **M** độ nổi bật của khách: người trong `stars` 100, người khác trong `people` 75, người khác của bốn công ty 50. **H** sức hút: lượt xem, bình luận, người xem trực tiếp. **P** điểm phạt khi ít nhất hai lượt cùng nêu lỗi.
- **Độ tin cậy** là xác suất điểm hiện ra cách ý chung của các giám khảo AI không quá 5 điểm; từ 70 % mới vào bảng. Nó cho biết các mô hình AI (cùng một hãng) có thống nhất với nhau không, **không** chứng minh người trong video nói đúng, và chưa được so với điểm của người thật.
- **Rủi ro cần biết:** quy định dành cho nhà phát triển của YouTube không cho dùng số liệu API như lượt xem để tạo ra điểm số mới, trừ khi được duyệt riêng. Chủ kho đã biết và chọn dùng, ở mức 10 %. Nếu YouTube nhắc nhở thì đặt `popularity.weight` về 0.

## Chỉnh `cau_hinh.json`

| Mục | Nghĩa |
|---|---|
| `token` | Chia token, xem ở trên |
| `viewer` | Người xem là ai, để AI viết lời nhận xét và mục "Bạn dùng được gì" cho hợp |
| `board` | `size` số video, `same_person` tối đa mấy video một người, `each_company` mỗi công ty giữ mấy chỗ, `least` điểm tối thiểu để được giữ chỗ |
| `companies`, `people`, `stars` | Công ty, người theo công ty, và nhóm nổi bật nhất (phải có tên trong `people`). Đổi danh sách thì bảng đổi ở lượt sau mà không hỏi lại AI về video đã biết |
| `channels`, `queries`, `searches_per_run`, `searches_when_short` | Nơi tìm và số câu tìm mỗi giờ (bảng còn thiếu thì tìm nhiều hơn) |
| `max_age_days`, `min_seconds`, `max_seconds`, `languages` | Giới hạn của một buổi phỏng vấn |
| `core` | `seconds` số giây mỗi đoạn, `batch` số video mỗi câu, `fresh` số buổi mới tối đa mỗi giờ, `looks` số lượt tối đa mỗi buổi, `chance` cơ hội tối thiểu để được xem |
| `limits` | Mức dùng tối đa mỗi ngày của YouTube và Gemini |

Máy chủ chỉ dùng gói miễn phí: gặp khoá thuộc gói trả phí thì tự dừng gọi AI, để không bao giờ phát sinh tiền ngoài ý muốn.

## Giới hạn cần biết

- **AI có thể sai.** Nó chỉ xem một tới ba đoạn ngắn và không đối chiếu nguồn ngoài. Trang chi tiết ghi rõ đã xem đoạn nào để bạn tự kiểm tra.
- **Giờ chạy có thể trễ.** GitHub không bảo đảm chạy đúng phút. Lịch đặt ba mốc mỗi giờ để bù; mốc nào chưa đủ giờ thì tự bỏ qua.
- Khoá miễn phí của Gemini: Google có thể dùng nội dung gửi lên để cải thiện sản phẩm. Ở đây chỉ gửi video công khai và lời dặn chấm điểm.

## Lưu trữ và sự cố

- Kho điểm và lịch sử là một tệp SQLite, cất ở mục phát hành `kho`, bốn bản xoay vòng. Đừng xoá mục này: mất nó là mất lịch sử hạng.
- Lượt hỏng: bảng cũ còn nguyên, `trang-thai.json` ghi lý do, app và trang web báo cho người xem. Chi tiết nằm ở nhật ký trong thẻ Actions, khoá đã được che.
- Không chạy chồng: có khoá trong kho dữ liệu và `concurrency` của Actions.

## Kiểm thử

    bash tests/chay.sh                          # mọi bài thử chạy cùng lúc; YouTube, Gemini và GitHub đều là bản giả, không tốn lượt nào
    python3 -W ignore -m tests.mau <thư mục>    # sinh bảng mẫu để xem thử trang web; app cũng dùng nó làm dữ liệu kiểm thử

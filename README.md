# AI TOP 10: máy chủ xếp hạng

Mỗi ngày một lần, chương trình này tìm trên YouTube các buổi phỏng vấn với **những người nổi tiếng trong ngành AI** và **người của OpenAI, Anthropic, xAI (Grok), Google (Gemini)**, để AI đọc tiêu đề, xem vài đoạn ngắn rồi chấm điểm, và giữ lại **10 buổi** đáng xem nhất.
Bảng được đăng thành tệp JSON ở nhánh `du-lieu`; app Xem Song Ngữ và trang web đọc từ đó.

Chạy trên GitHub Actions nên không cần mở app, không cần bật máy tính. Python 3.12 trở lên, không cần cài thêm thư viện nào. (Tên kho còn chữ "top-100" vì app đang đọc theo địa chỉ này.)

## Đưa vào hoạt động

1. Đặt mã này vào một kho GitHub **công khai**: được chạy Actions miễn phí và cho app đọc bảng mà không cần đăng nhập.
2. Lấy hai khoá:
   - **Gemini**: vào https://aistudio.google.com/apikey, tạo khoá. Tốt nhất là tạo trong một dự án riêng, không chung với khoá dịch phim trong app: hai dự án thì hai phần miễn phí, không ai lấy lượt của ai.
   - **YouTube Data API v3**: vào https://console.cloud.google.com, chọn dự án, mở APIs & Services, Library, bật "YouTube Data API v3", rồi Credentials, Create credentials, API key. Giới hạn khoá chỉ dùng cho YouTube Data API v3.
3. Trong kho: Settings, Secrets and variables, Actions, New repository secret. Thêm `GEMINI_API_KEY` và `YOUTUBE_API_KEY`. GitHub mã hoá hai khoá này; chúng không nằm trong mã, trong app hay trong bảng.
4. Mở thẻ Actions, chọn "Cập nhật AI TOP 10", bấm Run workflow cho lượt đầu. Từ đó máy tự chạy mỗi ngày một lần, sau 15:07 giờ Việt Nam. Muốn có bảng mới ngay thì bấm Run workflow thêm lần nữa.

Trang web cho máy tính (không bắt buộc): Settings, Pages, Deploy from a branch, chọn nhánh `du-lieu`.

## AI nào làm việc gì

Ưu tiên AI miễn phí **không phải Gemini**, để dành Gemini cho việc dịch phim. Bảng xếp hạng **không đợi Gemini**:

| Việc | Ai làm | Khi AI đó hết lượt hoặc hỏng |
|---|---|---|
| Đọc tiêu đề, mô tả: có phải phỏng vấn trọn vẹn không, khách là ai | AI miễn phí khác (`top100/free.py`) | Đọc dở thì phần còn lại chờ hôm sau. Cả lượt không AI nào đọc thì Gemini làm thay ngay, theo luật tiết kiệm ở dưới, vì mỗi ngày chỉ có một lượt |
| Chấm thử từ chữ | AI miễn phí khác | Học trò đoán bằng những dấu hiệu còn lại |
| Xếp hạng | Học trò (`top100/learn.py`), chạy ngay trên máy chủ, không tốn token | Không cần AI nào |
| Xem một đoạn 30 giây của buổi **đang đứng trong bảng** để chỉnh điểm, xem có đúng người thật không, viết nhận xét | Gemini | Buổi ấy vẫn ở trong bảng, ghi rõ "Chưa xem video", hôm sau xem tiếp |
| Xác nhận chính khách có mặt trả lời, và viết lời giới thiệu, cho buổi sắp vào bảng mà chưa được xem | AI miễn phí khác, đọc kỹ mô tả | Buổi ấy chờ hôm sau, buổi khác thế chỗ |

- AI khác được hỏi qua cổng Kilo, **không cần khoá**, nên không có gì để lộ và không có tài khoản nào để bị trừ tiền. Mỗi ngày máy đọc lại bảng giá, chỉ dùng mô hình trong `free_ai.models` đang ghi giá 0; câu trả lời nào báo có tính tiền thì mô hình đó bị ngừng ngay.
- Tiêu đề được nhận là phỏng vấn thì được đọc **hai lần** cạnh những video khác nhau; hai lần khác ý thì đọc lần thứ ba rồi theo số đông.
- Cổng Kilo cho mỗi địa chỉ mạng khoảng 200 câu một giờ, và máy của GitHub dùng chung địa chỉ với người khác, nên có lúc hết lượt sớm. Gặp vậy thì máy dừng ngay, hôm sau làm tiếp, không hỏi dồn. Một lượt hỏi tối đa 120 câu.
- Gói miễn phí có thể đổi, chậm hoặc mất bất cứ lúc nào. Mất hết thì bảng vẫn chạy, chỉ tốn Gemini hơn.

### Vì sao không cần đợi Gemini, và chỉ xem một lượt

Đo ngày 01/01/2027 trên 205 video đã chấm, 105 video được xem nhiều lần. So mỗi cách với các lượt xem khác của cùng video (bình phương sai số, đã trừ nhiễu, càng nhỏ càng tốt):

| Cách cho điểm | Sai số |
|---|---|
| Một lượt Gemini xem, đứng một mình | 60 |
| Học trò đoán, chưa ai xem | 11 |
| Một lượt xem ghép với điều học trò đoán | 9 |

Một lượt xem thường sai cỡ ±8 điểm, học trò cỡ ±4, nên trong điểm ghép học trò nặng hơn. Xem lại lần hai, lần ba gần như không làm điểm sát hơn. Mô phỏng theo đúng các con số ấy: luật cũ cần khoảng 60 lượt xem cho một bảng 10 buổi, luật mới khoảng 13, mà 10 buổi chọn ra không kém hơn.

Cần hiểu đúng: "sai số" ở đây là so với ý chung của các lượt Gemini, chưa phải so với người thật.

## Chia token: 80 % dịch phim, 20 % TOP 10

Mục `token` trong `cau_hinh.json`: `all_per_day` là tổng token dự tính cho một ngày, `top10_share` là phần của bảng này, chỉ tính token Gemini. Với 300.000 và 0,2 thì TOP 10 được tối đa **60.000 token mỗi ngày**. Đây là trần cứng: chạm trần thì máy không hỏi Gemini nữa, bảng cũ vẫn hiện, sang ngày mới (15 giờ Việt Nam vào mùa đông, 14 giờ vào mùa hè) làm tiếp.

Hạn mức miễn phí của Google còn tính theo số câu hỏi. App dịch phim bằng các mô hình Flash-Lite, nên ở những mô hình ấy TOP 10 cũng chỉ được lấy 20 % số câu mỗi ngày và mỗi phút. Nhờ vậy dù hai khoá nằm chung một dự án thì phần dịch phim vẫn còn ít nhất 80 %.

Máy chủ không thấy được app đã dùng bao nhiêu token; nó chỉ giữ cho phần của mình không vượt mức.

**Những chỗ tiết kiệm:**

- Lọc người và công ty bằng cách so chữ trong tiêu đề và mô tả, không hỏi AI.
- Gemini chỉ xem buổi đang đứng trong bảng, thường một lượt 30 giây (ước tính khoảng 1.900 token; với 45 giây đo được 2.500).
- AI miễn phí khác đọc tiêu đề trước, hỏi ngắn và đáp ngắn. Hai dòng dưới đây là luật khi Gemini phải đọc tiêu đề thay.
- Chỉ hỏi về tiêu đề chưa từng hỏi; bảng đã đủ 10 mà bấm chạy tay thêm trong ngày thì 6 giờ mới hỏi một lần. Mỗi tiêu đề chỉ hỏi một lần trong đời.
- Một lượt chạy hỏi tối đa bốn câu về tiêu đề (120 video, đông người xem hỏi trước).
- Còn đủ buổi hay đang chờ xem thì chưa hỏi thêm tiêu đề, để dành token cho việc xem và chấm.
- Khi học trò còn ít bài học, chưa dám đoán, thì Gemini xem những buổi có từ 20 % cơ hội vào bảng. Buổi đăng lại ở kênh khác thì không chấm lần nữa.
- Không có gì mới thì cả lượt chạy không tốn token Gemini nào.

Trang web và app hiện số token hôm nay đã dùng; mục `token` trong `bang.json` có số của từng ngày.

## Một lượt làm gì

| Bước | Tệp | Việc |
|---|---|---|
| Tìm | `top100/youtube.py` | Hỏi API chính thức của YouTube: các kênh phỏng vấn trong `cau_hinh.json`, cộng vài câu tìm theo tên người và công ty, xoay vòng |
| Lọc người | `top100/guests.py` | Tiêu đề hay mô tả có tên người trong danh sách, hoặc tên một trong bốn công ty kèm dấu hiệu phỏng vấn. Không tốn token |
| Sàng tiêu đề | `run.py` `read` và `triage`, `judge.py` `sift_job` | AI khác đọc tiêu đề và mô tả, 30 video một câu, nhận là phỏng vấn thì đọc lại lần hai; không được thì Gemini đọc, 30 video một câu: có phải buổi phỏng vấn trọn vẹn không, khách là ai, làm ở đâu. Đoạn cắt, video bàn tán về người khác, giọng AI giả thì loại |
| Chấm thử từ chữ | `run.py` `rate`, `judge.py` `text_job` | AI khác cho một điểm từ tiêu đề và mô tả, 20 video một câu. Là một dấu hiệu cho học trò |
| Xác nhận khách | `run.py` `verify`, `judge.py` `check_job` | Buổi chưa ai xem mà đủ điểm vào bảng: AI khác đọc kỹ mô tả xem chính khách ấy có mặt trả lời không. Phải **hai lời đáp độc lập** cùng nói có; một lời nói không là loại. Chỉ có một lời đáp thì chờ hôm sau. Lý do: ngày 01/01/2027, khi mới hỏi một lần, một video giảng lại buổi nói chuyện của khách đã lọt bảng. Đo lại với hai lời đáp: 15 video dễ nhầm không cái nào qua; 24 buổi thật bị loại oan 1, và 5 buổi phải chờ vì thiếu một lời đáp |
| Xem | `run.py` `plan` và `watch`, `judge.py` `look_job` | Gemini xem một đoạn 30 giây của mỗi buổi đang đứng trong bảng, năm video một câu. Còn ngờ (có lỗi, hay không chắc là người thật) thì xem thêm đoạn khác bằng mô hình khác, tối đa ba lượt |
| Tính điểm | `top100/scoring.py`, `top100/learn.py` | Ghép các lượt xem với điều học trò đoán, áp công thức, tính độ tin cậy. Học trò đổi ý chưa tới 3 điểm thì giữ nguyên, để thứ hạng không nhấp nhổm. Không cần AI |
| Chọn 10 | `top100/ranking.py` `choose` | Bỏ trùng, mỗi người tối đa 2 video, mỗi công ty ít nhất 1 chỗ nếu có buổi từ 50 điểm. Không đủ 10 thì để trống, không độn |
| Soát và đăng | `run.py` `sane`, `top100/publish.py`, `cong-cu/kho.sh` | Bảng có gì lạ thì không đăng, giữ bảng cũ |

### Điểm

    Q = 0,10A + 0,20K + 0,10I + 0,10N + 0,25U + 0,10E + 0,05T + 0,10O, rồi đổi sang thang so sánh
    R = MAX(0, MIN(100, 0,6Q + 0,1F + 0,1M + 0,2H − P))

- **Q** chất lượng nội dung: đúng và có bằng chứng (A), chiều sâu (K), tầm quan trọng (I), điểm mới (N), dùng được vào việc (U, xét cho đúng người xem ghi ở `viewer`), giải thích cặn kẽ (E), không lan man (T), khách quan (O).
- **Thang so sánh** (`scale`): AI vẫn chấm gắt như cũ để phân biệt được hay dở, rồi điểm Q được đổi theo một đường thẳng: buổi phỏng vấn trung bình là 78, nhóm hay nhất (khoảng 1 %) là 99. Thứ tự theo Q không đổi. Hai mốc ghi cố định trong cấu hình, không tính lại ở mỗi lượt, để điểm không tự nhúc nhích. Muốn chấm thoáng hay gắt hơn thì sửa `shown_average`, `shown_best`.
- **F** độ mới. **M** độ nổi bật của khách: người trong `stars` 100, người khác trong `people` 85, người khác của bốn công ty 70. **H** sức hút: tỷ lệ lượt thích trên lượt xem 35 %, lượt xem 40 %, bình luận 15 %, người xem trực tiếp 10 % (chỉ đo được nếu buổi ấy đang phát đúng lúc máy chạy); số nào YouTube không cho biết thì chia lại cho các số còn lại. **P** điểm phạt khi ít nhất hai lượt cùng nêu lỗi.
- **Độ tin cậy** là xác suất điểm hiện ra cách ý chung của các giám khảo AI không quá 5 điểm trên thang chấm gốc (khoảng 12 điểm trên thang so sánh); từ 70 % mới vào bảng; buổi chưa ai xem thường khoảng 79 %, xem một lượt rồi khoảng 84 %. Nó cho biết các mô hình AI (cùng một hãng) có thống nhất với nhau không, **không** chứng minh người trong video nói đúng, và chưa được so với điểm của người thật.
- **Rủi ro cần biết:** quy định dành cho nhà phát triển của YouTube không cho dùng số liệu API như lượt xem để tạo ra điểm số mới, trừ khi được duyệt riêng. Chủ kho đã biết và chọn dùng, ở mức 20 %. Nếu YouTube nhắc nhở thì đặt `popularity.weight` về 0.

### Vì sao đổi cách chấm ngày 01/01/2027

Đo trên 386 buổi phỏng vấn đang có và 108 lượt xem của 49 buổi:

| Điều tìm thấy | Cách sửa |
|---|---|
| Điểm chất lượng của mọi buổi chen nhau trong khoảng ±4 quanh 59, nên trên giấy nặng 70 % mà chỉ quyết định 28 % thứ hạng, còn ngày đăng quyết định 52 % | Thang so sánh; kiến thức "nhanh cũ" còn một nửa giá trị sau 180 ngày thay vì 120 |
| "Đúng và có bằng chứng" nặng nhất (25 %) nhưng xem vài chục giây thì mỗi lượt chấm một kiểu; "dùng được vào việc" là điều các lượt đồng ý với nhau nhất | 25 % xuống 10 %, 10 % lên 25 % |
| Cao nhất từng có là 72 điểm, không buổi nào tới 90 | Như trên, và các mốc đủ điểm của sức hút hạ xuống mức một buổi phỏng vấn tốt đạt được |
| Kênh lạ vài trăm lượt xem chép lại buổi cũ của người khác được đoán điểm rất cao | `quiet_views` |

Điều chưa chắc: điểm vẫn là ý của AI sau khi xem vài đoạn ngắn hoặc chỉ đọc mô tả, sai số ±8 tới ±12 trên thang mới. Hai buổi cách nhau vài điểm thì coi như ngang nhau.

## Chỉnh `cau_hinh.json`

| Mục | Nghĩa |
|---|---|
| `daily_at` | Giờ cập nhật mỗi ngày, giờ Việt Nam. Đổi thì sửa luôn mốc đầu của `cron` trong `.github/workflows/cap-nhat.yml` (giờ quốc tế, kém 7 tiếng); bài thử sẽ báo nếu hai chỗ không khớp |
| `token` | Chia token, xem ở trên |
| `viewer` | Người xem là ai, để AI viết lời nhận xét và mục "Bạn dùng được gì" cho hợp |
| `board` | `size` số video, `same_person` tối đa mấy video một người, `each_company` mỗi công ty giữ mấy chỗ, `least` điểm tối thiểu để được giữ chỗ, `quiet_views` kênh không có trong `channels` mà video ít lượt xem hơn số này thì chưa được xếp hạng bằng điểm đoán |
| `popularity`, `scale` | Sức hút và thang so sánh, xem mục Điểm |
| `companies`, `people`, `stars` | Công ty, người theo công ty, và nhóm nổi bật nhất (phải có tên trong `people`). Đổi danh sách thì bảng đổi ở lượt sau mà không hỏi lại AI về video đã biết |
| `channels`, `queries`, `searches_per_run`, `searches_when_short` | Nơi tìm và số câu tìm mỗi lượt (bảng còn thiếu thì tìm nhiều hơn) |
| `max_age_days`, `min_seconds`, `max_seconds`, `languages` | Giới hạn của một buổi phỏng vấn |
| `core` | `seconds` số giây mỗi đoạn, `batch` số video mỗi câu, `fresh` số buổi Gemini xem lần đầu tối đa mỗi lượt, `looks` số lượt tối đa mỗi buổi, `waves` số đợt chấm nối nhau trong một lượt, `chance` cơ hội tối thiểu để được xem |
| `free_ai` | AI miễn phí không phải Gemini: `url` địa chỉ, `models` các mô hình theo thứ tự ưu tiên, `calls_per_run` và `calls_per_day` số câu tối đa, `seconds_per_run` thời gian tối đa mỗi lượt. Để `models` rỗng là tắt |
| `limits` | Mức dùng tối đa mỗi ngày của YouTube và Gemini |

Máy chủ chỉ dùng gói miễn phí: gặp khoá thuộc gói trả phí thì tự dừng gọi AI, để không bao giờ phát sinh tiền ngoài ý muốn. AI khác thì chỉ dùng mô hình ghi giá 0, xem mục "AI nào làm việc gì".

## Giới hạn cần biết

- **AI có thể sai.** Nó chỉ xem một đoạn ngắn, có buổi chỉ đọc mô tả, và không đối chiếu nguồn ngoài. Buổi chưa được xem có thể là bản đăng lại hoặc giọng giả mà tiêu đề không nói. Trang chi tiết ghi rõ đã xem đoạn nào để bạn tự kiểm tra.
- **Giờ chạy có thể trễ.** GitHub không bảo đảm chạy đúng phút, có mốc còn bị bỏ. Lịch đặt 12 mốc từ 15:07 tới 18:47 để bù: mốc đầu tiên chạy được sẽ cập nhật, các mốc sau thấy hôm nay đã xong thì tự dừng. Lượt nào hỏng thì mốc kế tiếp làm lại.
- Gói miễn phí: Google và nhà cung cấp AI khác có thể giữ và dùng nội dung gửi lên. Ở đây chỉ gửi video công khai và lời dặn chấm điểm.

## Lưu trữ và sự cố

- Kho điểm và lịch sử là một tệp SQLite, cất ở mục phát hành `kho`, bốn bản xoay vòng, mỗi lượt thay bản cũ nhất. Đừng xoá mục này: mất nó là mất lịch sử hạng.
- Lượt hỏng: bảng cũ còn nguyên, `trang-thai.json` ghi lý do, app và trang web báo cho người xem. Chi tiết nằm ở nhật ký trong thẻ Actions, khoá đã được che.
- Không chạy chồng: có khoá trong kho dữ liệu và `concurrency` của Actions.

## Kiểm thử

    bash tests/chay.sh                          # mọi bài thử chạy cùng lúc; YouTube, Gemini, AI khác và GitHub đều là bản giả, không tốn lượt nào
    python3 -W ignore -m tests.mau <thư mục>    # sinh bảng mẫu để xem thử trang web; app cũng dùng nó làm dữ liệu kiểm thử

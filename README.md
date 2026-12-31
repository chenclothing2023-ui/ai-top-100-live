# AI TOP 100 LIVE: máy chủ xếp hạng

Mỗi giờ một lần, chương trình này tìm video AI mới trên YouTube, để AI đọc nội dung, chấm điểm, kiểm tra ngược, đối chiếu với nguồn ngoài rồi xếp hạng.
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
| Sàng lọc | `top100/run.py` `triage` | AI đoán theo tiêu đề và mô tả xem video nào đáng đọc trước. Đây chỉ là "đánh giá sơ bộ", không phải điểm |
| Chấm nhanh | `top100/run.py` `quick`, `top100/gemini.py` `many` | AI xem lướt hai đoạn 45 giây của mỗi video, nhiều video cùng lúc, để 100 video có điểm trong vài phút. Điểm nhanh nằm ở danh sách riêng, ghi rõ là chưa kiểm chứng, và quyết định video nào được đọc kỹ trước |
| Đọc và chấm | `top100/judge.py`, `top100/gemini.py` | Gemini xem video qua đường dẫn YouTube (cách Google cho phép), ghi lại nội dung và các tuyên bố kiểm chứng được. Chấm hai lần độc lập, lần hai giấu tên kênh và tên người, không thấy điểm lần một |
| Đối chiếu | `top100/facts.py` | Tìm nguồn ngoài: Wikipedia, arXiv, OpenAlex, Hacker News, GDELT, blog và tài liệu chính thức của các hãng (OpenAI, Anthropic, Google, MCP, LangChain, n8n…; có hỏi robots.txt trước), README của repo trên GitHub. Trích dẫn phải có thật trong nguồn mới được tính |
| Tính điểm | `top100/scoring.py` | Công thức V2.0, không cần AI |
| Xếp hạng | `top100/ranking.py`, `run.py` `rank` | Bỏ trùng, xử lý đồng điểm, tính biến động 1 giờ, 24 giờ, 7 ngày, 30 ngày |
| Soát và đăng | `run.py` `sane`, `top100/publish.py`, `cong-cu/kho.sh` | Bảng có gì lạ thì không đăng, giữ bảng cũ |

### Điểm

    Q = 0,25A + 0,20K + 0,15I + 0,10N + 0,10U + 0,10E + 0,05T + 0,05O
    R = MAX(0, MIN(100, 0,7Q + 0,1F + 0,1M + 0,1H − P))

Hai lượt lệch quá 10 điểm thì chấm lượt ba và lấy lượt ở giữa, không quá 10 thì lấy trung bình.
Bằng chứng dưới 60 hoặc độ tin cậy dưới 70 % thì nằm ở danh sách chờ. Sai lệch trọng yếu thì loại. Biến động thứ hạng không cộng vào điểm.

Hai lượt cho điểm giống nhau **không** chứng tỏ điểm đúng: trong độ tin cậy, độ nhất quán chỉ chiếm 15 %, phần kiểm chứng với nguồn ngoài chiếm 55 %, phần video đã đọc được chiếm 30 %.

### Điểm nhanh

- Lượt đầu tiên chấm nhanh đủ một bảng (tối đa 100 video, `quick.per_run`), sau đó mỗi giờ thêm vài video mới nổi bật (`quick.per_hour`), vì xem lướt cũng dùng chung số phút video mỗi ngày với đọc kỹ.
- Đo thật ngày 31/12/2026 với khoá miễn phí: 95 video trong 184 giây, video nào cũng được xem 67 tới 90 giây.
- Điểm nhanh chưa đối chiếu nguồn, chưa có điểm phạt nên thường cao hơn điểm chấm kỹ. Có từ tám video chấm cả hai cách trở lên thì máy tự chỉnh điểm nhanh theo độ lệch trung vị, và ghi độ lệch vào nhật ký.

### Sức hút H: lượt xem, bình luận, người xem trực tiếp

- H từ 0 tới 100, tính theo bậc mười từ số công khai của YouTube, lấy lại mỗi giờ. Lượt xem chiếm một nửa (nửa theo tổng, nửa theo mỗi ngày, để video mới không thua thiệt), bình luận một phần tư, số người xem trực tiếp cùng lúc một phần tư. Con số nào không có thì chia lại cho các con số còn lại. Không có số nào thì phần của H lấy theo Q, không lợi cũng không thiệt.
- YouTube chỉ cho biết số người xem trực tiếp trong lúc đang phát, nên máy đo mỗi giờ khi buổi phát còn diễn ra và giữ mức cao nhất. Buổi nào phát xong thì vào hàng chờ chấm như video thường. Buổi phát xong trước khi máy tìm thấy thì không có con số này.
- H chỉ chiếm 10 % (`popularity.weight` trong `cau_hinh.json`, đặt 0 là tắt và quay về 0,8Q). Nó không chạm vào Q, bằng chứng, độ tin cậy, nên video đông người xem mà nói sai vẫn bị loại.
- **Rủi ro cần biết:** quy định dành cho nhà phát triển của YouTube không cho dùng số liệu API như lượt xem để tạo ra điểm số mới, trừ khi được YouTube duyệt riêng. Chủ kho đã biết và chọn dùng. Nếu YouTube nhắc nhở thì đặt `popularity.weight` về 0. Trang web ghi rõ đây là điểm của AI TOP 100 LIVE, không phải của YouTube.

### Phỏng vấn, hướng dẫn, mẹo, skill, repo

- Hai nhóm này có phần thời gian đọc riêng trong `shares`: phỏng vấn 35 %, hướng dẫn cùng mẹo, skill, repo 35 %, phần còn lại cho tin tức, bài giảng, nghiên cứu… Nhóm nào thiếu video thì nhóm khác dùng phần đó.
- `shares` và `people` chỉ quyết định video nào được **đọc trước**. Điểm chất lượng chấm như mọi video khác: khách nổi tiếng không được cộng điểm, lượt chấm thứ hai còn giấu tên khách. Riêng M (mức hợp với bạn, 10 % điểm) có tính người, hãng và chủ đề trong `interests`.
- Người trong cuộc tự kể về công ty hay việc của mình mà chưa ai xác nhận thì ghi đúng như vậy. Loại này nặng hơn câu không có nguồn nhưng nhẹ hơn điều đã đối chiếu được, nên một video chỉ toàn lời tự kể thì chưa vào bảng chính.
- Repo chỉ hiện khi README của nó có thật trên GitHub. README là lời của chính tác giả, nên chỉ xác nhận được repo là gì và dùng ra sao, không xác nhận được là tốt, nhanh hay an toàn. Máy chủ **không** kiểm tra mã độc trong repo.

## Giới hạn cần biết

- **Bảng đầy dần.** Loại miễn phí của Gemini đọc tối đa 8 giờ video YouTube mỗi ngày, `cau_hinh.json` để mức 7 giờ 45 phút và máy chia đều cho 24 lượt trong ngày. Điểm nhanh có ngay trong lượt đầu, còn bảng chính (đọc hết và đối chiếu nguồn) phải nhiều ngày mới đầy, và số video không bị ép cho đủ 100.
- **Giờ chạy có thể trễ.** GitHub không bảo đảm chạy đúng phút. Lịch đặt ba mốc mỗi giờ để bù; mốc nào chưa đủ giờ thì tự bỏ qua. Nếu cần đúng giờ tuyệt đối thì phải thuê máy chủ riêng và chạy cùng lệnh bằng cron.
- **AI vẫn có thể sai.** Nguồn ngoài không phải lúc nào cũng có, nhất là với tin rất mới. Trang chi tiết luôn ghi rõ tuyên bố nào chưa tìm được nguồn.
- Khoá miễn phí của Gemini: Google có thể dùng nội dung gửi lên để cải thiện sản phẩm. Ở đây chỉ gửi video công khai và lời dặn chấm điểm.

## Chỉnh

`cau_hinh.json`: `channels` (kênh theo dõi), `queries` (câu tìm theo chủ đề), `howto` (câu tìm hướng dẫn, mẹo, skill, repo), `people` (người nổi tiếng cần tìm phỏng vấn, cộng với người trong `interests`), `shares` (phần thời gian đọc), `interests` (sở thích, dùng cho M), `popularity` (tỉ trọng của sức hút và từng con số), `quick` (chấm nhanh: số đoạn, số giây, số video mỗi câu hỏi, số phút mỗi ngày), `live` (câu tìm buổi đang phát trực tiếp), `limits` (mức dùng tối đa mỗi lượt, mỗi ngày).
Muốn bảng đầy nhanh hơn thì bật trả tiền cho khoá Gemini rồi nâng `video_minutes_per_run`, `video_minutes_per_day`, `ai_calls_per_run`, `ai_calls_per_day`. Nên đặt mức chi tối đa ở Google trước.

## Lưu trữ và sự cố

- Kho điểm và lịch sử là một tệp SQLite, cất ở mục phát hành `kho`, bốn bản xoay vòng. Đừng xoá mục này: mất nó là mất lịch sử hạng.
- Lượt hỏng: bảng cũ còn nguyên, `trang-thai.json` ghi lý do, app và trang web báo cho người xem. Chi tiết nằm ở nhật ký trong thẻ Actions, khoá đã được che.
- Không chạy chồng: có khoá trong kho dữ liệu và `concurrency` của Actions.

## Kiểm thử

    python3 -W ignore -m unittest tests.test_all   # YouTube, Gemini và nguồn ngoài đều là bản giả, không tốn lượt nào
    bash tests/thu_kho.sh                          # cất và lấy kho, kể cả khi mất mạng hay kho hỏng
    python3 -W ignore -m tests.mau <thư mục>       # sinh bảng mẫu để xem thử trang web, app cũng dùng nó làm dữ liệu kiểm thử

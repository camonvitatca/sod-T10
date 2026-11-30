# Facebook Share Checker

Công cụ dòng lệnh (Python) giúp kiểm tra hàng loạt xem các tài khoản Facebook đã **chia sẻ một bài viết cho trước lên tường cá nhân ở chế độ công khai** hay chưa.

Mỗi người tham gia nộp link bài share của mình. Công cụ mở từng link với góc nhìn của một người lạ (không đăng nhập), rồi đối chiếu để trả lời ba câu hỏi:

1. Bài share có **công khai** không?
2. Bài share có **đúng là của tài khoản** đã đăng ký không?
3. Bài share có **đúng là chia sẻ bài gốc** cần kiểm tra không?

Kết quả được ghi ra file CSV, mở được bằng Excel hoặc Google Sheets.

## Trường hợp sử dụng

- Kiểm tra cuộc thi, minigame yêu cầu share bài lên tường cá nhân.
- Đối soát cộng tác viên, KOL, nhân viên đã share bài của thương hiệu hay công ty.
- Lập danh sách người đã hoàn thành nhiệm vụ share để trao thưởng.

## Cách hoạt động

1. Lấy các ID của bài gốc (dạng `pfbid...` hoặc dãy số) từ link bài gốc hoặc từ ID bạn nhập tay.
2. Với mỗi dòng trong danh sách, mở link share, theo các redirect để có URL cuối cùng và đọc dữ liệu JSON nhúng trong trang.
3. Xác định chủ bài share bằng cách so định danh (username hoặc ID số) của tài khoản trong danh sách với URL và dữ liệu của bài.
4. Tìm khối `attached_story` (phần bài gốc được đính kèm trong bài share) và so ID của nó với ID bài gốc.
5. Đưa ra kết luận cho từng dòng và ghi ra file CSV.

## Yêu cầu

- Python 3.9 trở lên
- Thư viện: `requests`, `beautifulsoup4`
- (Tùy chọn) `playwright`, nếu muốn mở trang bằng trình duyệt thật thay vì gửi request thông thường

## Cài đặt

```bash
pip install requests
pip install beautifulsoup4
```

Nếu muốn dùng chế độ trình duyệt (`--browser`):

```bash
pip install playwright
playwright install chromium
```

## Cấu trúc thư mục

```
sod-T10/
├── check_shares.py      # Chương trình chính
├── input_sample.csv     # File đầu vào mẫu
└── README.md
```

## Đầu vào

### 1. File danh sách (CSV, mã hóa UTF-8)

Gồm đúng 3 cột, dòng đầu là tiêu đề:

| Cột | Ý nghĩa | Ví dụ |
|---|---|---|
| `name` | Tên người tham gia (dùng làm tín hiệu phụ khi đối chiếu và để dễ đọc kết quả) | `Nguyen Van A` |
| `profile_url` | Link trang cá nhân Facebook của họ | `https://www.facebook.com/nguyen.van.a` hoặc `https://www.facebook.com/profile.php?id=100012345678901` |
| `share_url` | Link bài share mà họ nộp | `https://www.facebook.com/share/p/AAAA/` hoặc link bài viết dạng `.../posts/pfbid...` |

Ví dụ:

```csv
name,profile_url,share_url
Nguyen Van A,https://www.facebook.com/nguyen.van.a,https://www.facebook.com/share/p/AAAAAAAA/
Tran Thi B,https://www.facebook.com/profile.php?id=100012345678901,https://www.facebook.com/share/p/BBBBBBBB/
```

Nếu soạn bằng Excel, hãy chọn *Save As → CSV UTF-8*.

### 2. Link bài gốc

Truyền qua tham số `--target`. Có thể là link rút gọn `facebook.com/share/p/...` hoặc link đầy đủ như:

```
https://www.facebook.com/ten.trang/posts/pfbid02abc...
```

### 3. ID bài gốc nhập tay (tùy chọn)

Tham số `--target-id` cho phép chỉ định trực tiếp ID bài gốc, nhiều ID cách nhau bằng dấu phẩy. Cách lấy ID:

- **Từ URL bài viết**: lấy đoạn bắt đầu bằng `pfbid` đến hết chuỗi ký tự, trước dấu `?`. Ví dụ URL
  `https://www.facebook.com/mono.hng/posts/pfbid032TXrB2v...suFl?rdid=abc#`
  cho ID `pfbid032TXrB2v...suFl`. Các phần `mono.hng` (username), `?rdid=...` và `#` không phải ID bài.
- **Từ mã nguồn trang**: mở bài gốc, nhấn `Ctrl+U`, tìm `"post_id"` hoặc `"top_level_post_id"` và lấy dãy số đi kèm.

Nên nhập cả dạng `pfbid` lẫn ID số nếu có, vì cùng một bài có thể xuất hiện dưới nhiều dạng ID khác nhau. `pfbid` phân biệt chữ hoa và chữ thường.

## Cách chạy

Cú pháp cơ bản:

```bash
python check_shares.py --target "<link bài gốc>" --input danh_sach.csv --output ket_qua.csv
```

Ví dụ đầy đủ:

```bash
python check_shares.py \
  --target "https://www.facebook.com/share/p/XXXXXXXX/" \
  --input danh_sach.csv \
  --output ket_qua.csv \
  --target-id "pfbid02abc...,1234567890123" \
  --browser \
  --delay 6 \
  --debug-dir debug_html
```

### Tham số

| Tham số | Bắt buộc | Mặc định | Mô tả |
|---|---|---|---|
| `--target` | Có | | Link bài gốc cần kiểm tra việc share |
| `--input` | Có | | Đường dẫn file CSV danh sách |
| `--output` | Không | `ket_qua.csv` | Đường dẫn file kết quả |
| `--target-id` | Không | | ID bài gốc nhập tay, cách nhau bằng dấu phẩy |
| `--browser` | Không | tắt | Mở trang bằng Chromium (Playwright) thay cho `requests` |
| `--delay` | Không | `4.0` | Số giây nghỉ giữa hai link liên tiếp |
| `--debug-dir` | Không | | Thư mục lưu HTML của từng link để xem lại |

Khi chạy, chương trình luôn in phần **chẩn đoán bài gốc** (status, URL cuối, độ dài HTML, số khối JSON, các ID tìm được) và lưu HTML bài gốc vào `target_debug.html` trong thư mục hiện tại.

## Đầu ra

### File `ket_qua.csv`

Mỗi dòng đầu vào tương ứng một dòng kết quả với các cột:

| Cột | Mô tả |
|---|---|
| `name`, `profile_url`, `share_url` | Sao chép từ đầu vào |
| `final_url` | URL cuối cùng của bài share sau khi theo các redirect |
| `public` | Bài có xem được với người lạ hay không |
| `owner_match` | Chủ bài share có khớp tài khoản trong danh sách không |
| `is_share_of_target` | Bài có phải là share của bài gốc không |
| `verdict` | Kết luận cuối cùng |
| `note` | Ghi chú giải thích thêm |

### Giá trị của từng cột

**`public`**

| Giá trị | Ý nghĩa |
|---|---|
| `CÓ` | Xem được dữ liệu bài khi không đăng nhập |
| `KHÔNG` | Facebook báo nội dung không khả dụng với người lạ |
| `KHÔNG/BỊ CHẶN` | Bị chuyển sang trang đăng nhập hoặc checkpoint |
| `?` | Không đọc được dữ liệu để kết luận |

**`owner_match`**

| Giá trị | Ý nghĩa |
|---|---|
| `ĐÚNG (theo URL)` | Username hoặc ID trong URL bài khớp với tài khoản (tín hiệu mạnh nhất) |
| `ĐÚNG (theo JSON)` | Người đăng trong dữ liệu bài khớp với tài khoản |
| `CHỈ KHỚP TÊN (yếu)` | Chỉ trùng tên hiển thị; không được tính là đạt |
| `SAI/KHÔNG XÁC ĐỊNH` | Không có tín hiệu nào cho thấy bài thuộc tài khoản này |

**`is_share_of_target`**

| Giá trị | Ý nghĩa |
|---|---|
| `CÓ` | ID trong `attached_story` trùng với ID bài gốc |
| `CÓ THỂ` | ID bài gốc xuất hiện trong trang nhưng không nằm trong `attached_story` |
| `KHÔNG` | Không tìm thấy dấu hiệu bài gốc |

**`verdict`**

| Giá trị | Ý nghĩa | Gợi ý xử lý |
|---|---|---|
| `ĐẠT` | Công khai, đúng chủ bài, và là share của bài gốc | Hoàn thành |
| `KHÔNG ĐẠT: sai chủ bài` | Link thuộc về tài khoản khác | Yêu cầu nộp lại |
| `KHÔNG ĐẠT: không phải share bài gốc` | Bài tồn tại nhưng không chứa bài gốc | Yêu cầu nộp lại |
| `KHÔNG CÔNG KHAI / ĐÃ XÓA` | Người lạ không xem được bài | Yêu cầu chuyển bài sang Public hoặc nộp lại |
| `KHÔNG XÁC MINH ĐƯỢC` | Không truy cập được dữ liệu bài | Chạy lại sau hoặc kiểm tra tay |
| `CẦN KIỂM TRA TAY` | Dữ liệu chưa đủ để kết luận tự động | Mở file HTML trong `--debug-dir` hoặc mở link trực tiếp |
| `LỖI MẠNG` | Không kết nối được | Chạy lại |

### File phụ

- `target_debug.html`: HTML của bài gốc, dùng để tìm ID thủ công khi cần.
- `<debug-dir>/001.html, 002.html, ...`: HTML của từng link share theo thứ tự dòng trong CSV (chỉ tạo khi dùng `--debug-dir`).

## Lưu ý khi sử dụng

- Giữ `--delay` từ 4 giây trở lên và chia nhỏ danh sách nếu có hàng trăm dòng.
- Kết quả phản ánh trạng thái tại thời điểm chạy; người dùng có thể đổi quyền riêng tư hoặc xóa bài sau đó.
- Công cụ chỉ kiểm tra các link mà người tham gia tự nộp, không tìm kiếm trên tường cá nhân của họ.
- Chỉ sử dụng với những người đã đồng ý tham gia, và tuân thủ điều khoản sử dụng của Facebook cũng như quy định pháp luật về dữ liệu cá nhân tại nơi bạn hoạt động.

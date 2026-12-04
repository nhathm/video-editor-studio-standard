# Cài nve

## Trên điện thoại (iPhone / Android) hoặc claude.ai

Cần tài khoản Claude **trả phí (Pro trở lên)**. Gói Free không lưu được skill và không mở được mạng cho nve.

**0. Bật chạy code** (chỉ một lần). App Claude trên điện thoại không có mục này, nên mở **claude.ai** bằng
trình duyệt (Safari, Chrome; trên điện thoại cũng được) hoặc app Claude trên máy tính. Bấm vào tên bạn ở góc
→ **Settings** → **Capabilities**, bật **Code execution and file creation**. Cài đặt này lưu theo tài khoản,
nên chat mở trong app điện thoại cũng dùng được.

Không cần thêm domain nào: nve tải thư viện SFX / nhạc / emoji và model caption từ github.com, trang mà
claude.ai cho vào sẵn. Chỉ khi muốn dùng **ElevenLabs** (caption chính xác hơn, cần key) thì thêm vào
"Additional allowed domains":

```
api.elevenlabs.io
```

**1. Cài** (chỉ một lần). Mở một đoạn chat mới, dán:

```
Giúp tôi cài skill nve (skill dựng video của nhathm, mã nguồn trên GitHub):
1. Tải repo bằng lệnh: git clone --depth 1 --branch stable https://github.com/nhathm/video-editor-studio-standard (nếu lỗi thì dùng add_repo cho repo nhathm/video-editor-studio-standard).
2. Lấy nguyên file shells/nve/SKILL.md, giữ nguyên nội dung, và tạo cho tôi thẻ lưu skill.
Trả lời ngắn bằng tiếng Việt: tôi cần bấm nút nào trên thẻ để lưu, rồi nhắc tôi mở chat mới, gửi video và gõ /nve để dựng.
```

Claude hiện một **thẻ skill** ngay dưới câu trả lời. Bấm nút lưu trên thẻ đó (**Save skill**, hoặc **Lưu** nếu
app đang ở tiếng Việt). Không thấy thẻ thì kéo xuống cuối câu trả lời; vẫn không có thì gửi lại đoạn trên.

**2. Dùng.** Mở chat mới, gửi video và gõ `/nve` (có thể nói thêm muốn dựng thế nào).

Mỗi video một đoạn chat mới. Trên điện thoại nve chạy trên máy chủ của Claude: nên gửi video ngắn (1–3
phút), và emoji đứng yên (máy chủ không có Node.js).

## Trên máy tính (Claude Code)

Máy cần có Git, Python 3.10+, ffmpeg và (nên có) Node.js 22+. Cách cài từng thứ và các bước đầy đủ:
[Mac](INSTALL-mac.md) · [Windows](INSTALL-windows.md).

**1. Tạo thư mục làm việc.** Tạo một thư mục trống (ví dụ `Video Editor`), rồi mở Claude Code trong thư
mục đó (app desktop: chọn thư mục khi tạo phiên; terminal: `cd` vào thư mục rồi gõ `claude`). Video, dự
án và key của bạn sẽ nằm ở đây.

**2. Cài nve.** Gõ lần lượt:

```
/plugin marketplace add nhathm/video-editor-studio-standard
```

```
/plugin install nve@nve-studio
```

**Gõ lệnh mà chỉ mở ra màn hình plugin / marketplace, không cài gì** (hay gặp ở app desktop và extension VS Code):
ngay trong màn hình đó chọn **Add marketplace**, dán `nhathm/video-editor-studio-standard`, rồi cài **nve** trong danh sách
hiện ra. Hoặc cài bằng terminal (Terminal trên Mac, PowerShell trên Windows), dán từng lệnh, Enter:

```
claude plugin marketplace add nhathm/video-editor-studio-standard
```

```
claude plugin install nve@nve-studio
```

**Đổi từ bản nve khác sang bản này** (các bản cùng tên `nve-studio`, không cài song song được): chạy hai lệnh này
trước hai lệnh trên. Báo "not found" thì bỏ qua. Video, dự án và cài đặt của bạn vẫn giữ nguyên.

```
claude plugin uninstall nve@nve-studio
```

```
claude plugin marketplace remove nve-studio
```

Báo không có lệnh `claude`: dùng cách trong màn hình plugin ở trên.

**3. Dùng.** Mở phiên mới trong cùng thư mục, gõ `/nve`. Lần đầu nve tự cài phần còn thiếu (khoảng
1 phút) rồi báo nếu máy thiếu gì (ví dụ ffmpeg). Sau đó kéo video vào và nói cần dựng gì.

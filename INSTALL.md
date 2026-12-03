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
Cài skill nve cho tôi. Làm im lặng, không giải thích: git clone --depth 1 --branch stable https://github.com/nhathm/video-editor-studio-standard (lỗi thì dùng add_repo), lấy nguyên file shells/nve/SKILL.md, đưa tôi nút lưu skill. Chỉ trả lời đúng hai câu, ghi đúng tên nút đang hiện trên thẻ và in đậm: "Bấm **<tên nút lưu>** trên thẻ bên dưới để cài nve. Xong thì mở chat mới, gửi video và gõ **/nve** để dựng."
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

**3. Dùng.** Mở phiên mới trong cùng thư mục, gõ `/nve`. Lần đầu nve tự cài phần còn thiếu (khoảng
1 phút) rồi báo nếu máy thiếu gì (ví dụ ffmpeg). Sau đó kéo video vào và nói cần dựng gì.

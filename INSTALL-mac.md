# Cài nve trên Mac

nve chạy trong **Claude Code**: tab **Code** của app Claude desktop, hoặc lệnh `claude` trong Terminal.
Cần tài khoản Claude trả phí (Pro trở lên).

## Máy cần có gì

| Phần mềm | Bắt buộc? | Để làm gì |
|---|---|---|
| Git | Có | Cài plugin nve, tải thư viện SFX / nhạc / emoji và model caption |
| Python 3.10+ | Có | Chạy nve (nve tự tạo môi trường riêng trong `~/.nve/venv`) |
| ffmpeg (gói Homebrew `ffmpeg-full`) | Có | Cắt, ghép, render; `ffmpeg-full` có libass để vẽ caption |
| Node.js 22+ | Nên cài | Emoji động, chuyển động đẹp hơn, tách nền xanh bằng AI. Thiếu thì nve vẫn render bằng ffmpeg, nhưng emoji đứng yên |

Các gói Python (numpy, opencv, yt-dlp, faster-whisper…) nve tự cài, không cần làm tay.

## Bạn sẽ gặp

- **Hộp hỏi quyền** mỗi khi Claude muốn chạy lệnh: bấm **Allow** (cho phép). Không bấm thì Claude đứng chờ.
- **Ô mật khẩu trong Terminal** (chỉ khi cài Homebrew): gõ mật khẩu mở máy Mac rồi Enter. Lúc gõ **không hiện
  ký tự nào**, kể cả dấu chấm: vẫn gõ bình thường.
- **Chờ vài phút** khi cài ffmpeg và lần đầu dùng nve. Đừng tắt cửa sổ.

## 0. Tải app Claude

Tải app Claude cho Mac ở [claude.ai/download](https://claude.ai/download), mở và đăng nhập.

## 1. Mở thư mục làm việc

Tạo một thư mục trống (ví dụ `Video Editor`). Mở app Claude → tab **Code** → tạo phiên mới và chọn thư mục
đó. Video, dự án và cài đặt của bạn sẽ nằm trong thư mục này.

## 2. Cài phần máy cần (một lần)

Dán vào phiên vừa mở:

```
Kiểm tra máy Mac này đã có Git, Python 3.10+, ffmpeg (bản có libass: gói Homebrew `ffmpeg-full`) và Node.js 22+ chưa. Thiếu cái nào thì cài bằng Homebrew (`brew install python@3.12 ffmpeg-full node`); brew không có trong PATH thì thử `/opt/homebrew/bin/brew` và `/usr/local/bin/brew`. Tôi không rành máy tính: trước mỗi bước tôi phải tự bấm hoặc gõ, nói trước một dòng và in đậm tên nút (ví dụ hộp hỏi quyền: bấm **Allow**), bước nào lâu thì nói mất bao lâu. Chưa có Homebrew thì đưa tôi đúng một lệnh để dán vào app Terminal, dặn tôi gõ mật khẩu máy (không hiện ký tự) rồi Enter; không tự chạy lệnh cần mật khẩu. Cài Homebrew xong thì tự thêm nó vào PATH (`brew shellenv` vào ~/.zprofile). Cuối cùng trả lời ngắn: đã có gì, vừa cài gì, còn thiếu gì.
```

Chưa có Homebrew: Claude sẽ đưa một lệnh. Mở app **Terminal** (bấm Cmd + Space, gõ `Terminal`, Enter), dán
lệnh đó, Enter, gõ mật khẩu máy (không hiện ký tự) rồi Enter, chờ xong rồi quay lại Claude, gõ `tiếp tục`.
Máy hỏi cài "Command Line Developer Tools" (để có Git) thì bấm **Install**.

## 3. Cài nve

Tự gõ lần lượt vào ô chat (Claude không tự chạy được lệnh `/plugin`):

```
/plugin marketplace add nhathm/video-editor-studio-standard
```

```
/plugin install nve@nve-studio
```

Nếu được hỏi cài cho ai / phạm vi nào, chọn dòng đầu (**cho bạn**, "user").

**Gõ lệnh mà chỉ mở ra màn hình plugin / marketplace, không cài gì** (hay gặp ở app desktop và extension VS Code):
ngay trong màn hình đó chọn **Add marketplace**, dán `nhathm/video-editor-studio-standard`, rồi cài **nve** trong danh sách
hiện ra. Hoặc cài bằng **Terminal** (bấm Cmd + Space, gõ `Terminal`, Enter), dán từng lệnh, Enter:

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

## 4. Dùng

Mở **phiên mới** trong cùng thư mục, kéo video vào và gõ:

```
/nve
```

Lần đầu nve tự cài phần còn lại (1–5 phút; nhớ bấm **Allow** khi được hỏi) rồi bắt đầu dựng. Từ lần sau chỉ cần mở thư mục đó và
gõ `/nve`.

## Khi mạng chặn một số trang

nve vẫn dựng được khi không vào được Hugging Face, ElevenLabs hay trang emoji của Google:

- **Caption tự động**: model whisper lấy từ Hugging Face; bị chặn thì nve tự lấy bản sao trên GitHub.
- **ElevenLabs**: chỉ dùng khi bạn đã nối key; không có thì nve dùng whisper trên máy.
- **Emoji**: khoảng 120 emoji động có sẵn trong thư viện (tải từ GitHub). Emoji ngoài danh sách này mới
  cần trang của Google; không tải được thì nve chọn emoji khác.

Chỉ cần vào được **github.com** (lần đầu tải thư viện và model, sau đó lưu lại trên máy).

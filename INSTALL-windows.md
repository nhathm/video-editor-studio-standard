# Cài nve trên Windows

nve chạy trong **Claude Code**: tab **Code** của app Claude desktop. Cần tài khoản Claude trả phí (Pro trở
lên).

## Máy cần có gì

| Phần mềm | Bắt buộc? | Để làm gì |
|---|---|---|
| Git for Windows | Có | Claude Code cần nó để chạy lệnh; cài plugin nve; tải thư viện và model caption |
| Python 3.10+ | Có | Chạy nve (nve tự tạo môi trường riêng trong thư mục người dùng `.nve\venv`) |
| ffmpeg | Có | Cắt, ghép, render, vẽ caption |
| Node.js 22+ | Nên cài | Emoji động, chuyển động đẹp hơn, tách nền xanh bằng AI. Thiếu thì nve vẫn render bằng ffmpeg, nhưng emoji đứng yên |

Các gói Python (numpy, opencv, yt-dlp, faster-whisper…) nve tự cài, không cần làm tay.

## Bạn sẽ gặp

- Lần đầu chạy `winget`, PowerShell hỏi đồng ý điều khoản (`[Y] Yes [N] No`): gõ **Y** rồi Enter.
- Hộp **"Bạn có muốn cho phép ứng dụng này thay đổi thiết bị?"** khi cài từng phần mềm: bấm **Yes / Có**.
- **Hộp hỏi quyền** trong Claude mỗi khi Claude muốn chạy lệnh: bấm **Allow** (cho phép).
- **Chờ vài phút** lần đầu dùng nve. Đừng tắt cửa sổ.

## 0. Tải app Claude

Tải app Claude cho Windows ở [claude.ai/download](https://claude.ai/download), cài, mở và đăng nhập.

## 1. Cài phần máy cần (một lần, làm trước)

Mở **PowerShell** (bấm nút Start, gõ `PowerShell`, Enter). Dán từng dòng dưới đây (chuột phải để dán), Enter,
chờ báo `Successfully installed` rồi mới dán dòng tiếp:

```
winget install --id Git.Git -e
```

```
winget install Python.Python.3.12
```

```
winget install Gyan.FFmpeg
```

```
winget install OpenJS.NodeJS.LTS
```

Xong thì **thoát hẳn app Claude** (cả biểu tượng ở khay hệ thống, góc phải thanh taskbar) rồi mở lại, để
app thấy các phần mềm vừa cài. Thiếu Git thì bước 3 sẽ báo "Cần có Git để thêm marketplace".

Không có `winget`: tải bản cài ở git-scm.com, python.org (tích **Add python.exe to PATH**), gyan.dev/ffmpeg
và nodejs.org (bản LTS), cài với lựa chọn mặc định.

## 2. Mở thư mục làm việc

Tạo một thư mục trống (ví dụ `Video Editor`). Mở app Claude → tab **Code** → tạo phiên mới và chọn thư mục
đó. Video, dự án và cài đặt của bạn sẽ nằm trong thư mục này.

## 3. Cài nve

Tự gõ lần lượt vào ô chat (Claude không tự chạy được lệnh `/plugin`):

```
/plugin marketplace add nhathm/video-editor-studio-standard
```

```
/plugin install nve@nve-studio
```

Nếu được hỏi cài cho ai / phạm vi nào, chọn dòng đầu (**cho bạn**, "user").

## 4. Dùng

Mở **phiên mới** trong cùng thư mục, kéo video vào và gõ:

```
/nve
```

Lần đầu nve tự cài phần còn lại (1–5 phút; nhớ bấm **Allow** khi được hỏi) rồi bắt đầu dựng. Từ lần sau chỉ cần mở thư mục đó và
gõ `/nve`.

## Khi mạng chặn một số trang

nve vẫn dựng được khi không vào được Hugging Face, ElevenLabs hay trang emoji của Google: caption lấy model
từ bản sao trên GitHub, ElevenLabs chỉ dùng khi đã nối key, và khoảng 120 emoji động có sẵn trong thư viện.
Chỉ cần vào được **github.com**.

nve trên Windows chưa được thử trên máy thật; gặp lỗi thì chụp màn hình gửi người hướng dẫn.

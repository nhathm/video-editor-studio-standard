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

- **Nút ▶ Run** cạnh mỗi lệnh Claude đưa ra: bấm để chạy lệnh đó, chờ báo `Successfully installed` rồi mới
  bấm nút của lệnh tiếp theo.
- Hộp **"Bạn có muốn cho phép ứng dụng này thay đổi thiết bị?"** khi cài từng phần mềm: bấm **Yes / Có**.
- **Hộp hỏi quyền** trong Claude mỗi khi Claude muốn chạy lệnh: bấm **Allow** (cho phép).
- **Chờ vài phút** lần đầu dùng nve. Đừng tắt cửa sổ.

## 0. Tải app Claude

Tải app Claude cho Windows ở [claude.ai/download](https://claude.ai/download), cài, mở và đăng nhập.

## 1. Mở thư mục làm việc

Tạo một thư mục trống (ví dụ `Video Editor`). Mở app Claude → tab **Code** → tạo phiên mới và chọn thư mục
đó. Video, dự án và cài đặt của bạn sẽ nằm trong thư mục này.

## 2. Cài phần máy cần (một lần)

Dán vào phiên vừa mở:

```
Kiểm tra máy Windows này đã có Git, Python 3.10+, ffmpeg và Node.js 22+ chưa (tự chạy lệnh kiểm tra nếu được; không chạy được lệnh nào thì coi như thiếu cả bốn). Với mỗi phần còn thiếu, đưa tôi đúng một lệnh winget, mỗi lệnh nằm riêng một khối code gắn nhãn bash và chỉ một dòng, để tôi bấm nút ▶ Run, theo thứ tự Git trước:
winget install --id Git.Git -e --accept-source-agreements --accept-package-agreements
winget install --id Python.Python.3.12 -e --accept-source-agreements --accept-package-agreements
winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
winget install --id OpenJS.NodeJS.LTS -e --accept-source-agreements --accept-package-agreements
Tôi không rành máy tính: nói trước, in đậm, rằng tôi bấm **▶ Run** từng lệnh, chờ báo **Successfully installed** rồi mới bấm lệnh sau, và bấm **Yes / Có** khi Windows hỏi cho phép thay đổi thiết bị. Cuối cùng nhắc tôi **thoát hẳn app Claude** (cả biểu tượng ở khay hệ thống, góc phải thanh taskbar) rồi mở lại. Trả lời ngắn.
```

Bấm **▶ Run** từng lệnh Claude đưa ra. Xong hết thì **thoát hẳn app Claude** (cả biểu tượng ở khay hệ thống,
góc phải thanh taskbar) rồi mở lại, để app thấy các phần mềm vừa cài.

Không thấy nút ▶ Run: mở **PowerShell** (bấm nút Start, gõ `PowerShell`, Enter), chép từng lệnh Claude đưa ra,
chuột phải để dán, Enter. Không có `winget`: tải bản cài ở git-scm.com, python.org (tích **Add python.exe to
PATH**), gyan.dev/ffmpeg và nodejs.org (bản LTS), cài với lựa chọn mặc định.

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
hiện ra. Hoặc cài bằng **PowerShell** (bấm nút Start, gõ `PowerShell`, Enter; chuột phải để dán), dán từng lệnh, Enter:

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

nve vẫn dựng được khi không vào được Hugging Face, ElevenLabs hay trang emoji của Google: caption lấy model
từ bản sao trên GitHub, ElevenLabs chỉ dùng khi đã nối key, và khoảng 120 emoji động có sẵn trong thư viện.
Chỉ cần vào được **github.com**.

nve trên Windows chưa được thử trên máy thật; gặp lỗi thì chụp màn hình gửi người hướng dẫn.

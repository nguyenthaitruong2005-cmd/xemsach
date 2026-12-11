# Xem Sạch – trình xem YouTube cho desktop, nhẹ và không quảng cáo

Ứng dụng desktop (ưu tiên Windows 10/11) xem YouTube bằng **libmpv + yt-dlp**, có sẵn SponsorBlock, PiP luôn nổi, phím tắt toàn cục, chế độ chỉ nghe, tải video/MP3, danh sách phát cục bộ, lịch sử và mốc thời gian.

---

## 1. Chốt kiến trúc

### Tech stack được chọn: **Python 3.10+ · PySide6-Essentials (Qt Widgets) · libmpv · yt-dlp · SQLite**

| Tiêu chí | Python + Qt Widgets + libmpv **(chọn)** | Tauri + React + Rust | Electron |
|---|---|---|---|
| Phát video không quảng cáo | libmpv vẽ thẳng vào cửa sổ, giải mã phần cứng | WebView2 không phát được luồng DASH của YouTube nếu không tự viết MSE → rốt cuộc vẫn phải nhúng mpv | Như Tauri, cộng thêm cả một Chromium |
| RAM lúc phát 1080p (ước tính) | ~120–200 MB (Qt ~50 MB + mpv) | ~150–250 MB (WebView2 + mpv) | 300 MB+ |
| CPU | Thấp: `hwdec=auto-safe`, ưu tiên H.264, không chạy JS | Thấp–vừa | Cao hơn |
| Dung lượng bản build | ~70–90 MB (Qt Essentials + libmpv) | ~10 MB app + mpv (~30 MB) | 150 MB+ |
| Độ phức tạp | Một ngôn ngữ, `wid` nhúng mpv là chuẩn đã được kiểm chứng (giống mpv.net, Celluloid) | Hai ngôn ngữ, phải tự xử lý nhúng HWND mpv dưới lớp web | JS + native addon |
| Bảo trì khi YouTube thay đổi | Chỉ cần `yt-dlp -U` | Như bên trái | Như bên trái |

**Lý do quyết định:** phần nặng nhất là giải mã video, và mpv đã làm việc đó tốt nhất. Dùng Qt Widgets (không dùng QtWebEngine) thì không có trình duyệt nào chạy nền. Tauri chỉ nhẹ hơn ở lớp giao diện, nhưng vẫn phải nhúng mpv, nên tăng độ phức tạp mà không lợi gì cho việc phát video. Gói `PySide6-Essentials` bỏ hẳn WebEngine, 3D và Multimedia.

### Cách đạt "không quảng cáo"

| Loại quảng cáo | Xử lý |
|---|---|
| Pre-roll / mid-roll / banner / pop-up | **Không tồn tại**: app không tải trình phát web của YouTube. yt-dlp lấy URL luồng gốc (googlevideo.com), mpv phát trực tiếp. Quảng cáo được chèn bởi trình phát web, nên không có đường để xuất hiện. |
| Quảng cáo đọc trong video (tài trợ, nhắc đăng ký…) | **SponsorBlock**: tự nhảy qua, có toast kèm nút **Hoàn tác**. API được gọi bằng *tiền tố SHA-256* (4 ký tự), nên server không biết bạn xem video nào. |
| Theo dõi / cookie | Không đăng nhập, không lưu cookie YouTube (trừ khi bạn tự cấu hình cho video giới hạn tuổi). |

### Sơ đồ kiến trúc thư mục

```
xemsach/
├─ xemsach.py                  # điểm vào cho PyInstaller
├─ app/
│  ├─ __main__.py              # python -m app
│  ├─ main.py                  # log, bắt lỗi toàn cục, nạp cài đặt, mở cửa sổ
│  ├─ config.py                # Settings (dataclass), đường dẫn, tìm libmpv/yt-dlp/ffmpeg
│  ├─ core/                    # KHÔNG phụ thuộc giao diện → test được
│  │  ├─ player.py             # MpvPlayer: bọc libmpv, phát Qt Signal
│  │  ├─ sponsorblock.py       # Client API + SegmentSkipper (logic thuần)
│  │  ├─ extractor.py          # tìm kiếm / đọc playlist qua yt-dlp
│  │  ├─ downloader.py         # tải MP4 / M4A / MP3 (yt-dlp + ffmpeg)
│  │  ├─ storage.py            # SQLite: lịch sử, playlist, mốc, cài đặt, cache SB
│  │  ├─ hotkeys.py            # phím tắt toàn cục Win32 RegisterHotKey (ctypes)
│  │  ├─ workers.py            # run_async: QThreadPool → kết quả về luồng UI
│  │  └─ urls.py               # nhận diện link, định dạng thời gian
│  └─ ui/
│     ├─ main_window.py        # điều phối mọi thứ
│     ├─ pip.py                # PipController (Win32 TOPMOST, giữ nguyên HWND)
│     ├─ widgets.py            # VideoSurface, ControlBar, Toast
│     ├─ panels.py             # tab Tìm / Danh sách / Lịch sử / Mốc / Tải
│     ├─ dialogs.py            # Cài đặt
│     └─ theme.qss             # giao diện tối
├─ bin/                        # libmpv-2.dll, yt-dlp.exe, ffmpeg.exe (do script tải về)
├─ tests/                      # pytest: logic + chạy thử giao diện offscreen
└─ scripts/setup_windows.ps1 · scripts/build_windows.ps1 · run.bat
```

### Luồng dữ liệu

```
 Người dùng ──(link/từ khoá, phím tắt, chuột)──▶ MainWindow (luồng UI)
     │                                            │
     │            ┌───────────────────────────────┼──────────────────────────────┐
     │            ▼                               ▼                              ▼
     │   run_async(extractor.search)      MpvPlayer.load(id, start)      run_async(SponsorBlock.fetch)
     │      (QThreadPool)                        │                              │ (cache SQLite 6 giờ)
     │            │                    libmpv ─ ytdl_hook ─ yt-dlp              │
     │            │                    lấy URL luồng gốc googlevideo            │
     │            │                    giải mã phần cứng → vẽ vào HWND          │
     │            │                              │                              │
     │            │                (luồng sự kiện mpv) emit Signal ~5 lần/s     │
     │            ▼                              ▼                              ▼
     │      kết quả → danh sách      timeChanged(t) ─▶ SegmentSkipper.check(t) ◀─ segments
     │                                      │             │ trong đoạn tài trợ?
     │                                      │             └─▶ seek(end) + Toast[Hoàn tác]
     │                                      └─▶ mỗi 5 s: Storage.save_position (tiếp tục xem)
     │
     └─ Win32 WM_HOTKEY ─▶ MainWindow.nativeEvent ─▶ GlobalHotkeys.triggered(action)
```

Quy tắc luồng: callback của mpv và yt-dlp **không bao giờ chạm vào widget hay SQLite**. Chúng chỉ phát Qt Signal, Qt tự xếp hàng sang luồng UI. SQLite chỉ dùng trên luồng UI.

---

## 2. Tính năng và phím tắt

| Trong app | Chức năng | Toàn cục (Windows) |
|---|---|---|
| `Space` / `K` | Phát / tạm dừng | Phím Play/Pause, `Ctrl+Alt+K` |
| `J` / `L` | −10 s / +10 s | `Ctrl+Alt+←` / `Ctrl+Alt+→` |
| `←` / `→` | −5 s / +5 s | |
| `<` / `>` | Tốc độ −/+ 0.25× (0.25–3.0×) | `Ctrl+Alt+,` / `Ctrl+Alt+.` |
| `↑` / `↓`, lăn chuột | Âm lượng | |
| `M` | Tắt tiếng | `Ctrl+Alt+M` |
| `P` | Bật/tắt PiP | `Ctrl+Alt+P` |
| `F`, nhấp đúp | Toàn màn hình | |
| `A` | Chế độ chỉ nghe | |
| `B` | Lưu mốc thời gian | |
| `N` / `Shift+N` | Video tiếp / trước | Phím Next / Prev |
| `0`–`9` | Nhảy tới 0–90 % | |
| `Ctrl+L` | Ô nhập link | |

- **PiP:** khung không viền, luôn nổi trên cùng. Kéo để di chuyển, kéo góc để đổi cỡ. Chuột phải để chọn độ trong suốt (45–100 %), kích thước Nhỏ/Vừa/Lớn và góc màn hình. Vị trí và độ trong suốt được nhớ cho lần sau.
- **Chỉ nghe:** tải lại bằng luồng audio (`ba[ext=m4a]`) ngay tại vị trí đang phát, nên thực sự tiết kiệm băng thông chứ không chỉ ẩn hình.
- **Tải xuống:** MP4 2160/1080/720/480p, M4A (không cần chuyển đổi), MP3 192 kbps (cần ffmpeg). Có tiến độ, tốc độ và nút huỷ.
- **Danh sách phát cục bộ:** tạo/xoá danh sách, sắp xếp, nạp cả playlist YouTube từ link. Lịch sử có vị trí xem dở. Mốc thời gian có ghi chú, sao chép được dạng mục lục.

---

## 3. Cài đặt và chạy (Windows 10/11)

**Yêu cầu:** Python 3.10 trở lên ([python.org](https://www.python.org/downloads/), nhớ tick *Add python.exe to PATH*).

```powershell
# 1. Giải nén dự án, mở PowerShell trong thư mục xemsach
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
#    → tạo .venv, cài thư viện, tải yt-dlp.exe + libmpv-2.dll + ffmpeg.exe vào bin\, chạy test

# 2. Chạy
.\.venv\Scripts\python.exe -m app        # hoặc nhấp đúp run.bat

# 3. (Tuỳ chọn) Đóng gói thành app độc lập
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
#    → dist\XemSach\XemSach.exe  (chép cả thư mục dist\XemSach đi máy khác là chạy)
```

Nếu script không tự tải được libmpv: vào [shinchiro/mpv-winbuild-cmake releases](https://github.com/shinchiro/mpv-winbuild-cmake/releases), tải `mpv-dev-x86_64-<ngày>.7z` (CPU cũ thì không lấy bản `v3`), giải nén bằng 7-Zip rồi chép `libmpv-2.dll` vào `bin\`.

**Linux/macOS (chạy được, PiP dùng cờ Qt thay Win32, không có phím tắt toàn cục):**
```bash
sudo apt install libmpv2 ffmpeg      # hoặc: brew install mpv ffmpeg
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
python -m app
```

**Chạy kiểm thử:** `python -m pytest -q` (21 test: link, SponsorBlock, SQLite, tuỳ chọn tải, giao diện offscreen với trình phát giả).

Dữ liệu được lưu tại `%APPDATA%\XemSach\` (gồm `xemsach.db` và `xemsach.log`).

---

## 4. Giới hạn kỹ thuật và điều khoản

- **Điều khoản dịch vụ:** Điều khoản của YouTube không cho phép truy cập nội dung bằng phương thức khác trình phát chính thức, cũng như chặn quảng cáo hay tải video khi chưa được phép. Dự án này phục vụ học tập và dùng cá nhân. Chỉ tải nội dung bạn có quyền (của chính bạn, Creative Commons, hoặc được chủ sở hữu cho phép). Nếu muốn ủng hộ người sáng tạo, YouTube Premium là cách hợp lệ để bỏ quảng cáo.
- **YouTube thay đổi thường xuyên.** Khi video không phát được, việc đầu tiên là cập nhật yt-dlp: `bin\yt-dlp.exe -U` (hoặc `pip install -U yt-dlp`). Bản build cũng nên cập nhật `bin\yt-dlp.exe` định kỳ.
- **Video giới hạn tuổi / thành viên / "Sign in to confirm":** yt-dlp cần cookies trình duyệt. Tạo file `%APPDATA%\yt-dlp\config.txt` chứa dòng `--cookies-from-browser firefox`. Lưu ý: dùng cookies đồng nghĩa với việc tài khoản của bạn có liên kết tới lượt xem.
- **SponsorBlock** dựa trên dữ liệu cộng đồng: video mới hoặc ít người xem có thể chưa có đoạn nào được đánh dấu.
- **Click xuyên qua video** (để kéo PiP, nhấp đúp toàn màn hình) cần mpv ≥ 0.37 (`input-cursor-passthrough`). Bản libmpv cũ hơn vẫn phát bình thường, chỉ các thao tác chuột trên vùng video không hoạt động; khi đó dùng phím tắt hoặc thanh điều khiển.
- **Phím tắt toàn cục** có thể trùng với app khác (Spotify, trình duyệt…). App sẽ báo phím nào không đăng ký được, các phím còn lại vẫn chạy.
- Không có bình luận hay đề xuất video. Tìm kiếm qua yt-dlp chậm hơn web khoảng 1–3 giây.

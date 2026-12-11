<#
  Đóng gói thành thư mục chạy độc lập dist\XemSach\XemSach.exe
    powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
  Dùng chế độ --onedir (khởi động nhanh hơn --onefile, không giải nén mỗi lần chạy).
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path "bin\libmpv-2.dll")) { throw "Thiếu bin\libmpv-2.dll – chạy scripts\setup_windows.ps1 trước." }

# Loại các module Qt không dùng để bản build nhỏ gọn.
$exclude = @("PySide6.QtWebEngineCore","PySide6.QtWebEngineWidgets","PySide6.QtQml","PySide6.QtQuick",
             "PySide6.Qt3DCore","PySide6.QtMultimedia","PySide6.QtPdf","PySide6.QtCharts","tkinter","unittest")
$pyiArgs = @("-m","PyInstaller","--noconfirm","--clean","--windowed","--onedir","--name","XemSach",
          "--add-data","app\ui\theme.qss;.","--add-binary","bin\*;bin","--collect-submodules","yt_dlp")
foreach ($m in $exclude) { $pyiArgs += @("--exclude-module",$m) }
$pyiArgs += "xemsach.py"
& $py @pyiArgs
Write-Host "`nBản build: dist\XemSach\XemSach.exe" -ForegroundColor Green

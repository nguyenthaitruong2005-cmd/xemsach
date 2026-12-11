<#
  Cài môi trường phát triển trên Windows 10/11 (PowerShell):
    powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
  - Tạo venv, cài thư viện Python
  - Tải yt-dlp.exe, libmpv-2.dll (mpv-dev, shinchiro), ffmpeg.exe vào .\bin
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Bin  = Join-Path $Root "bin"
New-Item -ItemType Directory -Force -Path $Bin | Out-Null
Set-Location $Root

function Step($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }

Step "Kiểm tra Python 3.10+"
try { $v = & py -3 -c "import sys;print(sys.version_info>=(3,10))" } catch { throw "Chưa cài Python. Tải tại https://www.python.org/downloads/ (tick 'Add to PATH')." }
if ($v -ne "True") { throw "Cần Python 3.10 trở lên." }

Step "Tạo môi trường ảo .venv và cài thư viện"
if (-not (Test-Path ".venv")) { & py -3 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip | Out-Null
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

Step "Tải yt-dlp.exe (bản mới nhất)"
Invoke-WebRequest "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe" -OutFile (Join-Path $Bin "yt-dlp.exe")

Step "Tải libmpv-2.dll (mpv-dev x86_64 từ shinchiro/mpv-winbuild-cmake)"
try {
  $hdr = @{ "User-Agent" = "XemSach" }
  if ($env:GH_TOKEN) { $hdr["Authorization"] = "Bearer $($env:GH_TOKEN)" }
  $rel = Invoke-RestMethod "https://api.github.com/repos/shinchiro/mpv-winbuild-cmake/releases/latest" -Headers $hdr
  $asset = $rel.assets | Where-Object { $_.name -match '^mpv-dev-x86_64-\d' -and $_.name -notmatch 'v3' } | Select-Object -First 1
  if (-not $asset) { throw "không thấy file mpv-dev phù hợp" }
  $arch = Join-Path $env:TEMP $asset.name
  Invoke-WebRequest $asset.browser_download_url -OutFile $arch
  $tmp = Join-Path $env:TEMP "mpvdev"; Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue; New-Item -ItemType Directory $tmp | Out-Null
  $7z = @("C:\Program Files\7-Zip\7z.exe", (Get-Command 7z -ErrorAction SilentlyContinue).Source) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
  if ($7z) { & $7z x $arch "-o$tmp" -y | Out-Null } else { tar -xf $arch -C $tmp }   # tar của Windows 11 đọc được .7z
  Copy-Item (Get-ChildItem $tmp -Recurse -Filter "libmpv-2.dll" | Select-Object -First 1).FullName $Bin
} catch {
  if ($env:CI) { throw "Không tải được libmpv: $_" }
  Write-Warning "Không tự tải được libmpv ($_). Tải tay 'mpv-dev-x86_64-*.7z' tại https://github.com/shinchiro/mpv-winbuild-cmake/releases , giải nén và chép libmpv-2.dll vào $Bin"
}

Step "Tải ffmpeg (tuỳ chọn – cần cho MP3 và video > 360p)"
try {
  $zip = Join-Path $env:TEMP "ffmpeg.zip"
  Invoke-WebRequest "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" -OutFile $zip
  $tmp = Join-Path $env:TEMP "ffmpegx"; Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
  Expand-Archive $zip $tmp
  Copy-Item (Get-ChildItem $tmp -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1).FullName $Bin
} catch { Write-Warning "Bỏ qua ffmpeg: $_" }

Step "Chạy kiểm thử"
& .\.venv\Scripts\python.exe -m pytest -q

Write-Host "`nXong! Chạy app:  .\.venv\Scripts\python.exe -m app" -ForegroundColor Green

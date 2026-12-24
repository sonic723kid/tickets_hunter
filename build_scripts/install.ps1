# Installer for running from source: Python 3.11, .venv, packages.
# Started by install.bat. Safe to run again: .venv is reused, never deleted.
# Keep the UTF-8 BOM: Windows PowerShell 5.1 needs it to read the Chinese text.
$env:PYTHONIOENCODING = 'utf-8'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$venvPython = '.venv\Scripts\python.exe'
$check = 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 11) and sys.maxsize > 2**32 else 1)'

function Stop-Install([string[]]$Lines) {
    Write-Host ''
    Write-Host "[錯誤] $($Lines -join "`n")" -ForegroundColor Red
    exit 1
}

function Test-Python([string]$Exe, [string[]]$Prefix = @()) {
    try { & $Exe @Prefix -c $check 2>$null | Out-Null } catch { return $false }
    return $LASTEXITCODE -eq 0
}

# A fresh install is not on this window's PATH yet, so try known paths too.
function Find-Python {
    if ((Get-Command py -ErrorAction SilentlyContinue) -and (Test-Python 'py' @('-3.11'))) {
        return (& py -3.11 -c 'import sys; print(sys.executable)')
    }
    foreach ($root in "$env:LOCALAPPDATA\Programs\Python", $env:ProgramFiles) {
        $exe = Join-Path $root 'Python311\python.exe'
        if ((Test-Path -LiteralPath $exe) -and (Test-Python $exe)) { return $exe }
    }
}

if (-not (Test-Path 'requirement.txt')) {
    Stop-Install '找不到套件清單 requirement.txt。', '請先把 ZIP 完整解壓縮，再執行 install.bat。'
}

Write-Host '[1/3] 檢查 Python 3.11 ...'
if (Test-Path $venvPython) {
    if (-not (Test-Python (Resolve-Path $venvPython).ProviderPath)) {
        Stop-Install '現有的 .venv 不能用，可能是從別台電腦複製來的，或 Python 版本不對。', '請先刪除這個資料夾裡的 .venv，再執行一次 install.bat。'
    }
    Write-Host '[2/3] 已有套件資料夾 .venv，直接沿用'
} else {
    $python = Find-Python
    if (-not $python) {
        Write-Host '找不到 Python 3.11（64 位元），開始自動安裝 ...'
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            winget install --id Python.Python.3.11 -e --source winget --scope user --architecture x64 --accept-source-agreements --accept-package-agreements
        }
        $python = Find-Python
    }
    if (-not $python) {
        Stop-Install '無法自動安裝 Python 3.11，請手動下載安裝後再執行一次 install.bat：', 'https://www.python.org/downloads/release/python-3119/', '選擇 Windows installer (64-bit)'
    }
    Write-Host '[2/3] 建立套件資料夾 .venv ...'
    & $python -m venv .venv
    if ($LASTEXITCODE -ne 0) { Stop-Install '無法建立套件資料夾，請看上面的錯誤訊息。' }
}

Write-Host '[3/3] 安裝套件，需要網路，請等幾分鐘 ...'
& $venvPython -m pip install --disable-pip-version-check -r requirement.txt
if ($LASTEXITCODE -ne 0) {
    Stop-Install '套件沒有安裝完成，請看上面的錯誤訊息。', '確認網路正常後可以再執行一次 install.bat。'
}
Write-Host ''
Write-Host '[完成] 套件都裝好了，之後點兩下 settings.bat 就能開啟設定畫面。' -ForegroundColor Green
exit 0
